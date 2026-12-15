"""内置插件 figures：正文图片登记；PDF 图在浏览器里用 pdf.js 按显示宽度与像素密度渲染（矢量清晰，前端是文档扩展 static/shell/ext/figures.js）。

- 钩子 ``doc.assets``：渲染前按稿件的 \\graphicspath 配好图片登记表（存在 ``PaperState.ext["figures"]``，跨构建保留），
  渲染器据此给 \\includegraphics 生成 <img>；
- 钩子 ``doc.signature``：登记过的图片源文件改动时更新页面版本；
- 钩子 ``doc.rebuilt``：rebuild 缓存回执含 ``figures``（登记的图），文字模式给出“插图 n 张（PDF n）”；
- HTTP：``GET /api/papers/{pid}/figures/{fid}.{pdf|png|jpg|jpeg}``（只按登记过的编号与扩展名提供源文件）。
关闭后渲染器拿不到图片登记表，正文中的图片显示为“图片插件未启用”占位，图片接口不存在。
"""

from __future__ import annotations

import re

from fastapi import HTTPException
from fastapi.responses import FileResponse

from ...plugins import Plugin, PluginContext
from .registry import MEDIA_TYPES, FigureRegistry

LANGS = ("zh", "en")
KEY = "figures"  # PaperState.ext 里本插件的键


def registry_of(state) -> FigureRegistry | None:
    """某个文档（PaperState）已登记的图片；还没解析过时为 None。"""
    return state.ext.get(KEY)


def attach(pipe, envs) -> FigureRegistry:
    figures = pipe.ext.get(KEY)
    if figures is None:
        figures = pipe.ext[KEY] = FigureRegistry(pipe.paper.id, pipe.paper.dir, pipe.paper.manuscript, {}, doc_id=pipe.doc.id)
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
    figures = registry_of(state)
    items = [{"id": ref.id, "file": str(ref.source), "pdf": ref.pdf} for ref in (figures.items.values() if figures else [])]
    lines = [f"  插图 {len(items)} 张（PDF {sum(i['pdf'] for i in items)}，浏览器按显示宽度渲染）"] if items else []
    return {"fields": {"figures": items}, "lines": lines}


def routes(app, services) -> None:
    registry = services["registry"]

    @app.get("/api/papers/{pid}/figures/{fid}.{ext}")
    def figure(pid: str, fid: str, ext: str, doc: str | None = None) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{16}", fid) or "." + ext not in MEDIA_TYPES:
            raise HTTPException(404, "图片编号不合法")
        figures = registry_of(registry.state(pid, doc))
        path = figures.file(fid, ext) if figures is not None else None
        if path is None:
            raise HTTPException(404, "没有这张图")
        # 地址里带版本号 v（源文件修改时间），图改了换新地址。
        return FileResponse(path, media_type=MEDIA_TYPES["." + ext], headers={"Cache-Control": "private, max-age=3600"})


def _setup(ctx: PluginContext) -> None:
    ctx.add_hook("doc.assets", attach)
    ctx.add_hook("doc.signature", signature_parts)
    ctx.add_hook("doc.rebuilt", rebuilt)
    ctx.add_routes(routes)
    ctx.add_style("static/figures.css")


FIGURES = Plugin(
    name="figures", display_name="文档图片", category="稿件解析与渲染", version="2", summary="文档图片：PDF 图由浏览器里的 pdf.js 按显示宽度渲染（矢量清晰），PNG / JPG 原样显示",
    setup=_setup, requires=("source-latex",),
)
