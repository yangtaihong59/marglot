"""内置插件 pages：正文与各文档的 PDF 页数、距页数上限的余量、与上一轮的页数差。

- 后端：``document.payload`` 钩子给 /document 响应加 ``pages`` 字段；订阅 ``round.submitted``，
  把此刻各文档页数记入批注库 meta（键 ``pages_r<n>[:doc]``，与改造前相同）；
- 前端：顶栏页数胶囊与应用“文档管理”里的页数（static/shell/apps/docs.js）；
- 服务 ``pdf_pages(path)``：某个 PDF 的页数（供 pdf-view 等插件使用）。
配置沿用 config.toml 的 ``[[papers]] page_limit`` 与 paper-review.toml 的 ``page_limit``。
"""

from __future__ import annotations

from . import count as pagesmod
from ...plugins import Plugin, PluginContext


def _setup(ctx: PluginContext) -> None:
    ctx.add_hook("document.payload", lambda paper, doc, store, payload: {"pages": pagesmod.payload_pages(paper, doc, store)})
    ctx.on("round.submitted", lambda paper, submitted, store, **_: pagesmod.record_pages(paper, submitted, store))
    from .text import document, locate

    ctx.provide("pdf_text", lambda data: document(data, ctx.run_tool))
    ctx.provide("pdf_locate", locate)
    ctx.provide("pdf_pages", pagesmod.pdf_pages)  # 某个 PDF 的页数（按修改时间缓存；读不出时为 None）


PAGES = Plugin(
    name="pages", display_name="页数统计", category="阅读与导航", version="1", summary="PDF 页数、页数上限余量与较上一轮的页数差（顶栏胶囊与文档管理）",
    setup=_setup,
    capabilities=("exec:pdfinfo、pdftotext（读取 PDF 页数及原文坐标）", "write:批注库 meta pages_r<n>[:doc]（提交一轮时）"),
)
