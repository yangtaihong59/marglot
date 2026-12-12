"""文档的编译（可选）与构建状态。

编译命令来自 paper-review.toml 的 build（按语言，参数列表、不经 shell），在该语言主文件所在目录运行；
日志与结果写在 <state>/builds/（<doc>-<lang>.log、<doc>.json）。同一文档同时只允许一个编译。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from ... import tools
from ...config import DocConfig, PaperConfig

BUILD_TIMEOUT = 900
_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_RUNNING: set[tuple[str, str]] = set()


def _lock(key: tuple[str, str]) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def status_path(state_dir: Path, doc_id: str) -> Path:
    return state_dir / "builds" / f"{doc_id}.json"


def read_status(state_dir: Path, doc_id: str) -> dict | None:
    try:
        return json.loads(status_path(state_dir, doc_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compile_doc(paper: PaperConfig, doc: DocConfig, state_dir: Path, timeout: int = BUILD_TIMEOUT, run=None,
                langs: list[str] | None = None) -> dict:
    """按声明的 build 命令编译各语言（langs 给定时只编这些语言，其余沿用上次结果）；没有声明时返回 {"skipped": True}。

    run：执行外部命令的函数（插件 builds 传 ctx.run_tool，带上 [plugins.builds] tools 的追加）；默认按插件 builds 的声明执行。
    """
    run = run or (lambda argv, **kw: tools.run("builds", argv, **kw))
    if not doc.build:
        return {"skipped": True, "reason": "paper-review.toml 未声明 build 命令"}
    key = (paper.id, doc.id)
    lock = _lock(key)
    if not lock.acquire(blocking=False):
        return {"skipped": True, "busy": True, "reason": "该文档正在编译"}
    try:
        _RUNNING.add(key)
        out_dir = state_dir / "builds"
        out_dir.mkdir(parents=True, exist_ok=True)
        started = time.time()
        result = {"doc": doc.id, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "langs": {}, "ok": True}
        before = (read_status(state_dir, doc.id) or {}).get("langs", {}) if langs else {}
        for lang, cmd in doc.build.items():
            if langs and lang not in langs:
                if lang in before:
                    result["langs"][lang] = before[lang]
                    result["ok"] &= before[lang]["ok"]
                continue
            log = out_dir / f"{doc.id}-{lang}.log"
            t0 = time.time()
            try:
                proc = run(cmd, cwd=doc.lang_dir(lang), timeout=timeout)
                code, text = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
            except tools.TimeoutExpired as exc:
                code, text = None, f"超时（{timeout} s）：{exc}"
            except OSError as exc:
                code, text = None, f"无法运行 {cmd[0]}：{exc}"
            log.write_text(f"$ {' '.join(cmd)}  (cwd={doc.lang_dir(lang)})\n{text}", encoding="utf-8")
            ok = code == 0
            result["ok"] &= ok
            result["langs"][lang] = {"exit": code, "ok": ok, "seconds": round(time.time() - t0, 1), "log": str(log),
                                     "tail": text[-1500:] if not ok else ""}
        result["seconds"] = round(time.time() - started, 1)
        result["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        status_path(state_dir, doc.id).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result
    finally:
        _RUNNING.discard(key)
        lock.release()


def iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds") if ts else None


def doc_status(paper: PaperConfig, doc: DocConfig, state_dir: Path, parsed: dict | None = None) -> dict:
    """构建状态：各语言 PDF 的修改时间、PDF 是否比源文件旧、最近一次编译结果与最近一次解析。"""
    pdfs = {}
    for lang in doc.langs():
        pdf = doc.pdf(lang)
        mtime = pdf.stat().st_mtime if pdf and pdf.is_file() else None
        src = 0.0
        base = doc.lang_dir(lang)
        known = (parsed or {}).get("files", {}).get(lang)
        # 解析过时用实际读到的文件，否则只看主文件（不猜 \input 结构，避免误报）。
        sources = [Path(p) for p in known] if known else [base / doc.main(lang).split("/")[-1]]
        for path in sources:
            try:
                src = max(src, path.stat().st_mtime)
            except OSError:
                continue
        pdfs[lang] = {"pdf": str(pdf) if pdf else None, "built_at": iso(mtime),
                      "stale": bool(mtime and src and src > mtime + 1), "missing": mtime is None}
    compiled = read_status(state_dir, doc.id)
    if compiled:
        compiled = {k: v for k, v in compiled.items() if k != "langs"} | {
            "langs": {lang: {k: v for k, v in info.items() if k != "tail"} for lang, info in compiled["langs"].items()}}
    built = [p["built_at"] for p in pdfs.values() if p["built_at"]]
    if any(p["missing"] for p in pdfs.values()):
        state = "missing"
    elif any(p["stale"] for p in pdfs.values()):
        state = "stale"
    else:
        state = "ok"
    if compiled and not compiled.get("ok"):
        state = "failed"
    if (paper.id, doc.id) in _RUNNING:
        state = "building"
    if parsed and parsed.get("ok") is False:
        state = "parse-error"
    parsed = {k: v for k, v in (parsed or {}).items() if k != "files"} or None
    return {"state": state, "pdf": pdfs, "last_built": max(built) if built else None, "compile": compiled,
            "parsed": parsed, "can_compile": bool(doc.build)}
