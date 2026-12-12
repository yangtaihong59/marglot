# SPDX-License-Identifier: MPL-2.0

"""写作倾向的动作、帮助与只读导航。"""

from ... import output, store
from ...plugins import McpAction
from . import memory, sources

ACTIONS = {
    "list": McpAction("写作倾向，业务需 paper。list([scope])", "先看两层版本与条数，按层看预览。full 读完整条目。"),
    "show": McpAction("show([scope,id])", "默认论文优先的完整提醒。scope 和 id 一起给出可查单条依据。"),
    "sources": McpAction("批注依据 sources([round/id])", "按轮看统计，再按号核对原文和回复。优先已接受、未再改且已采纳的独立串。"
                         "id 与 round、doc、para 互斥。", {"round": "latest"}),
    "add": McpAction("写需 rev、作者同意，除提升外需 scope。add*确认(text,sources,by)",
                     "新增未锁定条目。先核实来源，全局需明确同意跨稿使用。",
                     {"text": "比较时写明基线和差值。", "sources": [12, 23], "by": "M", "rev": 0}),
    "edit": McpAction("edit*确认(id,by)", "修改文字或整组替换来源。更新前核对原文。全局写入需跨稿授权。",
                      {"text": "比较时先给差值。", "by": "M"}),
    "move": McpAction("move*确认(id,to)", "按层重排，不能跨越锁定项。", {"to": 2}),
    "delete": McpAction("delete*确认(id)", "仅删除指定层的未锁条目，先确认编号与文字。"),
    "lock": McpAction("lock*确认(id)", "锁定后只能由作者在网页解锁。"),
    "promote": McpAction("promote*确认(id) 复制到全局", "rev 取论文层。须确认跨仓库生效且保留原条，勿含专名或私密信息。"),
}


def add_parser(sub, add_common):
    p = sub.add_parser("style", help="查阅和维护论文与全局写作倾向")
    actions = p.add_subparsers(dest="action", required=True)
    for name, meta in ACTIONS.items():
        cmd = actions.add_parser(name, help=meta.help, description=meta.help)
        add_common(cmd)
        cmd.add_argument("--paper", required=True)
        read = name in ("sources", "list", "show")
        if read:
            cmd.add_argument("--full", action="store_true", help="完整读取，不加导航，不限输出字节")
        else:
            cmd.add_argument("--rev", type=int, required=True, help="目标层当前版本，提升用论文版本")
            cmd.add_argument("--over-limit", action="store_true", help=memory.ADVICE + "。仅作者明确坚持时用")
        if name not in ("sources", "promote"):
            cmd.add_argument("--scope", choices=list(memory.LABELS), required=not read)
        if name not in ("list", "add"):
            cmd.add_argument("--id", type=int, required=not read, help="来源批注号" if name == "sources" else "层内条目编号")
        if name in ("sources", "list"):
            output.add_page_args(cmd)
        if name == "sources":
            cmd.add_argument("--round", help="轮次号、latest、current 或 all（目录）")
            cmd.add_argument("--doc", help="文档编号")
            cmd.add_argument("--para", help="段落编号")
        if name in ("add", "edit"):
            cmd.add_argument("--by", required=True, help="署名，1–40 字")
            cmd.add_argument("--text", required=name == "add", help="单行文字，最多 200 字，每层最多 30 条")
            cmd.add_argument("--source", dest="sources", action="append", type=int, required=name == "add",
                             help="当前论文已处理的来源批注号，可重复传入，共 1–3 个")
        if name == "move":
            cmd.add_argument("--to", type=int, required=True, help="目标次序，从 1 开始")


def source_query(paper, args):
    result = sources.select(store.open_store(paper, args.state_dir), args)
    if args.full or args.id is not None:
        return result
    filters = dict(doc=args.doc, para=args.para)
    steps = []
    if "rounds" in result:
        rows = result["rounds"]
        if rows:
            steps.append(output.read_step(args, "style", "sources", round=str(rows[0]["round"]), **filters))
    else:
        rows = result["items"]
        if rows:
            steps.append(output.read_step(args, "style", "sources", id=rows[0]["id"]))
        filters["round"] = args.round
    if "matched" in result and rows and args.offset + len(rows) < result["matched"]:
        steps.append(output.read_step(args, "style", "sources", **filters,
                                      limit=args.limit or output.PAGE_SIZE, offset=args.offset + len(rows)))
    if not steps:
        steps.append(output.next_step("style", action="help", topic="sources"))
    result["nextSteps"] = steps
    return result


def query(paper, args):
    if args.action == "sources":
        return source_query(paper, args)
    full = args.full
    scope = args.scope
    if args.action == "show":
        if bool(scope) != (args.id is not None):
            raise ValueError("--scope 和 --id 需要一起指定")
        if not scope:
            result = {"writingStyle": memory.render(paper, args.state_dir)}
            if not full:
                result["nextSteps"] = [output.read_step(args, "style", "list", scope="paper")]
            return result
        layer = memory.load(memory.paths(paper, args.state_dir)[scope], scope)
        item = layer["items"][memory.position(layer["items"], args.id)]
        result = dict(scope=scope, rev=layer["rev"], item=item)
        if not full and scope == "paper":
            result["nextSteps"] = [output.read_step(args, "style", "sources", id=item["sources"][0])]
        return result
    if not scope:
        layers = list(memory.layers(paper, args.state_dir).values())
        for layer in layers:
            layer["count"] = len(layer.pop("items"))
        if args.limit is not None or args.offset:
            layers = output.page(layers, args)
        result = {"layers": layers}
        if not full:
            target = next((row["scope"] for row in layers if row["count"]), layers[0]["scope"] if layers else "paper")
            result["nextSteps"] = [output.read_step(args, "style", "list", scope=target),
                                   *output.continuation(args, "style", layers, len(memory.LABELS))]
        return result
    layer = memory.load(memory.paths(paper, args.state_dir)[scope], scope)
    items = layer["items"]
    rows = output.page(items, args) if args.limit is not None or args.offset else items
    if full:
        return dict(layer, items=rows)
    layer["count"] = len(items)
    layer["items"] = [dict(id=i["id"], preview=i["text"][:12], locked=i["locked"]) for i in rows]
    step = (output.read_step(args, "style", "show", scope=scope, id=rows[0]["id"])
            if rows else output.read_step(args, "style", "list"))
    layer["nextSteps"] = [step, *output.continuation(args, "style", rows, len(items), scope=scope)]
    return layer


def run(cfg, paper, args):
    if args.action in ("list", "show", "sources"):
        return output.emit(output.compact(query(paper, args)) + "\n", full=args.full,
                           hint="用 --scope、--id 或 --limit 缩小范围。")
    result = memory.apply(paper, args.state_dir, store.open_store(paper, args.state_dir), vars(args))
    scope = result["scope"]
    if args.action in ("move", "delete"):
        step = output.read_step(args, "style", "list", scope=scope)
    else:
        step = output.read_step(args, "style", "show", scope=scope, id=result["id"])
    result["nextSteps"] = [step]
    return output.emit(output.compact(result) + "\n",
                       hint=f"已完成 {scope} #{result.get('id', result.get('deleted'))}，请用 style list 复核，勿重试写入。")
