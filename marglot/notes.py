"""跨来源批注。只读索引由各存储实现，写操作始终以网页用户身份交回所属插件。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException

from .store import StoreError


@dataclass(frozen=True)
class NoteSource:
    owner: str
    actions: tuple[str, ...]
    scan: Callable
    dispatch: Callable
    decisions: Callable | None = None


def index(registry, pid, source=None, pending=None, closed=None):
    sources = registry.plugins.note_sources
    registry.paper(pid)
    selected = sources if source is None else {source: sources[source]}
    items, tasks, unavailable = [], [], []
    for name, adapter in selected.items():
        try:
            rows = list(adapter.scan(registry, pid))
        except Exception:  # 异常隔离，第三方来源不能中断其他来源或透出路径
            unavailable.append(name)
            continue
        for row in rows:
            if ((pending is not None and row["pending"] != pending)
                    or (closed is not None and row["closed"] != closed)):
                continue
            if row["pending"]:
                tasks.extend(dict(t, source=name, target=row["target"], ref=row.get("ref")) for t in row["tasks"] if t["status"] == "pending")
            if row["id"] is not None:  # 独立的文档级任务没有批注
                items.append(dict(row, source=name))
    return dict(sources=list(selected), capabilities={k: v.actions for k, v in selected.items()},
                items=items, tasks=tasks, unavailable=unavailable)


def routes(app, registry, sources):
    path = "/api/papers/{pid}/notes"

    def provider(name):
        if not isinstance(name, str) or name not in sources:
            raise HTTPException(404, "没有启用这个批注来源")
        return sources[name]

    @app.get(path)
    def list_notes(pid: str, source: str | None = None, pending: bool | None = None, closed: bool | None = None):
        if source is not None:
            provider(source)
        return index(registry, pid, source, pending, closed)

    @app.post(path)
    def invoke(pid: str, data: dict):
        registry.paper(pid)
        source = data.pop("source", None)
        adapter = provider(source)
        action = data.get("action")
        if action not in adapter.actions:
            raise HTTPException(400, "此来源不支持该操作")
        target = data.pop("target", {})
        if not isinstance(target, dict) or not all(isinstance(v, str) for v in target.values()):
            raise HTTPException(400, "target 必须是字符串字段的对象")
        key = data.get("id")
        if action != "create" and (type(key) not in (str, int) or not key):
            raise HTTPException(400, "需要批注编号")
        if action == "create" and key is not None:
            raise HTTPException(400, "创建时不能指定批注编号")
        try:
            from .history import invoke as record
            return record(registry, pid, source, action, key, target, data)
        except StoreError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError as exc:
            raise HTTPException(404, exc.args[0]) from None
        except OSError:
            raise HTTPException(409, "无法读取或保存批注") from None


def create_document_note(registry, pid, payload):
    """新旧入口共用字段白名单。网页不能伪造作者或 Agent 回复。"""
    registry.doc(pid, str(payload.get("doc") or "main"))
    fields = ("doc", "para_id", "lang", "category", "quote", "text", "zh_sha", "en_sha",
              "client_request_id", "tags", "para_ids", "kind", "meta")
    note, created = registry.store(pid).create_idempotent(**{k: payload[k] for k in fields if k in payload})
    return {**note, "deduplicated": not created}


def document_action(registry, pid, action, key, target, data):
    if action == "create":
        return create_document_note(registry, pid, {**data, "doc": target.get("doc", data.get("doc", "main"))})
    if not str(key).isdecimal() or len(str(key)) > 18:
        raise ValueError("无效的正文批注编号")
    store = registry.store(pid)
    aid = int(key)
    if target.get("doc") and store.thread(aid)[0]["doc"] != target["doc"]:
        raise HTTPException(404, "这份文档里没有该批注")
    if action == "edit":
        return store.update(aid, **{k: data[k] for k in ("lang", "category", "quote", "text", "tags") if k in data})
    if action == "followup":
        rid = data.get("client_request_id")
        follow = store.followup(aid, data.get("text"), str(rid) if rid else None)
        return {"followup": follow, "thread": store.thread(aid)}
    return {"thread": store.accept(aid) if action == "close" else store.reopen(aid)}
