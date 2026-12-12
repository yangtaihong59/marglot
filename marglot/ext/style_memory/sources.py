# SPDX-License-Identifier: MPL-2.0

"""先跨轮判断对话关系，再筛选作者已有回复的发言。"""

from ...output import page
from ...store import StoreError


def classify(notes, submitted):
    roots = {n["id"]: n for n in notes if not n["parent_id"]}
    last = {}
    for n in notes:
        if n["author"] == "user":
            root = n["parent_id"] or n["id"]
            last[root] = max(last.get(root, 0), n["id"])
    for n in notes:
        if n["round"] not in submitted or n["author"] != "user" or not n["reply"]:
            continue
        root = n["parent_id"] or n["id"]
        yield {"id": n["id"], "root": root, "round": n["round"], "doc": n["doc"], "para_id": n["para_id"],
               "closed": roots[root]["status"] == "closed", "revised": last[root] > n["id"],
               "declined": n["declined"], "text": n["text"], "reply": n["reply"]}


def submitted_rounds(store):
    return {r["round"] for r in store.rounds() if r["submitted_at"]}


def show(store, number):
    try:
        thread = store.thread(number)
    except StoreError as exc:
        if exc.status == 404:
            raise StoreError(f"来源已失效：批注 #{number} 不存在", 404) from exc
        raise
    for item in classify(thread, submitted_rounds(store)):
        if item["id"] == number:
            return item
    raise StoreError(f"来源 #{number} 不是已提交且有回复的作者批注", 404)


def index_rounds(items):
    rounds = {}
    for item in items:
        number = item["round"]
        row = rounds.setdefault(number, dict(round=number, count=0, closed=0, revised=0, declined=0))
        row["count"] += 1
        for flag in ("closed", "revised", "declined"):
            row[flag] += item[flag]
    return [rounds[k] for k in sorted(rounds, reverse=True)]


def select(store, args, *, include_replies=False):
    if args.id is not None:
        if args.round or args.doc or args.para:
            raise ValueError("--id 不能和 --round、--doc、--para 同用")
        return show(store, args.id)
    submitted = submitted_rounds(store)
    items = [item for item in classify(store.list(), submitted)
             if (not args.doc or item["doc"] == args.doc) and (not args.para or item["para_id"] == args.para)]
    if args.round in (None, "all"):
        rows = index_rounds(items)
        if args.limit is not None or args.offset:
            return {"rounds": page(rows, args), "matched": len(rows), "offset": args.offset}
        return {"rounds": rows}
    if args.round == "latest":
        number = max(submitted, default=None)
    elif args.round == "current":
        number = None
    else:
        number = int(args.round)
    matches = sorted((i for i in items if i["round"] == number), key=lambda i: i["id"])
    # HTTP 可请求整轮原文，命令行和 MCP 按页提供预览。
    rows = matches[args.offset:] if include_replies and args.limit is None and args.offset >= 0 else page(matches, args)
    if not include_replies:
        for row in rows:
            row["preview"] = row.pop("text")[:24]
            del row["reply"]
    return {"matched": len(matches), "offset": args.offset, "items": rows}
