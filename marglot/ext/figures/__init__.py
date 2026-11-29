"""内置插件 figures：正文图片登记与预览（PDF 图经 pdftoppm 转 PNG，缓存在 <state>/previews/）。

- 钩子 ``doc.assets``：渲染前按稿件的 \\graphicspath 配好图片登记表（存在 ``PaperState.ext["figures"]``，跨构建保留），
  渲染器据此给 \\includegraphics 生成 <img>；
- 钩子 ``doc.signature``：登记过的图片源文件改动时更新页面版本；
- 钩子 ``doc.rebuilt``：命令行 rebuild 预先生成缺失的预览（``--no-previews`` 跳过），输出 ``previews`` 与“图片预览 n/m”；
- HTTP：``GET /api/papers/{pid}/figures/{fid}.png``（只按登记过的编号提供）。
关闭后渲染器拿不到图片登记表，正文中的图片显示为“图片插件未启用”占位，图片接口不存在。
"""

from __future__ import annotations

import re

from fastapi import HTTPException
from fastapi.responses import FileResponse

from ...plugins import Plugin, PluginContext
from .registry import FigureRegistry

LANGS = ("zh", "en")
KEY = "figures"  # PaperState.ext 里本插件的键


def registry_of(state) -> FigureRegistry | None:
    """某个文档（PaperState）已登记的图片；还没解析过时为 None。"""
    return state.ext.get(KEY)


def attach(pipe, envs) -> FigureRegistry:
    figures = pipe.ext.get(KEY)
    if figures is None:
        figures = pipe.ext[KEY] = FigureRegistry(pipe.paper.id, pipe.paper.dir, pipe.paper.manuscript, pipe.state_dir,
                                                 {}, doc_id=pipe.doc.id)
    figures.graphicspaths = {lang: envs[lang].graphicspath for lang in LANGS}
    figures.bases = {lang: pipe.doc.lang_dir(lang) for lang in LANGS}
    return figures


def signature_parts(paper, repo, state_dir, ext) -> list[str]:
    parts = []
    figures = ext.get(KEY)
    for ref in list(figures.items.values()) if figures is not None else []:
        try:
            parts.append(f"{ref.source}:{ref.source.stat().st_mtime_ns}")
        except OSError:
            continue
    return parts


def rebuilt(state, built, args) -> dict:
    previews = []
    figures = registry_of(state)
    if not getattr(args, "no_previews", False) and figures is not None:
        for fid in list(figures.items):
            path = figures.preview(fid)
            previews.append({"id": fid, "file": str(figures.items[fid].source), "preview": str(path) if path else None})
    lines = []
    if previews:
        missing = [p for p in previews if not p["preview"]]
        lines.append(f"  图片预览 {len(previews) - len(missing)}/{len(previews)}")
    return {"fields": {"previews": previews}, "lines": lines}


def routes(app, services) -> None:
    registry = services["registry"]

    @app.get("/api/papers/{pid}/figures/{fid}.png")
    def figure(pid: str, fid: str, doc: str | None = None) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{16}", fid):
            raise HTTPException(404, "图片编号不合法")
        figures = registry_of(registry.state(pid, doc))
        path = figures.preview(fid) if figures is not None else None
        if path is None or not path.is_file():
            raise HTTPException(404, "没有这张图的预览")
        media = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


def _setup(ctx: PluginContext) -> None:
    ctx.add_hook("doc.assets", attach)
    ctx.add_hook("doc.signature", signature_parts)
    ctx.add_hook("doc.rebuilt", rebuilt)
    ctx.add_routes(routes)


FIGURES = Plugin(
    name="figures", version="1", summary="正文图片与 PDF 图预览（pdftoppm 转 PNG）",
    setup=_setup, requires=("source-latex",),
    capabilities=("exec:pdftoppm（PDF 图转 PNG 预览）", "write:<论文>/paper-session/review/previews/"),
)
