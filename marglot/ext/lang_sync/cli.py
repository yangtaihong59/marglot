"""marglot sync status|tasks|align|check|mark：网页能做的，命令行都能做。"""

from __future__ import annotations

import getpass
import os

from ... import output
from ...plugins import McpAction

MCP = True
BRIEF = {"status": "逐段 N 语状态与计数", "tasks": "自某标签起各语言待跟进的段", "align": "记为已对齐",
         "check": "结构、数字、引用、术语检查", "mark": "全部 synced 且零告警时打标签"}
ACTIONS = {
    "status": McpAction("多语同步 status(paper)", "doc 指定文档，lang 只看该语言待处理的段。用 check 看告警。", {}),
    "tasks": McpAction("tasks(since)", "to 只列目标语言。", {"since": "lang-sync/1"}),
    "align": McpAction("align*(id…|all)", "only+note 只更新单语；prefer 以某语言为准，只改状态；by 署名。",
                       {"ids": ["intro-01"], "by": "M"}),
    "check": McpAction("check()"),
    "mark": McpAction("mark*()"),
}


def add_parser(sub, add_common):
    p = sub.add_parser("sync", help="多语言逐段同步：状态、待办、对齐、检查、标记")
    actions = p.add_subparsers(dest="action", required=True)
    for name in ACTIONS:
        cmd = actions.add_parser(name, help=BRIEF[name])
        add_common(cmd)
        cmd.add_argument("--paper", required=True)
        cmd.add_argument("--doc", help="文档编号（默认正文）")
        if name == "status":
            cmd.add_argument("--lang", help="只看该语言有待处理的段")
        if name == "tasks":
            cmd.add_argument("--since", required=True, help="Git 标签或提交")
            cmd.add_argument("--to", help="只列该目标语言")
        if name == "align":
            cmd.add_argument("ids", nargs="*", help="段落编号")
            cmd.add_argument("--all", dest="all", action="store_true", help="对齐所有各语言都有的段")
            cmd.add_argument("--only", help="只有该语言改了、意思没变：只更新它的指纹（须带 --note）")
            cmd.add_argument("--note", default="", help="备注（--only 必填）")
            cmd.add_argument("--prefer", help="分歧段以该语言为准：只改状态，不改文字（需恰好一个段落编号）")
            cmd.add_argument("--by", help="对齐人（默认按调用方署名）")
        if name == "mark":
            cmd.add_argument("--pdf", action="append", metavar="LANG=PATH", help="记录该语言 PDF 页数，可重复")


def caller(args) -> str:
    if getattr(args, "by", None):
        return args.by
    if os.environ.get("MARGLOT_CALLER") == "mcp":
        return "MCP"
    try:
        return getpass.getuser() + "（命令行）"
    except Exception:
        return "命令行"


def run(service, cfg, paper, args):
    doc = paper.doc(args.doc)
    action = args.action
    code = 0
    if action == "align":
        who = caller(args)
        if args.prefer:
            if len(args.ids) != 1 or args.all or args.only:
                raise ValueError("--prefer 需要恰好一个段落编号，且不能与 --all、--only 同用")
            result = service.prefer(doc, args.ids[0], args.prefer, who=who)
        else:
            if not args.ids and not args.all:
                raise ValueError("请给出段落编号，或用 --all")
            if args.ids and args.all:
                raise ValueError("段落编号与 --all 不能同用")
            result = service.align(doc, args.ids or None, only=args.only, note=args.note, who=who)
    else:
        extra = []
        if action == "status" and args.lang:
            extra = ["--lang", args.lang]
        if action == "tasks":
            extra = ["--since", args.since] + (["--to", args.to] if args.to else [])
        if action == "mark":
            extra = [x for pdf in (args.pdf or []) for x in ("--pdf", pdf)]
        code, result = service.call(doc, action, extra)
    step = output.read_step(args, "sync", "check" if action == "align" else "status", doc=doc.id)
    if isinstance(result, dict) and action not in ("status",):
        result = {**result, "nextSteps": [step]}
    return output.emit(output.compact(result) + "\n", code=code, hint="用 --lang 缩小范围。")
