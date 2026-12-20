"""内置插件 lang-sync：多语言逐段同步（N 种语言平等，状态来自 lang_sync.py，SYNC.json 为 v2）。

- 钩子 ``doc.sync``：SYNC.json 是 v2（或尚无 SYNC.json 而语言不少于两种）时，运行 ``lang_sync.py status`` 与 ``check``
  （经 marglot.tools），给出逐段状态（synced / ahead / behind / diverged / missing / unaligned / deleted_in）、告警与页头同步点；
  v1 稿件须先运行 migrate-langs；
- 钩子 ``round.sync_tag``：v2 文件的同步点 tag（``lang-sync/N``）；旧的 ``zh-en-sync/*`` 标签只读保留；
- 数字写法与术语匹配规则来自语言档案（``lang.profile``），生成临时 ``--lang-rules`` 交给脚本，脚本内置规则仅兜底；
- 写入（对齐一段、以某语言为准）走 ``POST /api/papers/{pid}/docs/{doc}/sync/…``（受 X-Paper-Review 写入守卫保护），
  命令行为 ``marglot sync status|tasks|align|check|mark``；记录对齐人：网页为“用户”，命令行与 MCP 为调用方署名。
- “以 A 为准”只改状态不改文字：把其余发生了改动的语言按 ``align --only <语言> --note`` 标为已跟进。
"""

from __future__ import annotations

import json

from ...plugins import Plugin, PluginContext
from . import cli as syncli, state
from .service import BUNDLED_TOOL, PREFER_NOTE, LangSync  # noqa: F401


def _setup(ctx: PluginContext) -> None:
    service = LangSync(ctx)

    def doc_sync(pipe) -> dict | None:
        if not state.owned(pipe.doc):
            return None
        return service.doc_sync(pipe.paper, pipe.repo, pipe.doc)

    def round_tag(paper) -> str | None:
        try:
            doc = paper.doc("main")
        except KeyError:
            return None
        if state.version(doc) != 2:
            return None
        try:
            return json.loads(state.sync_file(doc).read_text(encoding="utf-8")).get("tag")
        except (OSError, ValueError):
            return None

    ctx.add_hook("doc.sync", doc_sync)
    ctx.add_hook("round.sync_tag", round_tag)
    ctx.add_routes(service.routes)
    ctx.add_command("sync", syncli.add_parser, lambda cfg, paper, args: syncli.run(service, cfg, paper, args),
                    group="paper", actions=syncli.ACTIONS, mcp=syncli.MCP)


LANG_SYNC = Plugin(
    name="lang-sync", display_name="多语言同步", category="多语言同步", version="1", default=False,
    summary="多语言逐段同步：N 种语言平等的同步状态、对齐与告警（lang_sync.py，SYNC.json v2）",
    setup=_setup, requires=("source-latex",),
    capabilities=("exec:python（随包的 lang_sync.py，只读 status/check，对齐与标记时写入稿件的 SYNC.json 与 SYNC.md）",),
)
