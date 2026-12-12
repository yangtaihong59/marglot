"""内置插件 export-md：批注导出（JSON + 按段落分组的 Markdown）、批量回复与重复批注合并。

提供命令行子命令 export / reply / dedupe。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ... import store as storemod
from ...output import emit, paper_instructions, read_step
from ...plugins import McpAction, Plugin, PluginContext


def add_export(sub, add_common) -> None:
    export = sub.add_parser("export", help="导出批注：JSON + 按段落分组的 Markdown 摘要")
    add_common(export)
    export.add_argument("--paper", required=True)
    export.add_argument("--doc", default="all", help="只导出某个文档（main/supp/…），默认全部文档")
    export.add_argument("--round", default="latest", help="轮次：整数、latest（默认，最近提交的一轮）、current、all")
    export.add_argument("--status", choices=(*storemod.STATUSES, "all"), default="all")
    export.add_argument("--include-ai-notes", action="store_true", help="同时导出请作者确认的 AI 批注（默认跳过）")
    export.add_argument("--out", type=Path, default=None, help="输出目录（默认 <state>/exports/）")
    export.add_argument("--print", dest="print_format", choices=("md", "json", "none"), default="none",
                        help="同时把 Markdown 或 JSON 打到标准输出")
    export.add_argument("--full", action="store_true", help="--print 免输出上限")
    export.add_argument("--no-locations", action="store_true", help="不渲染稿件（导出不带段落位置与摘录）")


def add_reply(sub, add_common) -> None:
    reply = sub.add_parser("reply", help="写回处理状态与回复（单条或批量 JSON）")
    add_common(reply)
    reply.add_argument("--paper", required=True)
    reply.add_argument("--id", type=int, help="批注编号")
    reply.add_argument("--status", choices=("replied",))
    reply.add_argument("--declined", action="store_true", help="标注这条回复未采纳建议")
    reply.add_argument("--reply", default=None, help="回复内容（显示在网页批注下方）")
    reply.add_argument("--by", default=None, help="回复署名（如模型名；未给时取配置的 reply_by，否则留空）")
    reply.add_argument("--batch", type=Path, help='批量文件：[{"id": 3, "reply": "…", "declined": true, "by": "…"}, …]')


def add_dedupe(sub, add_common) -> None:
    dedupe = sub.add_parser("dedupe", help="列出疑似重复批注（同轮、同段、同引文、同内容、同作者、同父批注）；默认只读，--apply --yes 才合并")
    add_common(dedupe)
    dedupe.add_argument("--paper", required=True)
    dedupe.add_argument("--dry-run", action="store_true", help="只列出不修改（默认行为）")
    dedupe.add_argument("--apply", action="store_true", help="合并：每组保留最小编号，其余删除（先备份）")
    dedupe.add_argument("--yes", action="store_true", help="确认执行 --apply")


def export(cfg, paper, args) -> int:
    from ...document import build_doc
    from .exporting import export as do_export
    from .exporting import resolve_round, select_notes, write_export

    store = storemod.open_store(paper, args.state_dir)
    doc_filter = None if args.doc in (None, "", "all") else paper.doc(args.doc).id
    known = paper.docs()[0]
    names = {d.id: d.name for d in known}
    rendered: dict = {d.id: None for d in known}
    if not args.no_locations:
        status = None if args.status == "all" else args.status
        selected = select_notes(store.list(), resolve_round(store, args.round), status, doc_filter, args.include_ai_notes)
        wanted = {n["doc"] for n in selected}
        for did in [d for d in rendered if d in wanted]:
            try:
                _, built = build_doc(cfg, paper, args.state_dir, doc=did)
                rendered[did] = built.doc
            except Exception as exc:  # noqa: BLE001 - 稿件渲染失败不影响导出批注本身
                print(f"警告：{did} 渲染失败，导出不含该文档的段落位置：{exc}", file=sys.stderr)
    payload, md = do_export(store, rendered.get("main"), args.round, args.status, docs=rendered,
                            doc_filter=doc_filter, doc_names=names, include_ai_notes=args.include_ai_notes)
    out_dir = args.out or paper.state_dir(args.state_dir) / "exports"
    json_path, md_path = write_export(payload, md, out_dir)
    if args.print_format != "none":
        text = md if args.print_format == "md" else json.dumps(payload, ensure_ascii=False, indent=2)
        return emit(text + "\n", full=args.full,
                    hint=f"已导出，仅打印超限。count={payload['count']}，请直接读取 {json_path} 或 {md_path}。"
                         "可用 --round/--status/--doc 缩小范围。")
    out = {"count": payload["count"], "round": payload["round"], "status": payload["status"],
           "json": str(json_path), "markdown": str(md_path)}
    if not args.full:
        try:
            out.update(paper_instructions(cfg, paper, args))
            out.update(args.receipt("export", paper, args, payload["round_info"]))
        except (ValueError, OSError) as exc:
            raise ValueError(f"{exc}。已导出 {json_path} 和 {md_path}，勿重新导出。") from exc
        out.setdefault("nextSteps", []).insert(0, read_step(
            args, "note", "list", round=str(payload["round"]), doc=doc_filter,
            status=None if args.status == "all" else args.status))
    return emit(json.dumps(out, ensure_ascii=False) + "\n", full=args.full,
                hint=f"已导出 count={payload['count']}，请读取 {json_path} 或 {md_path}，勿重新导出。")


def default_reply_by(cfg, paper) -> str | None:
    """未传 --by 时的默认回复署名：依次取论文/defaults 配置、插件配置与顶层配置；未配置时留空。"""
    raw = ((getattr(paper, "settings", {}) or {}).get("reply_by")
           or (cfg.extra.get("plugins", {}).get("export-md") or {}).get("reply_by")
           or cfg.extra.get("reply_by"))
    return str(raw).strip() or None if raw else None


def reply(cfg, paper, args) -> int:
    from .exporting import load_batch

    store = storemod.open_store(paper, args.state_dir)
    by = (args.by or "").strip() or default_reply_by(cfg, paper)
    if args.batch:
        results = store.reply_many(load_batch(args.batch), default_by=by)
        print(json.dumps({"updated": [r["id"] for r in results]}, ensure_ascii=False))
        return 0
    if args.id is None or args.status is None:
        print("错误：单条回复需要 --id 与 --status（或用 --batch 文件）", file=sys.stderr)
        return 2
    result = store.reply(args.id, args.status, args.reply, reply_by=by, declined=args.declined)
    print(json.dumps({"id": result["id"], "status": result["status"], "reply": result["reply"],
                      "declined": result["declined"], "reply_by": result["reply_by"]}, ensure_ascii=False))
    return 0


def dedupe(cfg, paper, args) -> int:
    store = storemod.open_store(paper, args.state_dir)
    groups = store.duplicate_groups()
    if not groups:
        print("没有疑似重复批注")
        return 0
    for group in groups:
        keep, rest = group[0], group[1:]
        print(f"第 {keep['round']} 轮 · {keep['para_id']} · 保留 #{keep['id']}，重复 "
              + "、".join(f"#{n['id']}" for n in rest) + f" · 创建 {keep['created_at']}")
        print(f"    引文：{(keep.get('quote') or '（无）')[:60]}")
        print(f"    内容：{keep['text'][:80]}")
        for n in rest:
            if n.get("reply"):
                print(f"    #{n['id']} 已有回复：{n['reply'][:60]}")
    total = sum(len(g) - 1 for g in groups)
    print(f"共 {len(groups)} 组，可合并删除 {total} 条")
    if args.apply and not args.dry_run:
        if not args.yes:
            print("未执行：合并会删除批注，请确认后加 --yes 重新运行", file=sys.stderr)
            return 2
        backup = store.backup()
        removed = store.merge_duplicates()
        print(f"已备份到 {backup}；删除 {len(removed)} 条：" + "、".join(f"#{n['id']}" for n in removed))
    else:
        print("只读模式，未修改任何数据（--apply --yes 才合并）")
    return 0


def _setup(ctx: PluginContext) -> None:
    ctx.add_command("export", add_export, export, order=20, group="note", actions={
        "export": McpAction("export*(paper) 写双文件，默认跳过待确认 AI 串",
                            "默认最近提交轮，无提交取当前轮。print_format 仅控制额外打印，写后按路径核对。")})
    ctx.add_command("reply", add_reply, reply, order=30, group="note", actions={
        "reply": McpAction("reply*(paper,id,status=replied,reply 或 batch) 署名 by",
                           "单条需 id、status=replied 和回复，或用 batch JSON 数组。declined 表示未采纳。"
                           "批量条目 by 优先于命令 by，其后依次取论文/defaults、插件、顶层 reply_by，最后留空。",
                           {"id": 1, "status": "replied", "reply": "已修改", "by": "MODEL"})})
    ctx.add_command("dedupe", add_dedupe, dedupe, order=50, group="note", actions={
        "dedupe": McpAction("dedupe(paper) apply+yes*确认 备份后合并删除")})


EXPORT_MD = Plugin(
    name="export-md", version="1", summary="命令行导出批注（JSON + Markdown）、批量回复与重复批注合并",
    setup=_setup,
    capabilities=("write:<论文>/paper-session/review/exports/（或 --out 指定目录）",
                  "write:批注库（reply 写回状态与回复；dedupe --apply --yes 合并前先备份）"),
)
