"""原件阅读旁注。投影来自当前启用的可选钩子，用户与 Agent 的增量独立存放。"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from uuid import uuid4

from ...store import StoreError
from .abstract import EXTRACT_VERSION, agent_summary, extract

KINDS = ("note", "evidence", "translate", "judge", "explain")
VERDICTS = ("direct", "partial", "contradiction", "background", "pending")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def text(data: dict, key: str, required=False) -> str:
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > 16000 or (required and not value.strip()):
        raise ValueError(f"{key} 需为有效文字，最多 16000 字")
    return value.strip()


def rectangles(data: dict, pages: list) -> list[dict]:
    rects = data.get("rects", [])
    if not isinstance(rects, list) or len(rects) > 500:
        raise ValueError("标记行数异常")
    clean = []
    for rect in rects:
        if not isinstance(rect, dict):
            raise ValueError("标记格式无效")
        page = rect.get("page", data.get("page"))
        if type(page) is not int or not 1 <= page <= (len(pages) or 100000):
            raise ValueError("标记页码不在原件中")
        values = [rect.get(k) for k in "xywh"]
        if any(type(v) not in (float, int) or not 0 <= v <= 1 or not math.isfinite(v) for v in values):
            raise ValueError("标记需要归一化坐标")
        x, y, w, h = values
        if not w or not h or x + w > 1.00001 or y + h > 1.00001:
            raise ValueError("标记超出页面")
        clean.append(dict(page=page, x=x, y=y, w=w, h=h))
    return clean


def projection(providers, paper, bib: str, warnings=None) -> dict:
    """按插件隔离。提供者异常、身份冲突或结构不合法均整体跳过该提供者。"""
    groups = {}
    for owner, provider in providers:
        groups.setdefault(owner, []).append((owner, provider))
    items = {}
    for owner, group in groups.items():
        try:
            items.update(_collect(group, paper, bib))
        except Exception:  # 可选扩展失败时不透出内部路径或中断其他来源
            if warnings is not None:
                warnings.append(f"来源 {owner} 暂不可用或摘录编号冲突，已跳过该来源。")
    return items


def _collect(providers, paper, bib):
    items = {}
    for owner, provider in providers:
        for row in provider(paper, bib):
            if not isinstance(row, dict):
                raise ValueError(f"{owner} 提供的摘录格式错误")
            source = row.get("source", {})
            if not isinstance(source, dict) or source.get("bib", bib) != bib:
                raise ValueError(f"{owner} 提供的文献键不一致")
            uid = text(row, "id", True)
            key = owner + ":" + hashlib.sha256(uid.encode()).hexdigest()
            if key in items:
                raise ValueError(f"{owner} 提供了重名摘录")
            items[key] = dict(id=key, provider=owner, source_id=uid, kind="evidence",
                              source={**source, "bib": bib}, doc=row.get("doc") or "main",
                              para=row.get("para") or "", claim=row.get("claim") or "",
                              statement=row.get("statement") or "", overall=row.get("overall") or {},
                              anchor=row.get("anchor") or {}, original=text(row, "original", True),
                              translation=row.get("translation") or "", notes=row.get("notes") or "",
                              page=row.get("page") or source.get("page"),
                              prefix=row.get("prefix") or "", suffix=row.get("suffix") or "")
    return items


def queue(record: dict, item: str, kind: str, prompt: str) -> None:
    record["tasks"].append(dict(id=uuid4().hex, item=item, kind=kind, text=prompt, status="pending", created=now()))


def initialize(record: dict, pages: list, *, reference=True):
    if not record:
        record.update(schema="marglot.pdf-view.review.v1", tasks=[], added={}, edits={})
    if not reference:
        return
    if "summary" in record:
        if record["summary"]["kind"] == "extract" and record.get("extract_version", 1) < EXTRACT_VERSION:
            record.update(summary=extract(pages), extract_version=EXTRACT_VERSION)
        return
    record.update(summary=extract(pages), extract_version=EXTRACT_VERSION)
    queue(record, "", "summary", "核对原文并补全研究问题、方法、结论、局限性与本文关系。")


def revision(record, key):
    """版本涵盖原文、用户操作和回复，恢复后旧窗口仍须重新读取。"""
    item = record["added"].get(key)
    patch = record["edits"].get(key, {})
    first = next(iter(patch.get("history", [])), {})
    if not item or first.get("action") != "create" or first.get("author") != "user":
        return None
    raw = json.dumps([item, patch], sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def change_personal(record, data):
    key = text(data, "id", True)
    stamp = revision(record, key)
    if not stamp:
        raise StoreError("只能修改本人创建的 PDF 批注", 403)
    patch = record["edits"][key]
    from ...activity import guard
    guard(patch.get("history", []))
    restore = data["action"] == "restore"
    if stamp != data.get("revision") or restore != bool(patch.get("deleted")):
        raise StoreError("批注已变化，请重新打开后操作", 409)
    if data["action"] == "edit":
        if record["added"][key]["kind"] != "note" or patch.get("closed"):
            raise StoreError("仅可编辑未完结的个人批注", 403)
        # 仅覆盖本人原始留言，追问、回复和证据来源保持原样。
        first = patch["history"][0]
        value = text(data, "text")
        if first["text"] == value:
            return stamp
        first["text"] = value
    else:
        patch["deleted"] = not restore
    patch["generation"] = uuid4().hex
    return revision(record, key)


def active_task(record, task):
    """完结只暂停派发，不改已有任务状态和完成时间。"""
    patch = record["edits"].get(task["item"], {})
    return task["status"] == "pending" and not patch.get("closed") and not patch.get("deleted")


def finish(record: dict, item: str, data: dict, kinds: set) -> None:
    wanted = data.get("task")
    # 同一条意见上的两次追问不能由一次无指向回复静默全部关闭。
    eligible = [task for task in record["tasks"] if task["item"] == item and task["status"] == "pending"
                and task["kind"] in kinds]
    if not wanted and len(eligible) > 1:
        raise ValueError("有多条匹配的待办，请用 task 指定本次回复的任务 ID")
    done = False
    for task in eligible:
        if not wanted or wanted == task["id"]:
            task.update(status="done", completed=now())
            done = True
    if wanted and not done:
        raise ValueError("没有匹配的待处理任务，或本次回填缺少相应内容")


def evaluate(data: dict, patch: dict):
    if "translation" in data:
        patch["translation"] = text(data, "translation", True)
    if "verdict" in data:
        if data["verdict"] not in VERDICTS:
            raise ValueError("单条评价类型无效")
        patch.update(verdict=data["verdict"], reason=text(data, "reason", True),
                     suggestion=text(data, "suggestion"))


def create(data, bib, doc, para, claim, pages, agent, lang):
    kind = data.get("kind", "evidence" if agent and bib else "note")
    if kind not in KINDS or (lang and kind == "evidence"):
        raise ValueError("请求类型无效")
    page = data.get("page")
    if page is not None and (type(page) is not int or not 1 <= page <= (len(pages) or 100000)):
        raise ValueError("页码超出范围")
    rects = rectangles(data, pages)
    if rects and page and rects[0]["page"] != page:
        raise ValueError("引文页码和首行标记页不一致")
    item = dict(id=uuid4().hex, kind=kind, claim=text(data, "claim") if "claim" in data else claim,
                doc=doc, para=para, statement=text(data, "statement"), overall={}, source={"bib": bib, "page": page},
                original=text(data, "original", True), page=page, prefix=text(data, "prefix"),
                suffix=text(data, "suffix"), notes=text(data, "notes"), translation="", rects=rects)
    if lang:
        item.update(source=dict(doc=doc, lang=lang, page=page), anchor_fingerprint=data["fingerprint"],
                    claim="", statement="", para="")
    if agent:
        evaluate(data, item)
    return item


def apply(record, projected, data, *, bib, doc, para, claim, pages, locate, agent=False, lang=None):
    action = data.get("action")
    if lang and action == "summary":
        raise ValueError("论文批注不支持文献摘要")
    if agent and action == "summary":
        record["summary"] = agent_summary(data, pages, locate)
        finish(record, "", data, {"summary"})
        return
    item_id = text(data, "id")
    if action == "create":
        item = create(data, bib, doc, para, claim, pages, agent, lang)
        linked = [r for r in projected.values() if item["claim"] and r["claim"] == item["claim"]]
        anchors = {(r["doc"], r["para"], r["statement"]) for r in linked}
        if len(anchors) == 1:
            item["doc"], item["para"], item["statement"] = anchors.pop()
        elif len(anchors) > 1:
            raise ValueError("这条主张有多个不同的本文位置，请先核对来源")
        item_id = item["id"]
        record["added"][item_id] = item
    else:
        item = projected.get(item_id) or record["added"].get(item_id)
        if not item:
            raise ValueError("当前 PDF 没有这条标注")
    patch = record["edits"].setdefault(item_id, {})
    if patch.get("deleted"):
        raise StoreError("批注已删除", 409)
    from ...activity import guard
    guard(patch.get("history", []))
    prompt = text(data, "text")
    if action in ("close", "reopen"):
        closed = action == "close"
        if bool(patch.get("closed")) == closed:
            return
        patch["closed"] = closed
    elif patch.get("closed") and action != "locate":
        raise ValueError("这条批注已完结，请先撤回完结")
    elif action in ("request", "question", "create"):
        kind = item["kind"] if action == "create" else data.get("kind", "explain")
        if kind not in KINDS or (lang and kind == "evidence"):
            raise ValueError("请求类型无效")
        if action == "question" and not prompt:
            raise ValueError("请填写要追问的问题")
        if not agent and (action != "create" or kind != "note"):
            queue(record, item_id, kind, prompt)
    elif action == "locate":
        rects = rectangles(data, pages)
        if not rects:
            raise ValueError("请提供定位坐标")
        patch.update(rects=rects, page=rects[0]["page"])
        if lang:
            patch["anchor_fingerprint"] = data["fingerprint"]
    elif agent and action == "reply":
        evaluate(data, patch)
        kinds = {"explain", "evidence", "note"} if prompt else set()
        if "verdict" in data:
            kinds.update(("judge", "evidence"))
        if "translation" in data:
            kinds.add("translate")
        if not kinds:
            raise ValueError("请填写回复、翻译或评价")
        finish(record, item_id, data, kinds)
    elif action != "agree":
        raise ValueError("不支持的批注操作")
    entry = dict(author="agent" if agent else "user", action=action, text=prompt, created=now())
    if agent:
        entry.update({k: data[k] for k in ("translation", "verdict", "reason", "suggestion", "task") if k in data})
    patch.setdefault("history", []).append(entry)


def relocate(item, pages, locate):
    """跨版本不能依赖旧页码和坐标。先看全篇原句，再用上下文确认短句和重复句。"""
    quote = item["original"]
    size = len("".join(quote.split()))
    prefix, suffix = item["prefix"], item["suffix"]
    if size >= 12:
        match = locate(pages, quote)
        if match["location"] != "ambiguous" or not (prefix or suffix):
            return match
    if size < 4 and not (prefix or suffix):
        return dict(location="missing", page=None, rects=[])
    return locate(pages, quote, None, prefix, suffix)


def present(record, projected, pages, locate, doc, para, claim, fingerprint=None):
    rows = []
    visible = {k: v for k, v in (projected | record["added"]).items()
               if not record["edits"].get(k, {}).get("deleted")}
    tasks = [task for task in record["tasks"] if not task["item"] or task["item"] in visible]
    pending = {task["item"] for task in tasks if active_task(record, task)}
    for key, row in visible.items():
        item = dict(history=[], verdict="pending", reason="", suggestion="") | row | record["edits"].get(key, {})
        if item.get("anchor_fingerprint", fingerprint) != fingerprint:
            # 新版不可用旧页码来消歧。保留原文及对话，跨全篇仅接受唯一定位。
            item.update(relocate(item, pages, locate))
            item["from_previous_build"] = True
        elif item.get("rects"):
            item.update(location="manual", page=item["rects"][0]["page"])
        else:
            page = item["page"]
            page = int(page) if isinstance(page, (int, str)) and str(page).isdigit() else None
            item.update(locate(pages, item["original"], page, item["prefix"], item["suffix"]))
        item["current"] = (item["claim"] == claim if claim else
                           (item["doc"] == doc and item["para"] == para if para else True))
        item["closed"] = bool(item.get("closed"))
        item["actions"] = ["locate", "reopen"] if item["closed"] else ["locate", "agree", "request", "question", "close"]
        if stamp := revision(record, key):
            item["revision"] = stamp
            item["actions"].append("delete")
            if item["kind"] == "note" and not item["closed"]:
                item["actions"].append("edit")
        item.pop("generation", None)
        item.pop("deleted", None)
        item["pending"] = key in pending
        rows.append(item)
    result = dict(items=rows, tasks=tasks)
    if "summary" in record:
        result["summary"] = record["summary"]
    return result
