"""内置插件 zh-en-sync：中英同步检查（逐段同步状态、同步点 tag、告警）。

- 钩子 ``doc.sync``：对声明参与同步检查的中英文档运行 ``zh_en_sync.py check --json``（经 marglot.tools，只读），
  给出逐段状态、全局告警与页头的同步点（读稿件的 SYNC.json）；
- 钩子 ``round.sync_tag``：提交一轮时记下稿件当前的同步点 tag（批注库 rounds.sync_tag）；
- 前端由插件 sync-badges 提供（同步徽标、缺段折叠条的状态、“已同步”标记开关、信息栏的同步点一行）。

检查脚本默认用随 Marglot 分发的本包 ``zh_en_sync.py``；``config.toml`` 的 ``[defaults] sync_tool`` /
``[[papers]] sync_tool``（旧键，照常生效）或 ``[plugins.zh-en-sync] tool``（相对仓库根目录，优先）可改用别的脚本。
"""

from __future__ import annotations

import json
from pathlib import Path

from ... import gitinfo
from ...plugins import Plugin, PluginContext
from . import check as syncstate

BUNDLED_TOOL = Path(__file__).resolve().parent / "zh_en_sync.py"


def tool_path(paper, repo: Path, override: str | None = None) -> Path:
    """同步检查脚本：[plugins.zh-en-sync] tool > [[papers]] / [defaults] 的 sync_tool（都相对仓库根目录）> 随包的脚本。"""
    if override:
        return (repo / override).resolve()
    configured = (getattr(paper, "settings", {}) or {}).get("sync_tool")
    return (repo / configured).resolve() if configured else BUNDLED_TOOL


def sync_file(doc) -> Path:
    return doc.root / "SYNC.json"


def header(repo: Path, doc, check: dict) -> dict:
    sync_state = {}
    state_path = sync_file(doc)
    if state_path.is_file():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            sync_state = {"tag": data.get("tag"), "utc": data.get("utc")}
        except ValueError:
            pass
    tag = sync_state.get("tag")
    if tag:
        sync_state["exists"] = bool(gitinfo.resolve(repo, tag))
    result = check.get("result") or {}
    return {**sync_state, "check_ok": check.get("ok"), "check_exit": check.get("exit"),
            "check_error": check.get("error"), "warnings": len(result.get("warnings", []))}


def round_tag(paper) -> str | None:
    """提交一轮时的同步点：正文所在目录（无正文时稿件目录）的 SYNC.json 中的 tag。"""
    state_file = paper.doc("main").root / "SYNC.json" if "main" in {d.id for d in paper.docs()[0]} \
        else paper.manuscript / "SYNC.json"
    if state_file.is_file():
        try:
            return json.loads(state_file.read_text(encoding="utf-8")).get("tag")
        except ValueError:
            return None
    return None


def _setup(ctx: PluginContext) -> None:
    override = ctx.config.get("tool")

    def check(pipe) -> dict:
        from ...document import NO_SYNC

        doc = pipe.doc
        tool = tool_path(pipe.paper, pipe.repo, override)
        result = syncstate.run_check(tool, doc.root) if doc.sync else dict(NO_SYNC)
        per_id, global_sync = syncstate.states(result)
        return {"check": result, "per_id": per_id, "global": global_sync, "header": header(pipe.repo, doc, result)}

    ctx.add_hook("doc.sync", check)
    ctx.add_hook("round.sync_tag", round_tag)


ZH_EN_SYNC = Plugin(
    name="zh-en-sync", version="1", default=False, summary="中英同步检查：逐段同步状态、同步点与告警（zh_en_sync.py check --json）",
    setup=_setup, requires=("source-latex",),
    capabilities=("exec:python（运行 zh_en_sync.py check --json，只读；默认随包的 marglot/ext/zh_en_sync/zh_en_sync.py）",),
)
