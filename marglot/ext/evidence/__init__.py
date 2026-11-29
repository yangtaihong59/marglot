"""内置插件 evidence（后端）与 evidence-ui（前端）：证据与双重核实。

功能本身仍在 ``marglot.evidence*``、``static/evidence.js`` 中，没有改动；这里只是把它们接到插件核心上：
- evidence：HTTP 路由（/api/papers/{pid}/evidence…）、命令行 ``evidence`` 子命令、``serve --evidence-repo``；
- evidence-ui：证据徽标、抽屉、总览、筛选与 e/E 跳转（前端脚本与样式）；依赖 evidence。
"""

from __future__ import annotations

from pathlib import Path

from ...plugins import Plugin, PluginContext


def _setup_backend(ctx: PluginContext) -> None:
    from . import cli as evidence_cli, routes as evidence_routes

    def routes(app, services) -> None:
        repo = ctx.options.get("evidence_repo")  # serve --evidence-repo（宿主运行参数）
        evidence_routes.register(app, services["registry"], Path(repo).resolve() if repo else None, services["get_built"])

    def serve_args(parser) -> None:
        parser.add_argument("--evidence-repo", type=Path, default=None,
                            help="证据库所在的 papers checkout（默认同 --repo；预览时可指向工作树）")

    evidence_cli.PARSE_BIB = ctx.service("source-latex", "parse_bib_entries")
    ctx.add_routes(routes)
    ctx.add_command("evidence", evidence_cli.add_parser, evidence_cli.run)
    ctx.add_serve_args(serve_args)


def _setup_frontend(ctx: PluginContext) -> None:
    ctx.add_style("static/evidence.css")
    ctx.add_script("static/evidence.js")


EVIDENCE = Plugin(
    name="evidence", version="1", default=False, summary="证据与双重核实：主张库、AI 签名、作者确认的接口与命令行",
    setup=_setup_backend, requires=("source-latex",),
    capabilities=("write:<论文>/evidence/attestations.jsonl（作者确认，只追加）",
                  "write:<论文>/evidence/claims/（仅命令行）",
                  "exec:pdftotext、pdftoppm（仅命令行 check/crop/extract）"),
)
EVIDENCE_UI = Plugin(
    name="evidence-ui", version="1", default=False, summary="证据徽标、证据抽屉、总览与筛选（前端）",
    setup=_setup_frontend, requires=("evidence",),
)
