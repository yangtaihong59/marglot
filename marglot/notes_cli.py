"""核心命令 note 与 round：网页上对批注与轮次做的操作，在命令行（因而也在 MCP）里同样能做。

  python -m marglot note list     --paper P [--doc main] [--round all|current|latest|N] [--status open] [--para ID]
                                  [--limit N] [--offset M] [--full]
  python -m marglot note show     --paper P --id 3                 # 整个对话串（根批注与追问）
  python -m marglot note add      --paper P --para intro-01 --text "…" [--doc main] [--quote "…"] [--category 措辞] [--by NAME]
  python -m marglot note edit     --paper P --id 3 [--text "…"] [--quote "…"] [--category …] [--lang …] [--tag …]
  python -m marglot note delete   --paper P --id 3
  python -m marglot note accept   --paper P --id 3                 # 接受处理，整串标为 closed
  python -m marglot note followup --paper P --id 3 --text "…"      # “再改”：追问，根批注回到 open
  python -m marglot round list    --paper P [--full]
  python -m marglot round submit  --paper P [--note "…"]           # 与网页“提交”相同：记快照、结束当前轮

输出一律是 JSON。写回处理状态与回复用 ``reply`` 命令。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter

from . import rounds as roundsmod
from . import store as storemod
from .output import add_page_args, compact, continuation, emit, next_step, page, paper_instructions, read_step
from .store import CATEGORIES, LANGS, STATUSES, TAGS


def _paper(p: argparse.ArgumentParser, add_common) -> argparse.ArgumentParser:
    add_common(p)
    p.add_argument("--paper", required=True, help="论文（编号、目录名或路径）")
    return p


def _note_id(p: argparse.ArgumentParser) -> None:
    p.add_argument("--id", type=int, required=True, help="批注编号")


def add_note(sub, add_common) -> None:
    note = sub.add_parser("note", help="查看与编辑批注（列出、查看对话串、新建、修改、删除、接受、追问）",
                          formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    actions = note.add_subparsers(dest="action", required=True)
    p = _paper(actions.add_parser("list", help="默认按轮倒序，筛选只列命中轮，指定具体轮次才列摘要。open_count 按 open 条目计，含追问和待确认项"), add_common)
    p.add_argument("--doc", default=None, help="只列某个文档（默认全部）")
    p.add_argument("--round", default="all", help="轮次：整数、current、latest（最近提交的一轮）、all（默认）")
    p.add_argument("--status", default=None, choices=STATUSES)
    p.add_argument("--para", default=None, help="只列某个段落编号")
    add_page_args(p)
    p.add_argument("--full", action="store_true", help="含完整批注与轮次历史，免输出上限")
    p = _paper(actions.add_parser("show", help="查看一条批注所在的对话串"), add_common)
    _note_id(p)
    p.add_argument("--full", action="store_true", help="整串免输出上限")
    p = _paper(actions.add_parser("add", help="新建批注（可用 --by 署名）"), add_common)
    p.add_argument("--para", required=True, help="段落编号")
    p.add_argument("--text", required=True, help="批注内容")
    p.add_argument("--doc", default="main", help="文档 id（默认 main）")
    p.add_argument("--lang", default=None, choices=LANGS)
    p.add_argument("--category", default=None, choices=CATEGORIES)
    p.add_argument("--quote", default=None, help="引文（选中的文字）")
    p.add_argument("--by", metavar="NAME", help="AI 模型名（最多 40 字；省略时为 user，即人写的批注）")
    p.add_argument("--tag", dest="tags", action="append", choices=TAGS, help="标签（可重复）")
    p.add_argument("--also-para", dest="para_ids", action="append", help="跨段批注的其他段落编号（可重复）")
    p = _paper(actions.add_parser("edit", help="修改本轮未提交的批注"), add_common)
    _note_id(p)
    p.add_argument("--text", default=None)
    p.add_argument("--quote", default=None)
    p.add_argument("--lang", default=None, choices=LANGS)
    p.add_argument("--category", default=None, choices=CATEGORIES)
    p.add_argument("--tag", dest="tags", action="append", choices=TAGS, help="标签（可重复；给出时整体替换）")
    _note_id(_paper(actions.add_parser("delete", help="删除本轮未提交的批注"), add_common))
    _note_id(_paper(actions.add_parser("accept", help="接受处理：整串批注标为 closed"), add_common))
    p = _paper(actions.add_parser("followup", help="追问（“再改”）：挂在根批注下，根批注回到 open"), add_common)
    _note_id(p)
    p.add_argument("--text", required=True)


def add_round(sub, add_common) -> None:
    rnd = sub.add_parser("round", help="轮次：列出，或提交当前一轮（与网页“提交”相同）")
    actions = rnd.add_subparsers(dest="action", required=True)
    p = _paper(actions.add_parser("list", help="列出轮次、提交时间、批注数与待处理数"), add_common)
    p.add_argument("--round", default="all", help="整数、current、latest 或 all（默认）")
    p.add_argument("--full", action="store_true", help="含备注、快照和同步点等完整轮次信息，免输出上限")
    p = _paper(actions.add_parser("submit", help="提交当前一轮：记 HEAD、同步点与稿件快照，开始新一轮"), add_common)
    p.add_argument("--note", default=None, help="本轮备注")


def _round_filter(store, value: str) -> int | None:
    if value in ("", "all"):
        return None
    if value == "current":
        return store.current_round()["round"]
    if value == "latest":
        latest = store.latest_submitted()
        if latest is None:
            raise ValueError("还没有提交过的轮次")
        return latest
    return int(value)


def _round_index(store, args, *, filters=None, instructions=None) -> int:
    rows = [{k: row[k] for k in ("round", "submitted_at", "count", "open_count")} for row in store.rounds()]
    rows.sort(key=lambda row: row["round"], reverse=True)
    out = {"current": {"round": store.current_round()["round"]}}
    more = []
    if filters is not None:
        out["doc_counts"] = store.doc_counts()
        if any(filters.values()):
            hits = store.list(doc=filters["doc"], status=args.status, para_id=args.para)
            count = Counter(n["round"] for n in hits)
            opened = Counter(n["round"] for n in hits if n["status"] == "open")
            rows = [dict(r, count=count[r["round"]], open_count=opened[r["round"]])
                    for r in rows if r["round"] in count]
        if args.limit is not None or args.offset:
            out.update(matched=len(rows), offset=args.offset)
            rows = page(rows, args)
            more = continuation(args, "note", rows, out["matched"], **filters)
    group = "note" if filters is not None else "round"
    if rows:
        target = next((r for r in rows if r["submitted_at"]), rows[0])
        step = read_step(args, group, "list", round=str(target["round"]), **(filters or {}))
    else:
        step = next_step(group, action="help", topic="list")
    out.update(instructions or {})
    out["nextSteps"] = [step, *more]
    text = compact(out)[:-1] + ',"rounds":[\n' + ",\n".join(map(compact, rows)) + "\n]}\n"
    return emit(text, hint="用 --round latest、current 或 N 只看一轮。")


def _summary(note: dict) -> dict:
    fields = ("id", "doc", "round", "para_id", "parent_id", "author", "status")
    text = note["text"]
    return {**{k: note[k] for k in fields}, "awaiting_human": note.get("awaiting_human", False),
            "text": text[:60] + ("…" if len(text) > 60 else "")}


def run_note(cfg, paper, args) -> int:
    store = storemod.open_store(paper, args.state_dir)
    if args.action == "list":
        number = _round_filter(store, args.round)
        doc = paper.doc(args.doc).id if args.doc else None
        filters = dict(doc=doc, status=args.status, para=args.para)
        if not args.full and number is None:
            return _round_index(store, args, filters=filters, instructions=paper_instructions(cfg, paper, args))
        notes = store.list(round=number, status=args.status, para_id=args.para, doc=doc)
        items = page(notes, args)
        current = store.current_round()
        if args.full:
            out = {"annotations": items, "current": current, "rounds": store.rounds(), "doc_counts": store.doc_counts()}
            text = json.dumps(out, ensure_ascii=False, indent=2)
        else:
            out = {"current": {"round": current["round"]}, "doc_counts": store.doc_counts(),
                   "matched": len(notes), "offset": args.offset, "annotations": [_summary(n) for n in items]}
            step = (read_step(args, "note", "show", id=items[0]["id"]) if items
                    else read_step(args, "note", "list", **filters))
            out["nextSteps"] = [step, *continuation(args, "note", items, len(notes), round=str(number), **filters)]
            text = compact(out)
        return emit(text + "\n", full=args.full, hint="用 --round/--status/--doc/--para 筛选或用 --limit/--offset 分页。")
    elif args.action == "show":
        out = {"thread": store.thread(args.id)}
        return emit(json.dumps(out, ensure_ascii=False, indent=2) + "\n", full=args.full, hint="已选单串。")
    elif args.action == "add":
        fields = {"doc": paper.doc(args.doc).id, "para_id": args.para, "text": args.text}
        for key in ("lang", "category", "quote", "tags", "para_ids"):
            if getattr(args, key) is not None:
                fields[key] = getattr(args, key)
        if args.by is not None:
            fields["author"] = args.by
        note, created = store.create_idempotent(**fields)
        out = {**note, "deduplicated": not created}
    elif args.action == "edit":
        out = store.update(args.id, **{k: getattr(args, k) for k in ("text", "quote", "lang", "category", "tags")
                                       if getattr(args, k) is not None})
    elif args.action == "delete":
        store.delete(args.id)
        out = {"deleted": args.id}
    elif args.action == "accept":
        out = {"thread": store.accept(args.id)}
    else:  # followup
        out = {"followup": store.followup(args.id, args.text), "thread": store.thread(args.id)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def run_round(cfg, paper, args, host) -> int:
    store = storemod.open_store(paper, args.state_dir)
    if args.action == "list":
        number = _round_filter(store, args.round)
        if number is None and not args.full:
            return _round_index(store, args)
        rows = [r for r in store.rounds() if number is None or r["round"] == number]
        out = {"rounds": rows, "current": store.current_round()}
        if not args.full:
            out["nextSteps"] = [read_step(args, "note", "list", round=str(number)) if rows
                                else read_step(args, "round", "list")]
        return emit(json.dumps(out, ensure_ascii=False, indent=2) + "\n", full=args.full,
                    hint="用 --round N 只看一轮。")
    else:
        out = roundsmod.submit(cfg, paper, store, host, args.note, paper.state_dir(args.state_dir))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0
