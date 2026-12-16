"""正文与补充材料的当前页数（读构建产物 PDF，用 pdfinfo），及距页数上限的余量。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ... import tools

_CACHE: dict[tuple[str, int, int, int, int], int | None] = {}


def pdf_pages(path: Path) -> int | None:
    try:
        info = path.stat()
    except OSError:
        return None
    key = (str(path), info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_size)
    if key not in _CACHE:
        try:
            out = tools.run("pages", ["pdfinfo", str(path)], timeout=20).stdout
            match = re.search(r"^Pages:\s+(\d+)", out, re.M)
            _CACHE[key] = int(match.group(1)) if match else None
        except (OSError, tools.SubprocessError):
            _CACHE[key] = None
    return _CACHE[key]


def current_pages(manuscript: Path, build_dir: str) -> dict:
    """{"zh": {"main": n, "supp": n}, "en": {...}}；PDF 不存在时为 None。"""
    result = {}
    for lang, root in (("zh", manuscript / "zh"), ("en", manuscript)):
        result[lang] = {"main": pdf_pages(root / build_dir / "main.pdf"),
                        "supp": pdf_pages(root / build_dir / "supplementary.pdf")}
    return result


def page_summary(manuscript: Path, build_dir: str, limit: int, previous: dict | None) -> dict:
    now = current_pages(manuscript, build_dir)
    en_main = now["en"]["main"]
    summary = {"current": now, "limit": limit, "previous": previous,
               "margin": (limit - en_main) if en_main is not None else None, "delta": {}}
    if previous:
        for lang in ("zh", "en"):
            for part in ("main", "supp"):
                a, b = now[lang][part], (previous.get(lang) or {}).get(part)
                if a is not None and b is not None:
                    summary["delta"][f"{lang}.{part}"] = a - b
    return summary


def doc_pages(doc) -> dict:
    """某个文档的当前页数：{"zh": {"main": n, "supp": n}, "en": {...}}。正文（id=main）另带补充材料页数。"""
    result = {}
    for lang in ("zh", "en"):
        pdf = doc.pdf(lang)
        supp = None
        if doc.id == "main" and pdf is not None:
            supp = pdf_pages(pdf.parent / "supplementary.pdf")
        result[lang] = {"main": pdf_pages(pdf) if pdf else None, "supp": supp}
    return result


def doc_page_summary(doc, previous: dict | None) -> dict:
    now = doc_pages(doc)
    limit = doc.page_limit
    lang = "en" if doc.main("en") else "zh"
    count = now[lang]["main"]
    summary = {"current": now, "limit": limit, "previous": previous, "lang": lang,
               "margin": (limit - count) if (limit is not None and count is not None) else None, "delta": {}}
    if previous:
        for lg in ("zh", "en"):
            for part in ("main", "supp"):
                a, b = now[lg][part], (previous.get(lg) or {}).get(part)
                if a is not None and b is not None:
                    summary["delta"][f"{lg}.{part}"] = a - b
    return summary


def meta_key(round_no: int, doc_id: str) -> str:
    """批注库 meta 中页数记录的键（与改造前相同：正文 pages_r<n>，其他文档 pages_r<n>:<doc>）。"""
    return f"pages_r{round_no}" if doc_id == "main" else f"pages_r{round_no}:{doc_id}"


def previous_pages(store, doc: str = "main") -> dict | None:
    latest = store.latest_submitted()
    raw = store.get_meta(meta_key(latest, doc)) if latest else None
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def record_pages(paper, submitted: dict, store) -> None:
    """提交一轮时记下此刻各文档页数（下一轮页数比较的基准）。"""
    try:
        for doc in paper.docs()[0]:
            store.set_meta(meta_key(submitted["round"], doc.id), json.dumps(doc_pages(doc)))
    except OSError:
        pass


def payload_pages(paper, doc, store) -> dict:
    """/document 响应里的 pages 字段。"""
    if doc.id == "main":
        return page_summary(doc.root, doc.build_dir, doc.page_limit or paper.page_limit, previous_pages(store, "main"))
    return doc_page_summary(doc, previous_pages(store, doc.id))
