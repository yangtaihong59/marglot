"""内置插件 source-latex 与 render-latex：LaTeX 稿件的文档源（\\input 遍历、%%¶ 编号块、导言区宏、aux/bbl）
与渲染（数学、引用、表格、未知宏 → HTML 节点）。实现在本包的 pipeline（及 structure、render、texutil、macros、
auxdata、diff）。

核心的文档流水线只经钩子 ``doc.source`` / ``doc.render`` 调用它们，按 ``marglot.model`` 的条目合同取结果；
两者都关闭时 /document 返回“没有启用文档源与渲染插件”。

source-latex 对其他插件公开的服务（取用方须在 requires 里声明 source-latex）：
- ``katex_macros(macros) -> dict``：把导言区宏（``env.macros``）转成 KaTeX 宏表；
- ``parse_bib_entries(paths) -> dict``：读 .bib 条目。
"""

from __future__ import annotations

from ...plugins import Plugin, PluginContext
from . import pipeline as latex
from .auxdata import parse_bib_entries
from .crossrefs import scan as scan_crossrefs
from .diff import pack_tokens, unpack_tokens
from .macros import katex_macros


def _setup_source(ctx: PluginContext) -> None:
    ctx.add_hook("doc.source", latex.source)
    ctx.provide("katex_macros", katex_macros)
    ctx.provide("parse_bib_entries", parse_bib_entries)
    ctx.provide("scan_crossrefs", scan_crossrefs)


def _setup_render(ctx: PluginContext) -> None:
    ctx.add_hook("doc.render", latex.render)
    ctx.provide("diff_tokens", (pack_tokens, unpack_tokens))


SOURCE_LATEX = Plugin(
    name="source-latex", display_name="源码解析", category="稿件解析与渲染", version="1", summary="LaTeX 文档源：\\input 遍历、%%¶ 编号分块、导言区宏与共享表体（只读）",
    setup=_setup_source, capabilities=("read:稿件工作区与 git 历史中的 .tex（经核心的 FileProvider）",),
)
RENDER_LATEX = Plugin(
    name="render-latex", display_name="文档渲染", category="稿件解析与渲染", version="1", summary="LaTeX 渲染：数学、引用与编号（取自 .aux/.bbl）、表格、未知宏标注",
    setup=_setup_render, requires=("source-latex",),
    capabilities=("read:构建产物 .aux/.bbl 与 .bib",),
)
