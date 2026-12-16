"""人工领取、按类型分配与独立验收。批注提供候选任务，首次操作后单独持久化。"""
from __future__ import annotations

from datetime import timedelta
import hashlib
import json
from uuid import uuid4

from fastapi import HTTPException

from . import activity, notes
from .objects import ObjectCatalog, reference
from .output import emit

LABELS = dict(open="待领取", claimed="处理中", blocked="受阻", paused="已暂停",
              review="待确认", done="已完成", cancelled="已取消")
STEPS = {
    "open": {"claim": "claimed", "pause": "paused", "assign": "open"},
    "claimed": {"progress": "claimed", "block": "blocked", "pause": "paused", "submit": "review"},
    "blocked": {"resume": "open", "pause": "paused", "assign": "blocked"},
    "paused": {"resume": "open", "assign": "paused"},
    "review": {"confirm": "done", "revise": "open"},
    "done": {"reopen": "open"}, "cancelled": {"reopen": "open"},
}
for _state in ("open", "claimed", "blocked", "paused", "review"):
    STEPS[_state]["cancel"] = "cancelled"


def string(data, field, default="", limit=256):
    value = data.get(field, default)
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{field} 需要不超过 {limit} 个字符的文本")
    return value.strip()


def number(data, field, low, high, default):
    value = data.get(field, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{field} 必须为 {low} 到 {high} 之间的整数")
    return value


def checked(registry, pid, value):
    result = ObjectCatalog(registry).resolve(value)
    if not result["ok"]:
        raise ValueError(result["reason"])
    ref = result["ref"]
    if ref["identity"].get("paper", pid) != pid:
        raise ValueError("对象属于另一篇论文")
    return ref


def new(key, source, kind, title, ref, priority=2, assignee="", created=""):
    return dict(id=key, source=source, type=kind, title=title, ref=ref, priority=priority,
                assignee=assignee, status="open", revision=0, history=[], artifacts=[], progress=0,
                created=created, updated=created, text="", lease_until="")


def proposals(registry, pid):
    data = notes.index(registry, pid, pending=True)
    rows = {}
    for task in data["tasks"]:
        if not task.get("ref"):
            continue
        identity = [task["source"], task["ref"], task.get("id"), task["item"], task["kind"]]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:32]
        row = new(key, task["source"], task["kind"], task["text"] or task["kind"],
                  task["ref"], created=task.get("created", ""))
        row["origin"] = task
        rows[key] = row
    return rows, data["unavailable"]


def visible(registry, task):
    return (not task.get("note_deleted") and task["ref"]["kind"] in registry.plugins.links and
            (task["source"] == "manual" or task["source"] in registry.plugins.note_sources))


def describe(row):
    expired = bool(row["lease_until"] and row["lease_until"] <= activity.clock().isoformat())
    actions = list(STEPS[row["status"]])
    if expired:
        actions = ["claim", "pause", "cancel"]
    return dict(row, actions=actions, expired=expired, label=LABELS[row["status"]])


def listing(registry, pid, *, formal=False, **filters):
    """简报看板只读当前论文已登记任务，不扫描来源待办或复制简报。"""
    pid = registry.paper(pid).id
    pending, unavailable = ({}, []) if formal else proposals(registry, pid)
    state = activity.snapshot(registry, pid)
    routes = state.get("routes", {})
    for row in pending.values():
        row["assignee"] = routes.get(row["type"], "")
    rows = (pending | state.get("tasks", {})).values()
    rows = [describe(r) for r in rows if visible(registry, r) and all(not v or r.get(k) == v for k, v in filters.items())]
    rows.sort(key=lambda r: (r["priority"], r["updated"]), reverse=True)
    return dict(tasks=rows, routes=routes, unavailable=unavailable)


