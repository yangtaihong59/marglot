"""lang-sync 的服务层：包装 lang_sync.py 的调用（经 marglot.tools）、给文档装配逐段状态、提供写入路由。"""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException, Request

from ... import gitinfo, tools
from ...server import json_body
from ...store import StoreError
from . import state
from .rules import rules_file

BUNDLED_TOOL = Path(__file__).resolve().parent / "lang_sync.py"
PREFER_NOTE = "以 {lang} 为准"
WEB_USER = "用户"
TIMEOUT = 120


@contextmanager
def request_errors():
    try:
        yield
    except StoreError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, tools.TimeoutExpired) as exc:
        raise HTTPException(500, str(exc)) from exc


class LangSync:
    def __init__(self, ctx):
        self.ctx = ctx

    # -- 调用脚本 -------------------------------------------------------------------------------------------------
    def tool(self) -> Path:
        override = self.ctx.config.get("tool")
        return Path(override).resolve() if override else BUNDLED_TOOL

    def call(self, doc, sub: str, extra: list[str] = (), *, timeout: int = TIMEOUT) -> tuple[int, dict]:
        """返回 (退出码, JSON)。退出码 0/1 为有效结果；2 抛 ValueError（带脚本给出的原因）。"""
        if state.version(doc) == 1:
            raise ValueError("SYNC.json 不是有效的 v2 文件，请检查文件或用 marglot migrate-langs 迁移旧稿")
        tool = self.tool()
        if not tool.is_file():
            raise ValueError(f"找不到同步工具：{tool}")
        codes = doc.langs()
        with rules_file(self.ctx.providers("lang.profile"), codes) as rules:
            argv = [sys.executable, "-I", str(tool), sub, "--root", str(doc.root), "--state", str(state.sync_file(doc)),
                    "--lang-rules", str(rules), "--json"]
            for code in codes:
                argv += ["--lang-dir", f"{code}={doc.lang_dir(code)}"]
            glossary = doc.root / "glossary.tsv"
            if glossary.is_file():
                argv += ["--glossary", str(glossary)]
            proc = tools.run("lang-sync", [*argv, *extra], timeout=timeout, cwd=str(doc.root))
        if proc.returncode not in (0, 1):
            raise ValueError(_error_text(proc))
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError as exc:
            raise ValueError(f"lang_sync {sub} 输出不是 JSON：{exc}") from exc

    # -- 写入 -----------------------------------------------------------------------------------------------------
    def align(self, doc, ids: list[str] | None, *, only: str | None = None, note: str = "", who: str) -> dict:
        extra = list(ids) if ids else ["--all"]
        if only:
            extra += ["--only", only, "--note", note or "按语言单独对齐"]
        extra += ["--by", who]
        return self.call(doc, "align", extra)[1]

    def prefer(self, doc, pid: str, prefer: str, *, who: str) -> dict:
        """以 prefer 为准：只改状态不改文字。其余发生改动（分歧）的语言各标为已跟进，prefer 随之成为“领先”。"""
        if prefer not in doc.langs():
            raise ValueError(f"未知语言：{prefer}")
        _code, status = self.call(doc, "status")
        row = next((p for p in status.get("paragraphs", []) if p["id"] == pid), None)
        if row is None:
            raise ValueError(f"找不到段落 {pid}")
        if row["status"] != "diverged":
            raise ValueError(f"段落 {pid} 当前不是分歧状态（{row['status']}），无需选择以谁为准")
        if row["langs"].get(prefer, {}).get("status") != "diverged":
            raise ValueError(f"{prefer} 在该段没有改动，不能作为“以它为准”的一方")
        done = []
        for code, info in row["langs"].items():
            if code != prefer and info.get("status") == "diverged":
                self.align(doc, [pid], only=code, note=PREFER_NOTE.format(lang=prefer), who=who)
                done.append(code)
        return {"schema": "paper.lang_prefer.v1", "id": pid, "prefer": prefer, "marked": done, "by": who}

    # -- 装配 -----------------------------------------------------------------------------------------------------
    def header(self, repo: Path, doc, check: dict) -> dict:
        info = {}
        try:
            data = json.loads(state.sync_file(doc).read_text(encoding="utf-8"))
            info = {"tag": data.get("tag"), "utc": data.get("utc")}
        except (OSError, ValueError):
            pass
        if info.get("tag"):
            info["exists"] = bool(gitinfo.resolve(repo, info["tag"]))
        result = check.get("result") or {}
        return {**info, "check_ok": check.get("ok"), "check_exit": check.get("exit"), "check_error": check.get("error"),
                "warnings": len([w for w in result.get("warnings", []) if w.get("code") != "missing_id"])}

    def doc_sync(self, paper, repo: Path, doc) -> dict:
        try:
            _c, status = self.call(doc, "status")
            code, check = self.call(doc, "check")
        except (ValueError, OSError, tools.TimeoutExpired) as exc:
            bad = {"ok": False, "result": None, "error": str(exc)[:500], "exit": None}
            return {"check": bad, "per_id": {}, "global": [], "header": self.header(repo, doc, bad)}
        per_id: dict[str, dict] = {}
        for row in status.get("paragraphs", []):
            per_id[row["id"]] = {"state": row["status"], "v2": True, "warnings": [], "codes": [],
                                 "langs": {c: v.get("status") for c, v in row.get("langs", {}).items()}}
        global_warnings = []
        for warning in check.get("warnings", []):
            pid = warning.get("id")
            if warning.get("code") == "missing_id":
                continue  # 与逐段状态重复
            if pid and pid in per_id:
                per_id[pid]["warnings"].append(warning)
                per_id[pid]["codes"].append(warning.get("code"))
            else:
                global_warnings.append(warning)
        result = {"ok": True, "result": check, "error": "", "exit": code}
        return {"check": result, "per_id": per_id, "global": global_warnings,
                "header": self.header(repo, doc, result)}

    # -- 路由 -----------------------------------------------------------------------------------------------------
    def routes(self, app, services):
        registry = services["registry"]
        url = "/api/papers/{pid}/docs/{doc}/sync"

        def doc_of(pid: str, doc: str):
            return registry.paper(pid).doc(doc)

        @app.post(url + "/align")
        async def align(pid: str, doc: str, request: Request):
            body = await json_body(request)
            with request_errors():
                ids = body.get("ids") or []
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError("ids 须为段落编号列表")
                if not ids:
                    raise ValueError("缺少要对齐的段落编号")
                return self.align(doc_of(pid, doc), ids, only=body.get("only") or None,
                                  note=str(body.get("note") or ""), who=WEB_USER)

        @app.post(url + "/prefer")
        async def prefer(pid: str, doc: str, request: Request):
            body = await json_body(request)
            with request_errors():
                return self.prefer(doc_of(pid, doc), str(body.get("id") or ""), str(body.get("prefer") or ""),
                                   who=WEB_USER)


def _error_text(proc) -> str:
    text = (proc.stderr or proc.stdout or "").strip()
    try:
        return str(json.loads(text.splitlines()[-1]).get("error") or text)[:500]
    except (ValueError, IndexError, AttributeError):
        return text[:500] or f"lang_sync 退出码 {proc.returncode}"
