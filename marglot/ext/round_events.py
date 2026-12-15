"""内置插件 round-events：提交一轮批注后写事件文件，供统筹守望。

订阅核心事件 ``round.submitted``，写 ``<state>/events/round-<轮>-<UTC>.json``（格式与改造前相同）。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..plugins import Plugin, PluginContext


def write_event(paper, state_dir: Path, submitted: dict, store) -> Path | None:
    try:
        per_doc = {k: v.get("total", 0) for k, v in store.doc_counts().items()}
        round_counts: dict[str, int] = {}
        for note in store.list(round=submitted["round"]):
            round_counts[note["doc"]] = round_counts.get(note["doc"], 0) + 1
        out = state_dir / "events"
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc)
        event = {"event": "round_submitted", "paper": paper.id, "paper_dir": paper.name, "round": submitted["round"],
                 "count": submitted["count"], "docs": round_counts, "doc_totals": per_doc,
                 "submitted_at": submitted.get("submitted_at"),
                 "commit": submitted.get("commit_sha"), "sync_tag": submitted.get("sync_tag"),
                 "note": submitted.get("note"), "written_at": stamp.isoformat(timespec="seconds")}
        path = out / f"round-{submitted['round']}-{stamp.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(event, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


def _setup(ctx: PluginContext) -> None:
    ctx.on("round.submitted", write_event)


ROUND_EVENTS = Plugin(
    name="round-events", display_name="轮次事件", category="批注与协作轮次", version="1", default=False, summary="提交一轮后写 events/round-<轮>-<UTC>.json，供统筹守望",
    setup=_setup, capabilities=("write:<论文>/paper-session/review/events/",),
)