def change(registry, pid, data, *, operator="user"):
    pid = registry.paper(pid).id
    op = string(data, "action")
    if operator == "agent" and op not in {"claim", "progress", "block", "pause", "resume", "submit"}:
        raise HTTPException(403, "请由用户执行该操作")
    key = string(data, "id")
    assignee = string(data, "assignee", limit=80)
    text = string(data, "text", limit=8000)
    kind = string(data, "type", "general", 64)
    if not kind:
        raise ValueError("任务类型不能为空")
    proposal = None
    if op not in ("create", "route") and data.get("revision") == 0:
        proposal = proposals(registry, pid)[0].get(key)
    with activity.edit(registry, pid) as state:
        rows = state.setdefault("tasks", {})
        routing = state.setdefault("routes", {})
        now = activity.clock()
        if op == "route":
            if assignee:
                routing[kind] = assignee
            else:
                routing.pop(kind, None)
            return dict(routes=routing)
        if op == "create":
            title = string(data, "title", text, 500)
            if not title:
                raise ValueError("请输入任务标题")
            default = reference("doc", dict(paper=pid, doc="main"))
            ref = checked(registry, pid, data.get("ref") or data.get("url") or default)
            key = uuid4().hex
            row = new(key, "manual", kind, title, ref, number(data, "priority", 1, 3, 2),
                      assignee or routing.get(kind, ""), now.isoformat())
        else:
            row = rows.get(key, proposal)
            if not row or not visible(registry, row):
                raise HTTPException(404, "任务不存在或来源未启用")
            if type(data.get("revision")) is not int or row["revision"] != data["revision"]:
                raise HTTPException(409, "任务已变化，请刷新后再操作")
            if op not in describe(row)["actions"]:
                raise HTTPException(409, "当前任务状态不允许此操作")
            if not row["revision"]:
                row["assignee"] = routing.get(row["type"], "")
            if op == "claim":
                if not assignee or (not describe(row)["expired"] and row["assignee"] not in ("", assignee)):
                    raise HTTPException(409, "请指定正确的领取人")
                checked(registry, pid, row["ref"])
                row["assignee"] = assignee
            elif op == "assign":
                row["assignee"] = assignee
                row["priority"] = number(data, "priority", 1, 3, row["priority"])
            elif operator == "agent" and (not assignee or assignee != row["assignee"]):
                raise HTTPException(403, "只允许当前负责人处理")
            if op == "submit":
                checked(registry, pid, row["ref"])
                outputs = data.get("artifacts", [])
                if not isinstance(outputs, list) or len(outputs) > 32 or not (outputs or text):
                    raise ValueError("请提供结果说明或产物引用")
                row["artifacts"] = [checked(registry, pid, item) for item in outputs]
                row["progress"] = 100
            if op == "progress":
                row["progress"] = number(data, "progress", 0, 100, row["progress"])
            if op in ("reopen", "revise"):
                row["progress"] = 0
            row["status"] = "claimed" if op == "claim" else STEPS[row["status"]][op]
        row["lease_until"] = ((now + timedelta(seconds=number(data, "lease_seconds", 1, 86400, 1800))).isoformat()
                              if row["status"] == "claimed" else "")
        row["revision"] += 1
        row["updated"] = now.isoformat()
        if text:
            row["text"] = text
        event = activity.publish(state, "task", key, op, row["title"], row["ref"], status=row["status"],
                                 author=operator, text=text, revision=row["revision"], assignee=row["assignee"],
                                 progress=row["progress"], artifacts=row["artifacts"])
        row["history"].append(event)
        rows[key] = row
        return describe(row)


def routes(app, registry):
    path = "/api/papers/{pid}/tasks"

    @app.get(path)
    def get(pid: str, status: str = "", assignee: str = "", source: str = "", formal: bool = False):
        return listing(registry, pid, formal=formal, status=status, assignee=assignee, source=source)

    @app.post(path)
    def post(pid: str, data: dict):
        try:
            return change(registry, pid, data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None


def parser(sub, add_common):
    p = sub.add_parser("tasks", help="任务列表、手动领取与提交。完成后由用户验收。")
    add_common(p)
    p.add_argument("op", nargs="?", choices=("list", "show", "claim", "progress", "block", "pause", "resume",
                                            "complete", "submit",
                                            ))
    p.add_argument("--paper", required=True)
    p.add_argument("--data", help="JSON 对象，可含 action、id、revision、assignee、text、progress、artifacts")
    for name in ("id", "title", "type", "assignee", "text", "url", "status"):
        p.add_argument("--" + name)
    for name in ("revision", "progress", "priority", "lease-seconds"):
        p.add_argument("--" + name, type=int)


def run(cfg, args, host):
    from .server import Registry

    registry = Registry(cfg, args.state_dir, host)
    body = json.loads(args.data or "{}")
    if not isinstance(body, dict):
        raise ValueError("--data 必须是 JSON 对象")
    for name in ("id", "title", "type", "assignee", "text", "url", "status", "revision", "progress", "priority", "lease_seconds"):
        if getattr(args, name) is not None:
            body[name] = getattr(args, name)
    op = args.op or body.get("action", "list")
    try:
        if op in ("list", "show"):
            if op == "show" and not body.get("id"):
                raise ValueError("请指定任务 id")
            result = listing(registry, args.paper, **{k: body.get(k) for k in ("id", "assignee", "status", "type")})
            if op == "show":
                if not result["tasks"]:
                    raise ValueError("任务不存在或来源未启用")
                result = result["tasks"][0]
            else:
                for row in result["tasks"]:
                    row.pop("history")
        else:
            body["action"] = "submit" if op == "complete" else op
            result = change(registry, args.paper, body, operator="agent")
    except HTTPException as exc:
        raise ValueError(exc.detail) from None
    return emit(json.dumps(result, ensure_ascii=False), hint="按 --id 读取单项，或重定向到本机文件。")
