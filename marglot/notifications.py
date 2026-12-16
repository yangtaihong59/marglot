"""论文内事件按任务、对话折叠。原库回复本身就是持久记录，读取时无需另写一份。"""

from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException

from . import activity, notes, tasks
from .history import digest

DEFAULT = dict(reply=False, review=True, blocked=True, task=False, decision=True)
OPTIONAL = {"reply", "task"}


def preferences(profile):
    old = profile.get("settings", {})
    # 旧版只要切换任意一项，就会写下完整的四项默认值。新选择单独记录，保留原始值。
    if set(old) == {"reply", "review", "blocked", "task"}:
        old = {k: value for k, value in old.items() if k not in OPTIONAL}
    return DEFAULT | old | profile.get("subscriptions", {})


def decisions(registry, pid):
    for name, source in registry.plugins.note_sources.items():
        if source.decisions is None:
            continue
        try:
            for row in source.decisions(registry, pid):
                key = digest(["decision", name, row["ref"], row["created"]])
                yield dict(row, id=key, source=name, category="decision")
        except Exception:  # 可选来源故障不能隐藏其他待确认事项。
            continue


def replies(rows):
    for row in rows:
        if not row.get("ref"):
            continue
        for i, h in reversed(list(enumerate(row["history"]))):
            text = h.get("reply")
            if not text and h.get("author") == "agent" and h.get("action") == "reply":
                text = (
                    h.get("text")
                    or h.get("translation")
                    or h.get("reason")
                    or h.get("verdict")
                )
            if not text:
                continue
            created = (
                h.get("replied_at") or h.get("created_at") or h.get("created") or ""
            )
            ref = row["ref"]
            if h.get("parent_id"):
                ref = dict(ref, anchor={"reply": h["id"]})
            yield dict(
                id=digest([ref, i, text, created]),
                ref=ref,
                source=row["source"],
                category="reply",
                title=row["text"][:120],
                text=text,
                created=created,
            )
            break


def workspace(value):
    if type(value) not in (int, str) or len(str(value)) > 100:
        raise HTTPException(400, "工作区编号无效")
    return str(value) or "default"


def task_items(registry, state):
    items = []
    for key, event in state.get("notifications", {}).items():
        task = state["tasks"][key]
        if not tasks.visible(registry, task):
            continue
        category = (
            event["status"]
            if event["status"] in ("review", "blocked")
            and event["status"] == task["status"]
            else "task"
        )
        items.append(dict(event, category=category))
    return items


def view(registry, state, ws, incoming):
    profile = state.get("inboxes", {}).get(ws, {})
    settings = preferences(profile)
    muted = set(profile.get("muted", []))
    items = task_items(registry, state) + incoming
    now = activity.clock().isoformat()
    out = []
    for item in items:
        if (
            not settings[item["category"]]
            or item["id"] in muted
            or item["ref"]["kind"] not in registry.plugins.links
        ):
            continue
        flags = profile.get("flags", {}).get(item["id"], {})
        later = flags.get("later", "")
        out.append(
            dict(
                item,
                workspace=ws,
                read=flags.get("read", False),
                later=later if later > now else "",
            )
        )
    out.sort(
        key=lambda row: (
            not row["later"],
            not row["read"],
            row["category"] in ("review", "blocked", "decision"),
            row["created"],
        ),
        reverse=True,
    )
    return dict(
        items=out,
        settings=settings,
        workspace=ws,
        unread=sum(not r["read"] and not r["later"] for r in out),
    )


def routes(app, registry):
    path = "/api/papers/{pid}/notifications"

    @app.get(path)
    def get(pid: str, workspace: str = "default"):
        return inbox(pid, workspace)

    def inbox(pid, scope, data=None):
        ws = workspace(scope)
        registry.paper(pid)
        op = data.get("action") if data is not None else None
        patch = data.get("settings") if op == "settings" else {}
        if (
            not isinstance(patch, dict)
            or set(patch) - set(DEFAULT)
            or any(type(x) is not bool for x in patch.values())
        ):
            raise HTTPException(400, "未知通知类别或开关值")

        def incoming(state):
            prior = preferences(state.get("inboxes", {}).get(ws, {}))
            effective = prior | patch
            items = list(decisions(registry, pid)) if effective["decision"] else []
            if effective["reply"]:
                items.extend(replies(notes.index(registry, pid)["items"]))
            return items

        if data is None:
            state = activity.snapshot(registry, pid)
            return view(registry, state, ws, incoming(state))
        with activity.edit(registry, pid) as state:
            items = incoming(state)
            active = view(registry, state, ws, items)
            profile = state.setdefault("inboxes", {}).setdefault(ws, {})
            if op == "settings":
                newly = {
                    k for k in OPTIONAL if patch.get(k) and not active["settings"][k]
                }
                if newly:
                    # 事件编号区分同秒内的多次回复。用户处理过的提醒保留已读和稍后状态。
                    muted = set(profile.get("muted", []))
                    muted.update(
                        row["id"]
                        for row in items + task_items(registry, state)
                        if row["category"] in newly
                        and row["id"] not in profile.get("flags", {})
                    )
                    profile["muted"] = sorted(muted)
                profile.setdefault("subscriptions", {}).update(patch)
            elif op in ("read", "later", "read_all"):
                ids = [
                    row["id"]
                    for row in active["items"]
                    if op == "read_all" or row["id"] == data.get("id")
                ]
                if not ids and op != "read_all":
                    raise HTTPException(409, "通知已更新，请刷新")
                read = data.get("read", True)
                if type(read) is not bool:
                    raise HTTPException(400, "已读须为布尔值")
                for key in ids:
                    flags = profile.setdefault("flags", {}).setdefault(key, {})
                    if op == "later":
                        seconds = data.get("seconds", 3600)
                        if type(seconds) is not int or not 0 <= seconds <= 31536000:
                            raise HTTPException(400, "提醒时间应为一年以内的秒数")
                        flags.update(
                            read=False,
                            later=(
                                activity.clock() + timedelta(seconds=seconds)
                            ).isoformat(),
                        )
                    else:
                        flags.update(read=read, later="")
            else:
                raise HTTPException(400, "未知通知操作")
            return view(registry, state, ws, items)

    @app.post(path)
    def post(pid: str, data: dict, workspace: str = "default"):
        return inbox(pid, data.get("workspace", workspace), data)
