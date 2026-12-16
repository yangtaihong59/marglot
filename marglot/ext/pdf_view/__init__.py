"""内置插件 pdf-view：在页面里用 PDF 阅读器（本地打包的 pdf.js）看构建产物 PDF，并与段落视图同步。

- HTTP（只按 lang ∈ zh/en 与已登记的文档 id 从文档配置推出路径，不接受文件路径参数）：
  - ``GET /api/papers/{pid}/pdf``：本论文各已登记文档、各语言已构建的 PDF，每项给页数、构建时间（PDF 的修改时间）、
    版本号与有没有 SyncTeX；
  - ``GET /api/papers/{pid}/pdf/{lang}.pdf?doc=``：原 PDF（阅读器读取它，也供“打开原 PDF”）；
  - ``GET /api/papers/{pid}/pdf/{lang}/sync?doc=``：SyncTeX 映射——每个段落在 PDF 上的范围（页、纵坐标，bp）。
    读 <build>/<stem>.synctex.gz（编译时加 -synctex=1），按 PDF、SyncTeX 与解析结果的版本缓存，重建后自动重算；
- 前端（应用“PDF” static/shell/apps/pdf.js、样式 pdf-view.css，pdf.js 在 static/vendor/pdfjs/）：启动器或阅读窗口的 f
  打开 PDF 窗口。文字可选中与搜索、缩放、页码跳转、目录与链接；“同步滚动”让 PDF 与焦点阅读窗口互相跟随，
  ⌥ / Alt + 单击（触屏：双击 PDF 文字，或段落操作条的“PDF 定位”）在两边按句子互相定位。

pdf.js 以 isEvalSupported: false 加载，worker 同源，不需要放宽 CSP 的 unsafe-eval。
页数经 pages 插件的服务 ``pdf_pages`` 读取（pdfinfo，按修改时间缓存）。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import FileResponse

from ...plugins import Plugin, PluginContext
from . import synctex
from .references import reference_pdf

Lang = Literal["zh", "en"]
_LOCK = threading.Lock()


def version(path: Path) -> str:
    """同名同长度且保留修改时间的原件替换也需要刷新浏览器。"""
    stat = path.stat()
    return f"{stat.st_mtime_ns:x}-{stat.st_size:x}-{stat.st_ctime_ns:x}-{stat.st_ino:x}"


def pdf_path(doc, lang: str) -> Path | None:
    """文档某种语言的构建产物 PDF；不存在时为 None。"""
    path = doc.pdf(lang)
    return path if path is not None and path.is_file() else None


def synctex_path(pdf: Path) -> Path | None:
    path = pdf.with_suffix(".synctex.gz")
    return path if path.is_file() else None


def listing(paper, pdf_pages) -> list[dict]:
    docs, _ = paper.docs()
    out = []
    for doc in docs:
        for lang in doc.langs():
            path = pdf_path(doc, lang)
            if path is None:
                continue
            out.append({"doc": doc.id, "doc_name": doc.name, "lang": lang, "file": path.name, "pages": pdf_pages(path),
                        "mtime": path.stat().st_mtime, "version": version(path), "synctex": synctex_path(path) is not None})
    return out


def sync_map(state, lang: str) -> dict:
    """段落 → PDF 范围；按 PDF、SyncTeX 与文档解析结果的版本缓存在 state.ext。"""
    doc = state.doc
    pdf = pdf_path(doc, lang)
    if pdf is None:
        raise HTTPException(404, "没有这份 PDF（尚未构建？）")
    sync = synctex_path(pdf)
    if sync is None:
        return {"version": version(pdf), "paras": {}, "note": "这份 PDF 没有 SyncTeX（编译时加 -synctex=1）"}
    built = state.get()
    key = (version(pdf), version(sync), built.signature)
    cache = state.ext.setdefault("pdf-view", {})
    with _LOCK:
        hit = cache.get(lang)
        if hit and hit[0] == key:
            return hit[1]
    blocks: dict[str, list[tuple[Path, int]]] = {}
    for row in built.doc["rows"]:
        cell = row.get(lang)
        pid = row.get("id") or row.get("key")
        if not cell or not pid or not cell.get("file") or not str(cell.get("line", "")).isdigit():
            continue
        # 源文件路径相对文档根目录或该语言主文件所在目录（主文件在子目录的文档）
        dirs = list(dict.fromkeys([doc.root, doc.lang_dir(lang)]))
        file = next((d / cell["file"] for d in dirs if (d / cell["file"]).is_file()), dirs[0] / cell["file"])
        blocks.setdefault(pid, []).append((file, int(cell["line"])))
    dirs = list(dict.fromkeys([doc.lang_dir(lang), doc.root]))
    paras, mid = synctex.para_positions(sync, dirs, blocks)
    result = {"version": version(pdf), "paras": paras, "mid": mid}
    with _LOCK:
        cache[lang] = (key, result)
    return result


def _setup(ctx: PluginContext) -> None:
    from . import reader

    reader.setup(ctx, version)
    pdf_pages = ctx.service("pages", "pdf_pages")

    def routes(app, services) -> None:
        registry = services["registry"]

        @app.get("/api/papers/{pid}/pdf")
        def pdf_list(pid: str) -> dict:
            return {"files": listing(registry.paper(pid), pdf_pages), "annotations": True}

        @app.get("/api/papers/{pid}/pdf/reference")
        def reference_info(pid: str, bib: str) -> dict:
            path = reference_pdf(registry, pid, bib)
            return {"bib": bib, "version": version(path) if path else None}

        @app.get("/api/papers/{pid}/pdf/reference/file")
        def reference_file(pid: str, bib: str, download: bool = False) -> FileResponse:
            path = reference_pdf(registry, pid, bib)
            if not path:
                raise HTTPException(404, "没有本地文献 PDF")
            return FileResponse(path, media_type="application/pdf", filename=f"{bib}.pdf",
                                content_disposition_type="attachment" if download else "inline",
                                headers={"Cache-Control": "no-store"})

        @app.get("/api/papers/{pid}/pdf/{lang}.pdf")
        def pdf_file(pid: str, lang: Lang, doc: str | None = None, download: bool = False) -> FileResponse:
            """download=1 时作为附件下载，文件名为“论文简称-文档-语言.pdf”。"""
            d = registry.doc(pid, doc)
            path = pdf_path(d, lang)
            if path is None:
                raise HTTPException(404, "没有这份 PDF（尚未构建？）")
            name = f"{registry.paper(pid).label}-{d.id}-{lang}.pdf" if download else path.name
            return FileResponse(path, media_type="application/pdf", filename=name,
                                content_disposition_type="attachment" if download else "inline",
                                headers={"Cache-Control": "no-cache"})

        @app.get("/api/papers/{pid}/pdf/{lang}/sync")
        def pdf_sync(pid: str, lang: Lang, doc: str | None = None) -> dict:
            return sync_map(registry.state(pid, doc), lang)

    ctx.add_routes(routes)
    ctx.add_style("static/vendor/pdfjs/pdf_viewer.css")
    ctx.add_style("static/pdf-view.css")


PDF_VIEW = Plugin(
    name="pdf-view", display_name="PDF 阅读器", category="阅读与导航", version="2",
    summary="本地 PDF 阅读器与段落同步定位（SyncTeX）。论文及文献旁注、文献原文摘取和 Agent 待办使用 "
            "marglot pdf-evidence tasks --paper ID，读取与回填见 marglot pdf-evidence --help。",
    setup=_setup, requires=("pages",), capabilities=("write:<state>/pdf-evidence/（原文摘取、旁注和 Agent 任务）",),
)
