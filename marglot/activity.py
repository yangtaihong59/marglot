"""每篇论文一个事务域。只读查看不创建状态，任务与事件在同一笔事务发布。"""

from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from .sidecar import VersionedRecords


def clock():
    return datetime.now(timezone.utc)


def ledger(registry, pid):
    return VersionedRecords(registry.state_dir(pid) / "workspace" / "activity.sqlite")


def snapshot(registry, pid):
    return next((record for _, _, record in ledger(registry, pid).all("review")), {})


@contextmanager
def edit(registry, pid):
    with ledger(registry, pid).edit("review", "1") as state:
        offset = len(state.get("events", []))
        yield state
        committed = state.get("events", [])[offset:]
    for event in committed:
        registry.plugins.emit("activity.changed", pid=pid, change=event)


def publish(state, source, key, action, title, ref, **details):
    event = dict(
        id=uuid4().hex,
        source=source,
        key=key,
        action=action,
        title=title,
        ref=ref,
        created=clock().isoformat(),
        **details,
    )
    state.setdefault("events", []).append(event)
    if source == "task" and action not in {"progress", "create", "claim"}:
        alerts = state.setdefault("notifications", {})
        # 受阻任务仅改负责人时，保留原提醒的编号、说明和用户标记。
        if not (action == "assign" and event.get("status") == "blocked" and key in alerts):
            alerts[key] = event
    return event


# 历史回放必须在来源自己的写锁内复查，不能仅靠展示时的版本判断。

_expected = ContextVar("expected_history", default=None)


@contextmanager
def expecting(history):
    token = _expected.set(history)
    try:
        yield
    finally:
        _expected.reset(token)


def guard(history):
    if _expected.get() is not None and _expected.get() != history:
        from .store import StoreError

        raise StoreError("对象已变化，不能覆盖后续操作", 409)
