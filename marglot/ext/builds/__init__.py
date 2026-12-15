"""内置插件 builds：文档的编译（按 paper-review.toml 的 build 命令）与构建状态。

- ``doc.status`` 钩子：文档清单每项附加 ``status``（PDF 时间、是否比源文件旧、最近一次编译与解析）；
- ``doc.compile`` 钩子：``POST /rebuild?compile=1`` 与 ``rebuild --compile`` 经它编译；插件关闭时两者都报“未启用”；
- 前端：应用“文档管理”里的构建状态、PDF/解析/编译时间与“编译并解析”按钮（static/shell/apps/docs.js）。
"""

from __future__ import annotations

from . import compile as builds
from ...plugins import Plugin, PluginContext


def _status(paper, doc, state_dir, parsed) -> dict:
    return {"status": builds.doc_status(paper, doc, state_dir, parsed)}


def _setup(ctx: PluginContext) -> None:
    ctx.allow_tools(ctx.config.get("tools", []))  # [plugins.builds] tools = ["make", …]：追加允许的编译命令
    ctx.add_hook("doc.status", _status)
    ctx.add_hook("doc.compile", lambda paper, doc, state_dir, langs=None: builds.compile_doc(paper, doc, state_dir, run=ctx.run_tool, langs=langs))


BUILDS = Plugin(
    name="builds", display_name="编译", category="编译与导出", version="1", default=False, summary="按 paper-review.toml 的 build 命令编译文档；文档管理里的构建状态与“编译并解析”",
    setup=_setup,
    capabilities=("exec:latexmk、xelatex、pdflatex、lualatex、bibtex、biber（保存源码后可能自动执行 paper-review.toml 中的 build 命令，只能用这些"
                  "可执行文件，其余须在 [plugins.builds] tools 里追加；参数列表、不经 shell，网页可触发）",
                  "write:<论文>/paper-session/review/builds/"),
)
