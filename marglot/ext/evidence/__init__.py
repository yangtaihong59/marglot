"""内置插件 evidence（后端）与 evidence-ui（前端）：证据与双重核实。

- evidence：HTTP 路由（/api/papers/{pid}/evidence…）、命令行 ``evidence`` 子命令、``serve --evidence-repo``；
- evidence-ui：应用“证据”与文档扩展（主张标记与徽标、总览、筛选与 e / Shift+E 跳转，static/shell/apps/evidence.js）
  与样式 evidence.css；依赖 evidence。
"""

from __future__ import annotations

from pathlib import Path

from ...plugins import Plugin, PluginContext


def _setup_backend(ctx: PluginContext) -> None:
    from . import cli as evidence_cli, routes as evidence_routes

    repo = ctx.options.get("evidence_repo")
    evidence_repo = Path(repo).resolve() if repo else None

    def routes(app, services) -> None:
        evidence_routes.register(app, services["registry"], evidence_repo, services["get_built"])

    def reference_sources(paper):
        store = evidence_routes.evidence_store(paper, evidence_repo)
        claims, _ = store.claims()
        for claim in claims:
            for source in claim.get("sources") or []:
                if isinstance(source, dict) and source.get("bib") and source.get("pdf"):
                    yield source
            for entry in claim.get("evidence") or []:
                source = entry.get("source") or {}
                if (entry.get("kind") == "excerpt" and isinstance(source, dict)
                        and source.get("bib") and source.get("pdf")):
                    yield source

    def reference_files(paper, key):
        return (source["pdf"] for source in reference_sources(paper) if source["bib"] == key)

    def excerpts(paper, key):
        from .projection import project

        return project(evidence_routes.evidence_store(paper, evidence_repo), key)

    def resolve(registry, link):
        paper = registry.paper(link["paper"])
        doc = registry.doc(paper.id, link["doc"])
        store = evidence_routes.evidence_store(paper, evidence_repo)
        claim = store.claim(link["claim"])
        if claim.get("doc", "main") != doc.id or claim["id"] != link["claim"]:
            raise ValueError("主张不属于这份文档")
        return dict(link, paper=paper.id)

    ctx.add_link("evidence", path=("paper", "doc", "claim"), title="证据主张", resolve=resolve)
    ctx.add_hook("doc.reference_keys", lambda paper: (s["bib"] for s in reference_sources(paper)))
    ctx.add_hook("doc.reference_pdf", reference_files)
    ctx.add_hook("doc.reference_excerpts", excerpts)

    def serve_args(parser) -> None:
        parser.add_argument("--evidence-repo", type=Path, default=None,
                            help="证据库所在的 papers checkout（默认同 --repo；预览时可指向工作树）")

    evidence_cli.PARSE_BIB = ctx.service("source-latex", "parse_bib_entries")
    ctx.add_routes(routes)
    ctx.add_command("evidence", evidence_cli.add_parser, evidence_cli.run, group="evidence",
                    actions=evidence_cli.mcp_actions())
    ctx.add_serve_args(serve_args)


def _setup_frontend(ctx: PluginContext) -> None:
    ctx.add_style("static/evidence.css")


EVIDENCE = Plugin(
    name="evidence", display_name="证据", category="写作质量", version="1", default=False, summary="证据与双重核实：主张库、AI 签名、作者确认的接口与命令行",
    setup=_setup_backend, requires=("source-latex",),
    capabilities=("write:<论文>/evidence/attestations.jsonl（作者确认，只追加）",
                  "read:roots.toml 映射的数据文件和固定提交（经 gitinfo 只读查询）",
                  "write:<论文>/evidence/data/（仅命令行）",
                  "write:<论文>/evidence/claims/（仅命令行）",
                  "exec:pdftotext、pdftoppm（仅命令行 check/crop/extract）"),
)
EVIDENCE_UI = Plugin(
    name="evidence-ui", display_name="证据界面", category="写作质量", version="1", default=False, summary="证据徽标、应用“证据”（总览与单条主张）与筛选（前端）",
    setup=_setup_frontend, requires=("evidence",),
)
