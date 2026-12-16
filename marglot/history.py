"""把可回放的批注操作和既有只读来源放在一条时间线上。"""

from __future__ import annotations

import hashlib
import json

from fastapi import HTTPException, Request

from . import activity, notes
from .objects import ObjectCatalog, reference
from .store import StoreError

LABEL = {
    "edit": "编辑批注",
    "close": "完结批注",
    "reopen": "重开批注",
    "delete": "删除批注",
    "restore": "恢复批注",
}
OPPOSITE = {
    "edit": "edit",
    "close": "reopen",
    "reopen": "close",
    "delete": "restore",
    "restore": "delete",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def capture(registry, pid, source, key, target):
    if source == "doc":
        thread = registry.store(pid).thread(int(key))
        item = next(row for row in thread if row["id"] == int(key))
        anchor = {"reply": item["id"]} if item["parent_id"] else {}
        return dict(
            history=thread,
            item=item,
            ref=reference("note", dict(paper=pid, note=thread[0]["id"]), anchor),
        )
    for row in registry.plugins.note_sources[source].scan(registry, pid):
        if str(row["id"]) == str(key) and all(
            target.get(k, "main" if k == "doc" else None) == v
            for k, v in row["target"].items()
        ):
            return row


def invoke(registry, pid, source, op, key, target, data):
    def run():
        if source == "doc":
            if op == "delete":
                registry.store(pid).delete(key)
                return {"deleted": key}
            return notes.document_action(registry, pid, op, key, target, data)
        return registry.plugins.note_sources[source].dispatch(
            registry, pid, op, key, target, data
        )

    if source != "doc" and op not in ("close", "reopen", "delete", "edit"):
        return run()
    if op not in OPPOSITE or (
        source == "doc" and (not str(key).isdecimal() or len(str(key)) > 18)
    ):
        return run()
    with activity.edit(registry, pid) as state:
        before = capture(registry, pid, source, key, target)
        if not before or not before.get("ref"):
            if op in ("edit", "delete") and source != "doc":
                raise HTTPException(409, "批注或原件已变化，请刷新")
            return run()
        if op in ("edit", "delete") and source != "doc" and op not in before["actions"]:
            raise HTTPException(403, "该批注不允许此操作")
        if source != "doc" and op == "edit":
            if not isinstance(data.get("text"), str) or not data["text"].strip():
                raise HTTPException(400, "请填写批注内容")
        with activity.expecting(before["history"]):
            result = run()
        after = None if op == "delete" else capture(registry, pid, source, key, target)
        if before != after:
            event = record(state, source, key, target, op, before, after,
                           stamp=result.pop("_revision", None) if isinstance(result, dict) else None)
            inverse = state["inverses"].get(event["id"])
            if inverse and isinstance(result, dict):
                result = dict(
                    result,
                    history_event=dict(id=event["id"], actions=[inverse["action"]]),
                )
        return result


def record(state, source, key, target, op, before, after, mode="", stamp=None):
    ref = (before or after)["ref"]
    group = digest([source, ref])
    previous = state.setdefault("inverses", {})
    for e in state.get("events", []):
        if e.get("group") == group:
            previous.pop(e["id"], None)
    item = (before or {}).get("item", {})
    if source != "doc" and op == "edit":
        # 历史回放须恢复真实留言，不能使用可能回退到引文的列表摘要。
        item = {"text": before["history"][0]["text"]}
    event = activity.publish(
        state,
        source,
        key,
        mode or op,
        LABEL[op],
        ref,
        group=group,
        author="user",
        text=item.get("text", "")[:500],
    )
    if op == "delete" and item.get("kind") == "decision":
        return event
    inverse = OPPOSITE[op]
    if source != "doc" and op in ("delete", "restore"):
        # 已领取的任务及提醒保留原记录，随所属批注一起隐藏或恢复。
        for task in state.get("tasks", {}).values():
            if task["ref"].get("anchor", {}).get("note") == key and task["ref"]["kind"] == ref["kind"]:
                if op == "delete":
                    task["note_deleted"] = True
                else:
                    task.pop("note_deleted", None)
    if op == "delete" and source != "doc":
        expected = stamp
    elif op == "delete":
        expected = [row for row in before["history"] if row["id"] != item["id"]]
    else:
        expected = after
    previous[event["id"]] = dict(
        target=target,
        op=inverse,
        expected=digest(expected),
        **({"revision": stamp} if stamp else {}),
        item=item,
        action="restore"
        if op == "delete"
        else "redo"
        if mode in ("undo", "restore")
        else "undo",
    )
    return event


def replay(registry, pid, data):
    with activity.edit(registry, pid) as state:
        event = next(
            (e for e in state.get("events", []) if e["id"] == data.get("id")), None
        )
        entry = state.get("inverses", {}).get(event["id"]) if event else None
        if not entry or entry["action"] != data.get("action"):
            raise HTTPException(409, "该操作已经失效")
        source, key, target = event["source"], event["key"], entry["target"]
        adapter = registry.plugins.note_sources.get(source)
        if not adapter or event["ref"]["kind"] not in registry.plugins.links:
            raise HTTPException(404, "来源未启用")
        op, item = entry["op"], entry["item"]
        stamp = None
        if op == "restore" and source != "doc":
            if "delete" not in adapter.actions or not entry.get("revision"):
                raise HTTPException(409, "来源不支持恢复")
            adapter.dispatch(registry, pid, op, key, target,
                             dict(action=op, id=key, revision=entry["revision"]))
            before = None
        elif op == "restore":
            store = registry.store(pid)
            current = store.thread(item["parent_id"]) if item["parent_id"] else []
            if digest(current) != entry["expected"]:
                raise HTTPException(409, "原对话已修改")
            with activity.expecting(current):
                store.restore_deleted(item)
            before = None
        else:
            before = capture(registry, pid, source, key, target)
            if not before or digest(before) != entry["expected"]:
                raise HTTPException(409, "对象或版本已变化，不能覆盖")
            with activity.expecting(before["history"]):
                if op == "delete" and source == "doc":
                    registry.store(pid).delete(key)
                elif op in adapter.actions:
                    payload = dict(action=op, id=key)
                    if op == "edit" and source != "doc":
                        payload.update(text=item["text"], revision=before["revision"])
                    elif op == "edit":
                        payload.update(
                            {
                                k: item[k]
                                for k in ("text", "tags", "lang", "category", "quote")
                            }
                        )
                    if op == "delete":
                        payload["revision"] = before["revision"]
                    result = adapter.dispatch(registry, pid, op, key, target, payload)
                    if op == "delete":
                        stamp = result["_revision"]
                else:
                    raise HTTPException(409, "来源不支持恢复")
        after = None if op == "delete" else capture(registry, pid, source, key, target)
        event = record(state, source, key, target, op, before, after, entry["action"], stamp)
        inverse = state["inverses"].get(event["id"])
        return dict(event, event=event, actions=[inverse["action"]] if inverse else [])


def legacy(rows):
    for row in rows:
        for idx, h in enumerate(row["history"] or [{}]):
            key = digest([row["ref"], idx, h])
            event = dict(
                id=key,
                source=row["source"],
                key=row["id"],
                title=row["text"][:128],
                ref=row["ref"],
                version=row["target"],
                action=h.get("action", "create"),
                author=h.get("author", "user"),
                text=h.get("text", row["text"]),
                created=h.get("created", h.get("created_at", "")),
            )
            if h.get("parent_id"):
                event["ref"] = dict(row["ref"], anchor={"reply": h["id"]})
            yield event
            if h.get("reply"):
                yield dict(
                    event,
                    id=key + "-reply",
                    author="agent",
                    action="reply",
                    text=h["reply"],
                    created=h.get("replied_at") or "",
                )


def routes(app, registry):
    path = "/api/papers/{pid}/history"

    @app.get(path)
    def timeline(request: Request, pid: str, url: str = ""):
        selected = None
        if url:
            result = ObjectCatalog(registry).resolve(url, str(request.base_url))
            if not result["ok"] or result["ref"]["identity"].get("paper", pid) != pid:
                raise HTTPException(404, "对象不可用")
            selected = result["ref"]
        data = notes.index(registry, pid)
        state = activity.snapshot(registry, pid)
        events = list(legacy(data["items"]))
        for e in state.get("events", []):
            if e["source"] == "task":
                task = state["tasks"][e["key"]]
                if (
                    task["source"] != "manual"
                    and task["source"] not in registry.plugins.note_sources
                ):
                    continue
            elif e["source"] not in registry.plugins.note_sources:
                continue
            events.append(e)
        for name, scan in registry.plugins.history_sources.items():
            try:
                events.extend([dict(e, source=name) for e in scan(registry, pid)])
            except Exception:
                data["unavailable"].append(name)
        out = []
        for event in events:
            ref = event.get("ref") or {}
            if (
                ref.get("kind") not in registry.plugins.links
                or ref.get("identity", {}).get("paper", pid) != pid
            ):
                continue
            if selected and any(
                digest(ref.get(k)) != digest(selected[k])
                for k in ("kind", "identity", "version", "anchor")
            ):
                continue
            entry = state.get("inverses", {}).get(event["id"])
            out.append(dict(event, actions=[entry["action"]] if entry else []))
        return dict(
            events=sorted(out, key=lambda e: e["created"], reverse=True),
            unavailable=data["unavailable"],
        )

    @app.post(path)
    def apply(pid: str, data: dict):
        registry.paper(pid)
        try:
            return replay(registry, pid, data)
        except (OSError, ValueError, KeyError, StoreError):
            raise HTTPException(409, "对象或版本已变化，无法恢复") from None
