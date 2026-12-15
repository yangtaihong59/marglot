# SPDX-License-Identifier: MPL-2.0

"""简报命令行与 MCP 入口：brief list / get / set / update / delete / add-image / inbox / link / import-board。

用法：
  python -m marglot brief list         [--session S] [--state waiting|running|blocked|paused|done] [--json]
  python -m marglot brief get          <id>
  python -m marglot brief set          <id> --file x.json|- --session S [--if-version N]
  python -m marglot brief update       <id> --file x.json|- --session S --if-version N
  python -m marglot brief delete       <id> --session S --if-version N
  python -m marglot brief add-image    <png> [--json]
  python -m marglot brief inbox        --session S [--json]
  python -m marglot brief link         --paper P [--doc D] [--para X | --note N | --round R] [--label TEXT] [--json]
  python -m marglot brief link         --brief B [--para X] [--label TEXT] [--json]
  python -m marglot brief import-board <看板目录> [--dry-run] [--json]

回复简报批注沿用现有命令（对象为 --paper _briefs）：
  python -m marglot note show --paper _briefs --id <批注编号>
  python -m marglot reply     --paper _briefs --id <批注编号> --status replied --reply "…" [--by NAME]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import briefs as briefsmod
from . import store as storemod
from .briefs import BRIEF_STATES, BRIEFS_PAPER_ID, STATE_LABELS, BriefError, BriefsStore
from .briefs_md import format_marglot_link, parse_markdown_rows
from .document import build_doc
from .output import compact, emit, next_step, read_step


def add_brief(sub, add_common) -> None:
    brief = sub.add_parser("brief", help="读写全局简报与查看本会话批注收件箱",
                           formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    actions = brief.add_subparsers(dest="action", required=True)

    p = actions.add_parser("list", help="列出简报索引（按状态分组排序，含未处理批注数）")
    add_common(p)
    p.add_argument("--session", default=None, help="只列指定会话的简报")
    p.add_argument("--state", default=None, choices=BRIEF_STATES, help="只列指定状态的简报")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")

    p = actions.add_parser("get", help="读取单条简报全文与当前版本号")
    add_common(p)
    p.add_argument("id", help="简报编号")

    p = actions.add_parser("set", help="新建或整条替换简报（新建不带 --if-version，改已有必带）")
    add_common(p)
    p.add_argument("id", help="简报编号")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", default=None, help="简报 JSON 文件路径，或 - 从标准输入读")
    src.add_argument("--data", default=None, help="直接传简报 JSON 字符串（MCP 调用便利参数）")
    p.add_argument("--session", required=True, help="写入会话名（修改已有简报时须与原 session 一致）")
    p.add_argument("--if-version", type=int, default=None, help="期望的当前版本号（新建不传，覆盖必传）")

    p = actions.add_parser("update", help="增量更新简报字段（null 删除字段，未给 updated 自动填当前时间）")
    add_common(p)
    p.add_argument("id", help="简报编号")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", default=None, help="增量 JSON 文件路径，或 - 从标准输入读")
    src.add_argument("--data", default=None, help="直接传增量 JSON 字符串")
    p.add_argument("--session", required=True, help="写入会话名（须与简报 session 一致）")
    p.add_argument("--if-version", type=int, required=True, help="期望的当前版本号（必填）")

    p = actions.add_parser("delete", help="删除本会话名下的简报")
    add_common(p)
    p.add_argument("id", help="简报编号")
    p.add_argument("--session", required=True, help="会话名（须与简报 session 一致）")
    p.add_argument("--if-version", type=int, required=True, help="期望的当前版本号（必填）")

    p = actions.add_parser("add-image", help="复制图片到简报库 assets 并打印 detail 引用写法")
    add_common(p)
    p.add_argument("path", type=Path, help="本地图片路径（png/jpg/jpeg/webp/gif）")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")

    p = actions.add_parser("inbox", help="列出本会话名下简报上待 AI 处理的批注与追问索引")
    add_common(p)
    p.add_argument("--session", required=True, help="会话名")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")

    p = actions.add_parser("link", help="生成简报站内 Markdown 链接（论文/段落/批注/轮次/简报）")
    add_common(p)
    src_t = p.add_mutually_exclusive_group()
    src_t.add_argument("--paper", default=None, help="论文编号、目录名或路径")
    src_t.add_argument("--brief", default=None, help="另一条简报编号")
    p.add_argument("--doc", default="main", help="文档 id（默认 main，仅用于论文/段落链接）")
    target = p.add_mutually_exclusive_group()
    target.add_argument("--para", default=None, help="段落编号（论文或简报块编号）")
    target.add_argument("--note", type=int, default=None, help="批注编号")
    target.add_argument("--round", type=int, default=None, help="批注轮次号")
    p.add_argument("--label", default=None, help="自定义 Markdown 链接显示文字")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")

    p = actions.add_parser("import-board", help="只读导入旧看板目录（tasks/*.json 与 assets/）到简报库")
    add_common(p)
    p.add_argument("board_dir", type=Path, help="旧看板目录路径（只读，绝不写入）")
    p.add_argument("--dry-run", action="store_true", help="仅预览将执行的导入/更新/跳过，不写入简报库")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")


def _load_json_input(file_arg: str | None, data_arg: str | None) -> dict:
    if data_arg is not None:
        raw = data_arg
    elif file_arg == "-":
        raw = sys.stdin.read()
    else:
        path = Path(file_arg)
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise BriefError(f"无法读取文件 {file_arg}：{exc}") from None
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise BriefError(f"JSON 无法解析：{exc}") from None
    if not isinstance(parsed, dict):
        raise BriefError("简报内容必须是 JSON 对象")
    return parsed


def _summary_item(brief: dict, counts: dict) -> dict:
    c = counts.get(brief["id"], {})
    out = {k: brief[k] for k in ("id", "session", "area", "title", "state", "summary", "next", "eta",
                                 "updated", "order", "version") if k in brief}
    out["open_notes"] = c.get("open", 0)
    out["replied_notes"] = c.get("replied", 0)
    return out


def _want_json(flag: bool) -> bool:
    return bool(flag) or os.environ.get("MARGLOT_CALLER") == "mcp"


def _run_link(cfg, store: BriefsStore, root: Path, args) -> int:
    if bool(args.paper) == bool(args.brief):
        raise BriefError("请指定 --paper 或 --brief（二选一）")
    if args.brief:
        if args.note is not None or args.round is not None:
            raise BriefError("--brief 不能与 --note 或 --round 同时使用")
        brief = store.get(args.brief)
        matched_para = None
        if args.para:
            paras = {r["id"] for r in parse_markdown_rows(brief.get("detail") or "") if r.get("id")}
            wanted = args.para[2:] if args.para.startswith("p-") and args.para not in paras else args.para
            if wanted not in paras:
                raise BriefError(f"简报 {brief['id']} 中没有段落 {args.para}", 404)
            matched_para = wanted
        url = format_marglot_link(brief=brief["id"], para=matched_para)
        title = brief.get("title") or brief["id"]
        label = args.label or (f"{title} · {matched_para}" if matched_para else title)
        kind = "brief"
    else:
        paper = briefsmod.briefs_paper(cfg) if args.paper == BRIEFS_PAPER_ID else cfg.paper(args.paper)
        if args.note is not None:
            if args.note <= 0:
                raise BriefError("--note 必须是正整数")
            note_store = briefsmod.open_briefs_store(root) if paper.id == BRIEFS_PAPER_ID else storemod.open_store(paper, args.state_dir)
            note = note_store.get(args.note)
            nid = note.get("parent_id") or note["id"]
            url = format_marglot_link(paper=paper.id, note=nid)
            label = args.label or f"批注 #{nid}"
            kind = "note"
        elif args.round is not None:
            if paper.id == BRIEFS_PAPER_ID:
                raise BriefError("简报不支持按轮次生成链接")
            if args.round <= 0:
                raise BriefError("--round 必须是正整数")
            note_store = storemod.open_store(paper, args.state_dir)
            if args.round not in {r["round"] for r in note_store.rounds()}:
                raise BriefError(f"论文 {paper.id} 中没有第 {args.round} 轮批注", 404)
            url = format_marglot_link(paper=paper.id, round_num=args.round)
            label = args.label or f"第 {args.round} 轮批注"
            kind = "round"
        else:
            if paper.id == BRIEFS_PAPER_ID:
                raise BriefError("简报链接请使用 --brief <id>")
            did = paper.doc(args.doc).id
            matched_para = None
            if args.para:
                _, built = build_doc(cfg, paper, args.state_dir, doc=did)
                paras = {pid_val for r in built.doc["rows"] if not r.get("deleted")
                         for pid_val in (r.get("id"), r.get("key")) if pid_val}
                wanted = args.para[2:] if args.para.startswith("p-") and args.para not in paras else args.para
                if wanted not in paras:
                    raise BriefError(f"{paper.id}/{did} 中没有段落 {args.para}", 404)
                matched_para = wanted
            url = format_marglot_link(paper=paper.id, doc=did, para=matched_para)
            default_label = (f"{did}#{matched_para}" if did != "main" else matched_para) if matched_para else (
                f"{paper.id}/{did}" if did != "main" else paper.id)
            label = args.label or default_label
            kind = "paper"

    safe_label = label.replace("[", "\\[").replace("]", "\\]")
    markdown = f"[{safe_label}]({url})"
    if _want_json(args.json):
        print(json.dumps({"kind": kind, "url": url, "label": label, "markdown": markdown}, ensure_ascii=False, indent=2))
    else:
        print(markdown)
    return 0


def _run_import_board(store: BriefsStore, args) -> int:
    result = store.import_board(args.board_dir, dry_run=args.dry_run)
    if _want_json(args.json):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    prefix = "[dry-run] " if args.dry_run else ""
    c = result["counts"]
    print(f"{prefix}旧看板导入（{result['board']}）："
          f"新建 {c['create']}，更新 {c['update']}，未变化 {c['unchanged']}，冲突跳过 {c['skip']}，错误 {c['error']}")
    if result["assets_copied"]:
        verb = "将复制" if args.dry_run else "已复制"
        print(f"{prefix}{verb}图片 {len(result['assets_copied'])} 张：{', '.join(result['assets_copied'])}")
    labels = {"create": "新建", "update": "更新", "unchanged": "未变化", "skip": "跳过", "error": "错误"}
    for it in result["items"]:
        tag = labels.get(it["action"], it["action"])
        extra = f"  ({it['reason']})" if it.get("reason") else ""
        ver = f" v{it['version']}" if it.get("version") else ""
        print(f"  [{tag}] {it['id']}{ver}  <- {it['file']}{extra}")
        for w in it.get("warnings") or ():
            print(f"    警告：{w}")
    return 0


def run_brief(cfg, args) -> int:
    root = briefsmod.briefs_dir(cfg)
    store = BriefsStore(root)

    if args.action == "link":
        return _run_link(cfg, store, root, args)
    if args.action == "import-board":
        return _run_import_board(store, args)

    if args.action == "list":
        items = store.list(session=args.session, state=args.state)
        note_store = briefsmod.open_briefs_store(root)
        counts = briefsmod.brief_note_counts(note_store)
        summaries = [_summary_item(b, counts) for b in items]
        if _want_json(args.json):
            out: dict = {"count": len(summaries), "briefs": summaries}
            if summaries:
                out["nextSteps"] = [read_step(args, "brief", "get", id=summaries[0]["id"])]
            return emit(compact(out) + "\n", hint="可用 --session 或 --state 缩小列表。")
        if not summaries:
            print("（没有简报）")
            return 0
        for b in summaries:
            state = STATE_LABELS.get(b["state"], b["state"])
            title = b.get("title") or b["id"]
            notes = f"  待处理 {b['open_notes']}" if b["open_notes"] else ""
            print(f"{b['id']}\t[{state}]\t{b['session']}\tv{b['version']}\t{title}{notes}")
        return 0

    if args.action == "get":
        brief = store.get(args.id)
        note_store = briefsmod.open_briefs_store(root)
        counts = briefsmod.brief_note_counts(note_store).get(brief["id"], {})
        out = {**brief, "open_notes": counts.get("open", 0), "replied_notes": counts.get("replied", 0)}
        return emit(json.dumps(out, ensure_ascii=False, indent=2) + "\n", hint="已选单条简报。")

    if args.action == "set":
        payload = _load_json_input(args.file, args.data)
        record = store.set(args.id, payload, session=args.session, if_version=args.if_version)
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0

    if args.action == "update":
        patch = _load_json_input(args.file, args.data)
        record = store.update(args.id, patch, session=args.session, if_version=args.if_version)
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0

    if args.action == "delete":
        result = store.delete(args.id, session=args.session, if_version=args.if_version)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.action == "add-image":
        info = store.add_image(args.path)
        if _want_json(args.json):
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(info["markdown"])
        return 0

    # inbox
    note_store = briefsmod.open_briefs_store(root)
    result = briefsmod.inbox_for_session(store, note_store, args.session)
    if _want_json(args.json):
        steps = []
        if result["briefs"]:
            first_id = result["briefs"][0]["notes"][0]["id"]
            steps.append(next_step("note", action="show", paper=BRIEFS_PAPER_ID, id=first_id))
            steps.append(next_step("note", action="reply", paper=BRIEFS_PAPER_ID, id=first_id,
                                   status="replied", reply="已处理"))
        out = {**result, "paper": BRIEFS_PAPER_ID, "nextSteps": steps}
        return emit(compact(out) + "\n", hint="用 note show --paper _briefs --id N 读取完整批注串。")

    if not result["briefs"]:
        print(f"会话 {result['session']} 暂无待处理批注。")
        return 0
    print(f"会话 {result['session']} 待处理批注共 {result['total']} 条（{len(result['briefs'])} 份简报）：")
    for entry in result["briefs"]:
        print(f"  {entry['id']} · {entry['title']}（{entry['count']} 条）")
        for n in entry["notes"]:
            kind = "追问" if n["kind"] == "followup" else "批注"
            print(f"    #{n['id']} [{kind}] {n['para_id']}  {n['preview']}")
    first_id = result["briefs"][0]["notes"][0]["id"]
    print(f"查看全文：python -m marglot note show --paper {BRIEFS_PAPER_ID} --id {first_id}")
    print(f"回复批注：python -m marglot reply --paper {BRIEFS_PAPER_ID} --id {first_id} --status replied --reply \"…\"")
    return 0
