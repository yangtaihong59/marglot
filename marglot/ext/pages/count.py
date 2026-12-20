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


def page_langs(doc) -> list[str]:
    """页数表里的语言：文档自己的语言。"""
    return list(doc.langs())


def doc_pages(doc) -> dict:
    """某个文档的当前页数：{语言: {"main": n, "supp": n}}。正文（id=main）另带补充材料页数。PDF 不存在时为 None。"""
    result = {}
    for lang in page_langs(doc):
        directory = doc.lang_dir(lang) / doc.build_dir
        stem = doc.stem(lang) if doc.main(lang) else "main"
        main = pdf_pages(directory / f"{stem}.pdf")
        supp = pdf_pages(directory / "supplementary.pdf") if doc.id == "main" else None
        result[lang] = {"main": main, "supp": supp}
    return result


def primary_lang(doc) -> str:
    """页数上限与余量按哪种语言算：有英文取英文（沿用既有口径），否则文档的第一种语言。"""
    return "en" if doc.main("en") else (doc.langs() or ["zh"])[0]


def page_summary(doc, limit, previous: dict | None, with_lang: bool = False) -> dict:
    """limit 为整数或 {语言: 整数}；margin 取 primary_lang 的页数。"""
    now = doc_pages(doc)
    lang = primary_lang(doc)
    cap = limit.get(lang) if isinstance(limit, dict) else limit
    count = now[lang]["main"]
    summary = {"current": now, "limit": limit, "previous": previous}
    if with_lang:
        summary["lang"] = lang
    summary["margin"] = (cap - count) if (cap is not None and count is not None) else None
    summary["delta"] = {}
    if previous:
        for lg in now:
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
        return page_summary(doc, doc.page_limit or paper.page_limit, previous_pages(store, "main"), with_lang=True)
    return page_summary(doc, doc.page_limit, previous_pages(store, doc.id), with_lang=True)
