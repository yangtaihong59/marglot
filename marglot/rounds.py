"""提交一轮（网页“提交”与命令行 ``round submit`` 共用）。"""

from __future__ import annotations

from pathlib import Path

from . import gitinfo
from .document import manuscript_prefix


def submit(cfg, paper, store, host, note: str | None, state_dir: Path) -> dict:
    """记下 HEAD、同步点（钩子 round.sync_tag）与稿件快照，结束当前轮，发出事件 round.submitted。"""
    head = gitinfo.head(cfg.repo)
    sync_tag = host.hook("round.sync_tag")  # 稿件当前的同步点（没有提供者时不记）
    tag = sync_tag(paper) if sync_tag else None
    # 记下此刻的稿件（工作区，含未提交改动），作为下一轮“和上一轮对比”的基准。
    number = store.current_round()["round"]
    snap = gitinfo.snapshot(cfg.repo, manuscript_prefix(paper, cfg.repo),
                            f"refs/paper-review/{paper.name}/round-{number}",
                            f"paper-review: {paper.name} 第 {number} 轮提交时的稿件快照")
    submitted = store.submit_round(commit=head.get("commit"), sync_tag=tag,
                                   note=str(note or "")[:2000] or None, snapshot=snap)
    host.emit("round.submitted", paper=paper, state_dir=state_dir, submitted=submitted, store=store)
    return {"submitted": submitted, "current": store.current_round()}
