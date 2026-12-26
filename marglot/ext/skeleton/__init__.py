"""内置插件 skeleton：论文的论证骨架（全文 → 节 → 段 → 句），存于稿件目录的 skeleton.yaml（只对中文主稿）。

- 命令行（也是 MCP 工具）：``skeleton extract | check | show | flow | blind-step | story | zoom | trace | refresh | blind-pack | blind-compare | dismiss | budget | budget-apply | locks | lock | unlock``；
- HTTP：``GET /api/papers/{pid}/skeleton``、``GET /api/papers/{pid}/skeleton/blind``、``GET/POST/PUT /api/papers/{pid}/skeleton/story``、
  ``POST /api/papers/{pid}/skeleton/lock|unlock``、``GET/POST /api/papers/{pid}/skeleton/budget``；
- 前端：应用“骨架”、段头的段作用徽标与段首的骨架主张（页边对照）（static/shell/apps/skeleton.js、static/skeleton.css）。

正文只读。骨架文件由人或 AI 编辑，主旨文件 story.md 由作者编辑，定稿锁存于 skeleton-locks.yaml。格式见 docs/skeleton.md。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from fastapi import Body, HTTPException

from ...output import emit, navigated, read_step
from ...plugins import McpAction, Plugin, PluginContext
from ...store import Store
from . import blind, budget, desk, flow, inventory, lock, reading, steps as blind_steps, story, zoom
from . import skeleton as sk
from .churn import churn
from .queries import check, comparison, help_step, step
from .source import merges


def blind_file(state_dir, doc_id: str, lang: str = "zh"):
    """最近一次盲读对照的数据：<state_dir>/skeleton/blind-<doc>.json，英文稿为 blind-<doc>-en.json（在 paper-session 下，不入库）。"""
    return state_dir / "skeleton" / f"blind-{doc_id}{'' if lang == 'zh' else '-' + lang}.json"


def read_blind(state_dir: Path, doc_id: str, lang: str = "zh") -> dict | None:
    path = blind_file(state_dir, doc_id, lang)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def write_blind(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


def payload(doc, filename: str, state_dir: Path, repo: Path, paper: str, sections=None) -> dict:
    """HTTP 接口与 check 共用：骨架、逐段状态、全部问题与视图数据（读稿、论证地图、排好序的问题、按问题、主张索引）。
    没有骨架文件时 skeleton 为 null。"""
    path = sk.skeleton_path(doc, filename)
    skel = sk.load(path)
    if skel is None:
        return {"skeleton": None, "file": path.name, "paras": {}, "issues": [], "views": None}
    if sections is None:
        sections = sk.parse_doc(doc, sk.skeleton_lang(skel))
    flow_rows = flow.build(skel, sections)
    rounds = Store.submitted_rounds(state_dir / "annotations.sqlite", paper)
    issues = sk.check(skel, sections, sk.parse_doc(doc, "en") if "en" in doc.langs() and sk.skeleton_lang(skel) != "en" else None,
                      blind=read_blind(state_dir, doc.id), merged=merges(doc), churn=churn(doc, repo, rounds),
                      flow_rows=flow_rows)
    issues += story.check(skel, story.payload(story.read(path.with_name("story.md")), skel))
    extras, more = desk.extras(doc, path, skel)
    issues += more
    issues.sort(key=lambda i: sk.LEVELS.index(i["level"]))
    views = {**sk.views(skel), "reading": reading.reading(skel), "map": reading.argument_map(skel),
             "flow": flow_rows,
             "issues": reading.ordered_issues(skel, issues, sections)}
    return {"skeleton": skel, "file": path.name, "paras": sk.para_status(issues), "issues": issues, "views": views,
            **extras}


def add_parser(sub, add_common) -> None:
    p = sub.add_parser("skeleton", help="论证骨架：extract 生成空骨架、check 检查、show 打印大纲 / 按问题 / 主张索引、"
                                        "zoom 按层级逐块看、trace 从段与句追到主场、refresh 刷新句级骨架、"
                                        "flow 顺读、blind-step 逐段盲读、blind-pack 导出盲读阅读包、blind-compare 对照读者作答与骨架、dismiss 标记盲读误报、"
                                        "story 查看主旨、inventory 对象清单与候选建议、"
                                        "budget 看篇幅预算、budget-apply 套期刊画像、locks 看定稿锁、lock / unlock 锁定与解锁")
    add_common(p)
    p.add_argument("action", choices=("extract", "check", "show", "zoom", "trace", "refresh",
                                      "blind-pack", "blind-compare", "blind-step", "flow", "dismiss", "story", "inventory", *desk.ACTIONS))
    p.add_argument("--paper", required=True)
    p.add_argument("--doc", default="main")
    p.add_argument("--section", default=None,
                   help="按节定位（节的 \\label，无 label 时为标题文字；flow、blind-step、blind-pack 与 lock 含子节，摘要写 摘要）")
    p.add_argument("--level", type=int, choices=(0, 1, 2, 3), default=0,
                   help="zoom：0 列节块（--block 全文 看顶层问答）、1 一节、2 一段、3 一段原文（逐句核对）")
    p.add_argument("--block", default=None, help="zoom / blind-pack：照抄目录中的块编号，保留拆块号")
    p.add_argument("--ends", action="store_true", help="zoom --level 3：每句超过 28 字时只显示首尾各 14 字")
    p.add_argument("--leads", action="store_true", help="zoom --level 1：串看节内各论证段的首句")
    p.add_argument("--out", default=None, help="blind-pack：分块导出到这个目录（每块一个文件，便于每块单独派读者）")
    p.add_argument("--reread", action="store_true", help="blind-pack：只导出含需重读段或有合并来源段的节")
    p.add_argument("--session", help="blind-step 盲读会话名，flow 用同名会话对照实读")
    p.add_argument("--response", help="blind-step 作答 JSON，含 id、token、learns，可选 next、resolved、why")
    p.add_argument("--reader", action="append", default=None,
                   help="blind-compare：传 reader.json 合并作答并覆盖报告，可重复；省略只读已存报告")
    p.add_argument("--lang", default="zh",
                   help="盲读及其对照使用哪种语言的稿（en 为里程碑英文盲读，仍与中文骨架对照）")
    p.add_argument("--sentences", action="store_true", help="extract：每段切句，每句给原文前 20 字作提示")
    p.add_argument("--para", help="段编号，show 按段读句级计划；budget / locks / lock / unlock 选一段；dismiss：读着散用段编号，断裂用段编号/后一句编号")
    p.add_argument("--reason", help="dismiss：判定为误报的理由；unlock 与内容变动后的 lock：理由，须引用用户原话")
    p.add_argument("--by", help="lock / unlock：操作人，默认终端里为用户，其余为 Agent")
    p.add_argument("--profile", help="budget-apply：内置画像名或 YAML 文件路径，省略则列出内置画像")
    p.add_argument("--map", action="append", metavar="节=部分", help="budget-apply：节对应画像的哪个部分，可重复，省略则列出两边")
    p.add_argument("--overwrite", action="store_true", help="budget-apply：覆盖已有预算，默认跳过")
    p.add_argument("--write", action="store_true", help="refresh：更新该段指纹，句数变动时重建句级骨架")
    p.add_argument("--suggest", action="store_true", help="inventory：从表格首列和带 label 的节标题列候选对象（只打印、不写文件）")
    p.add_argument("--json", action="store_true", help="check / flow / inventory / budget：输出 JSON")
    story_opts = p.add_mutually_exclusive_group()
    story_opts.add_argument("--init", action="store_true", help="story：新建 story.md 模板")
    story_opts.add_argument("--ack", action="store_true", help="story：记录已对齐的主旨指纹")
    view = p.add_mutually_exclusive_group()
    view.add_argument("--by-question", action="store_const", const="question", dest="view",
                      help="show：每个问题下的节、主场段与引用处")
    view.add_argument("--claims", action="store_const", const="claims", dest="view",
                      help="show：主张索引（每个主场 key 的主场段与全部引用处）")


def mcp_actions():
    def action(signature, fields, help_text, example=None, required=()):
        return McpAction(signature, help_text, example or {}, fields=("paper", "doc", *fields.split()),
                         required=required)

    return {
        "show": action("论证 show(paper)", "view section para", "默认节树。view 用 question 或 claims 列问题或主张。"
                       "section 只看直属段，para 读一段的句级计划。", {"view": "question"}),
        "check": action("check(paper)", "section para json", "先看全篇计数，section 查位置，para 查原消息。"
                        "交集筛选不改变全篇错误退出码。", {"json": True}),
        "zoom": action("zoom(paper)", "level block ends leads", "默认列节块号。按目录原样传 block，"
                       "level 1 读节，2 读段计划，3 核逐句原文。0 层 block=全文 看顶层问答。", {"level": 1}),
        "story": action("story(paper) init*/ack*", "init ack", "写改审前读作者主旨。init 建模板，ack 在对齐后记录指纹。"),
        "trace": action("trace(paper,para)", "para", "追溯段、句引用和主场。", required=("para",)),
        "refresh": action("refresh(paper,para) write*", "para write", "比对句级计划。write 更新骨架。", required=("para",)),
        "extract": action("extract(paper)", "section para sentences", "从正文列节。section、para 交集生成 YAML，"
                          "sentences 带每句前 20 字。"),
        "flow": action("flow(paper)", "section para session lang json", "按正文顺序看读者的问题和段落的取舍。"
                       "para 对读段尾与下段首句。完成盲读后用同一 session、section、lang 对照。"),
        "blind-step": action("blind-step(paper,session) response*", "section session lang response",
                             "逐段盲读。首次不传 response。交卷时传含 id、token、learns 的 JSON 字符串，"
                             "可写 next、resolved（解答了哪些段的问题）和 why。", required=("session",)),
        "blind-pack": action("blind-pack(paper) out*", "section block lang reread out", "只给读者正文包。"
                             "section 含子节，block 取目录中的原块，out 分块写文件。"),
        "blind-compare": action("blind-compare(paper) reader* 覆盖", "section para lang reader",
                                "省略 reader 只读存档。先 blind-pack 派读，再以 reader 文件路径数组生成一次报告。"
                                "section 查接交，para 查单段原句、误报理由和指纹。英文始终用 lang=en。"),
        "dismiss": action("dismiss*(paper,para,reason)", "para reason lang", "只标中文盲读误报。para 为段号或段号/后一句序号。",
                          {"reason": "前句已给条件"}, ("para", "reason")),
        "inventory": action("inventory(paper)", "suggest json", "对象清单出现位置与次数；suggest 从表首列和带 label 节标题列候选。"),
        "budget": action("budget", "section para json", "改稿前先看：各节现有字数、目标区间、差多少。section 给这一节的预算、现状与已锁段。",
                         {"section": "sec:intro"}),
        "budget-apply": action("budget-apply profile map*", "profile map overwrite",
                               "把期刊画像套成预算初值。先只传 profile 看两边，map 由用户定，已有预算默认跳过。",
                               {"profile": "tnnls", "map": ["sec:intro=introduction"]}),
        "locks": action("locks", "section para", "列定稿锁。para 查锁定时原文与现在的差异。"),
        "lock": action("lock*(section|para)", "section para reason", "用户说定稿才锁。锁后改动会让 check 报错，"
                       "重锁已改内容须经用户同意并给 reason。", {"section": "sec:intro"}),
        "unlock": action("unlock*(section|para,reason)", "section para reason",
                         "Agent 不得自行解锁。须先经用户同意，reason 引用用户原话。",
                         {"section": "sec:intro", "reason": "用户说：引言再改一次"}, ("reason",)),
    }


def interactive():
    return os.environ.get("MARGLOT_CALLER") == "mcp" or sys.stdout.isatty()


def run_extract(doc, args):
    sections = sk.parse_doc(doc)
    if args.section or args.para or not interactive():
        text = sk.extract(sections, doc.id, args.section, args.sentences, args.para)
    else:
        lines = []
        for sec in sections:
            paras = [p for p in sec.paras if not p.is_float]
            count = f" {sum(len(p.sentences()) for p in paras)} 句" if args.sentences else ""
            lines.append(f"{sec.ref} {sec.title} {len(paras)} 段{count}")
        target = step(args, section=sections[0].ref, sentences=args.sentences) if sections else help_step(args)
        text = navigated("\n".join(lines) + "\n", [target], args)
    return emit(text, hint="用 --section 或 --para 缩小范围。")


def pack_output(doc, args, reread):
    sections = sk.parse_doc(doc, args.lang)
    hint = "用 --section 或 --block 缩小范围。"
    empty = "没有需要重读的段\n"
    if not (args.out or args.block) and (args.section or not interactive()):
        text = blind.pack(sections, doc.id, args.section, args.lang, reread=reread)
        return emit(text or empty, hint=hint)
    catalog = []
    blocks = blind.pack_blocks(sections, doc.id, args.section, args.lang, reread=reread, catalog=catalog)
    if args.reread and not blocks:
        return emit(empty)
    if args.block:
        blocks = [(bid, text) for bid, text in blocks if bid == args.block]
        if not blocks:
            raise KeyError(f"没有阅读块 {args.block}")
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        files = []
        for k, (bid, text) in enumerate(blocks, 1):
            name = f"{k:02d}-{bid.replace('@', '-')}.md"
            (out / name).write_text(text, encoding="utf-8")
            files.append(f"{name} {len(text)}\n")
        return emit("".join(files), hint=f"已写 {len(files)} 份到 {out}。勿重试。")
    if args.block:
        return emit(blocks[0][1], hint=hint)
    lines = [f"{ref} {bid} {n} 段 {size} 字" for ref, bid, n, size in catalog]
    target = step(args, block=blocks[0][0], lang=args.lang, reread=args.reread) if blocks else help_step(args)
    return emit(navigated("\n".join(lines) + "\n", [target], args), hint=hint)


def run_show(skel, args):
    mode = args.view or "tree"
    if args.para:
        text = sk.show(skel, mode, args.section, args.para)
        if not text.strip():
            return emit(navigated("没有匹配的段落或引用。\n", [step(args, view=args.view, section=args.section)], args))
        target = read_step(args, "skeleton", "zoom", doc=args.doc, level=3, block=args.para)
    elif not args.section:
        text, first = sk.show_index(skel, mode)
        target = step(args, view=args.view, section=first) if first else help_step(args)
    else:
        text = sk.show(skel, mode, args.section)
        if args.view:
            groups = sk.claims(skel) if mode == "claims" else sk.by_question(skel)
            pid = next((r["para"] for g in groups for key in ("homes", "refs") for r in g[key]
                        if r["ref"] == args.section and r["para"]), None)
        else:
            pid = next((p["id"] for sec, _ in sk.chains(skel) if sec.get("ref") == args.section
                        for p in sec.get("paras") or [] if p.get("id")), None)
        if pid and text.strip():
            target = step(args, view=args.view, section=args.section, para=pid)
        else:
            target = step(args, view=args.view)
    return emit(navigated(text, [target], args), hint="用 --section 选节或 --para 选段。")


def flow_view(doc, skel, state, section=None, para=None, session=None, lang="zh"):
    language = sk.skeleton_lang(skel)
    sections = sk.parse_doc(doc, language)
    if session is None:
        return flow.select(flow.build(skel, sections), section, para)
    source = sections if lang == language else sk.parse_doc(doc, lang)
    answers = blind_steps.read(state, doc.id, lang, section, session, source, report=True)
    rows = flow.build(skel, source, reading=True, primary=sections if lang != language else None)
    return flow.select(rows, section, para, answers)


def setup(ctx: PluginContext) -> None:
    filename = ctx.config.get("file", "skeleton.yaml")

    def run_story(path: Path, args) -> int:
        target = path.with_name("story.md")
        if args.init:
            try:
                story.init(target)
            except FileExistsError:
                raise ValueError(f"主旨文件 {target} 已存在") from None
            return emit(f"已写入 {target}\n")
        text = story.read(target)
        if text is None:
            raise FileNotFoundError(f"没有主旨文件 {target}；先用 skeleton story --init 新建")
        if args.ack:
            story.ack(path, text)
            return emit(f"已更新 {path} 的 story\n")
        return emit(text)

    def run_blind_pack(doc, cfg, paper, args) -> int:
        reread = None
        if args.reread:
            res = payload(doc, filename, paper.state_dir(args.state_dir), cfg.repo, paper.name)
            reread = {i["para"] for i in res["issues"] if i["code"] in ("reread", "merged_para")}
            if not reread:
                return emit("没有需要重读的段\n")
        return pack_output(doc, args, reread)

    def run(cfg, paper, args) -> int:
        doc = paper.doc(args.doc)
        if args.response is not None and args.action != "blind-step":
            raise ValueError("--response 只用于 blind-step")
        if args.leads and args.level != 1:
            raise ValueError("--leads 只用于 --level 1")
        if args.action == "extract":
            return run_extract(doc, args)
        if args.action == "blind-pack":
            return run_blind_pack(doc, cfg, paper, args)
        if args.action == "inventory" and args.suggest:
            return emit(inventory.format_suggest(sk.parse_doc(doc), as_json=args.json))
        state = paper.state_dir(args.state_dir)
        if args.action == "blind-step":
            answer = json.loads(args.response) if args.response is not None else None
            if args.response is not None and not isinstance(answer, dict):
                raise ValueError("--response 需要 JSON 对象")
            result = blind_steps.read(state, doc.id, args.lang, args.section, args.session,
                                      sk.parse_doc(doc, args.lang), answer)
            return emit(json.dumps(result, ensure_ascii=False) + "\n")
        if args.action == "blind-compare":
            saved = blind_file(state, doc.id, args.lang)
            if not args.reader:
                report = read_blind(state, doc.id, args.lang)
                if report is None:
                    text = (f"没有报告 {saved}。先用 skeleton blind-pack --lang {args.lang} 派读，"
                            f"再用 skeleton blind-compare --lang {args.lang} --reader reader.json 生成。\n")
                    return emit(navigated(text, [help_step(args)], args), code=2)
                return emit(comparison(args, saved, report), hint="用 --section 或 --para 定位。")
        path = sk.skeleton_path(doc, filename)
        if not path.is_file() and (args.action != "story" or args.ack):
            raise FileNotFoundError(f"没有骨架文件 {path}；先用 skeleton extract 生成")
        if args.action == "flow":
            rows = flow_view(doc, sk.load(path), state, args.section, args.para, args.session, args.lang)
            return emit(json.dumps(rows, ensure_ascii=False) + "\n" if args.json else flow.describe(rows, bool(args.para)),
                        hint="用 --section 选节，或用 --para 对读段尾与下一段首句。")
        if args.action == "story":
            return run_story(path, args)
        if args.action == "refresh":
            if not args.para:
                raise ValueError("refresh 需要 --para ID")
            real = next((p for sec in sk.parse_doc(doc) for p in sec.paras if p.id == args.para), None)
            if real is None:
                raise KeyError(f"正文里没有段 {args.para}")
            return emit(sk.refresh(path, real, args.write),
                        hint=f"已更新 1 段 {path}。勿重试。" if args.write else "")
        if args.action == "blind-compare":
            reader = blind.merge([json.loads(Path(f).read_text(encoding="utf-8")) for f in args.reader])
            text = story.read(path.with_name("story.md"))
            res = blind.compare(sk.load(path), sk.parse_doc(doc, args.lang), reader, args.lang,
                                story_thesis=story.thesis(text) if text is not None else None)
            write_blind(saved, res)
            return emit(comparison(args, saved, res),
                        hint=f"已写 1 份报告到 {saved}。不要重传 reader，用 --section 或 --para 回读。")
        if args.action == "dismiss":
            if args.lang != "zh":
                raise ValueError("dismiss 只用于 check 的中文盲读警告")
            reason = (args.reason or "").strip()
            if not args.para or not reason:
                raise ValueError("dismiss 需要 --para 段编号[/后一句编号] 和非空的 --reason 理由")
            report = read_blind(state, doc.id)
            if report is None:
                raise FileNotFoundError("没有中文盲读报告，先用 skeleton blind-compare --reader reader.json 生成")
            blind.dismiss(report, sk.parse_doc(doc), args.para, reason)
            write_blind(blind_file(state, doc.id), report)
            return emit(f"{args.para} 误报：{reason}\n",
                        hint=f"已标 1 条误报到 {blind_file(state, doc.id)}。勿重试。")
        if args.action == "zoom":
            story_text = story.read(path.with_name("story.md")) if args.level == 0 and args.block else None
            merged = merges(doc) if args.level in (2, 3) else None
            text, target = zoom.zoom(sk.load(path), sk.parse_doc(doc), args.level, args.block, ends=args.ends,
                                     story_text=story_text, leads=args.leads, merged=merged)
            steps = []
            if target:
                steps = [step(args, **target)]
            elif not args.block:
                steps = [help_step(args)]
            return emit(navigated(text, steps, args), hint="用 --block 选块。")
        if args.action == "trace":
            if not args.para:
                raise ValueError("trace 需要 --para ID")
            return emit(sk.trace(sk.load(path), sk.parse_doc(doc), args.para, merged=merges(doc)))
        if args.action == "show":
            return run_show(sk.load(path), args)
        if args.action == "inventory":
            return emit(inventory.format_inventory(sk.load(path), sk.parse_doc(doc), as_json=args.json,
                                                   chains_fn=sk.chains, depth_fn=sk.depth))
        if args.action in desk.ACTIONS:
            by = args.by or ("用户" if os.environ.get("MARGLOT_CALLER") != "mcp" and sys.stdin.isatty() else "Agent")
            return desk.run(args, doc, path, by)
        sections = sk.parse_doc(doc)
        res = payload(doc, filename, state, cfg.repo, paper.name, sections)
        code = int(any(i["level"] == "error" for i in res["issues"]))
        return emit(check(args, path, res, sections), code=code, hint="用 --section 或 --para 定位。")

    def routes(app, services) -> None:
        registry = services["registry"]

        @app.get("/api/papers/{pid}/skeleton")
        def skeleton(pid: str, doc: str | None = None) -> dict:
            return payload(registry.doc(pid, doc), filename, registry.state_dir(pid), registry.cfg.repo, registry.paper(pid).name)

        @app.get("/api/papers/{pid}/skeleton/blind")
        def skeleton_blind(pid: str, doc: str | None = None, lang: str = "zh") -> dict:
            return {"report": read_blind(registry.state_dir(pid), registry.doc(pid, doc).id, lang)}

        def advance(pid, doc, lang, section, session, response=None):
            target = registry.doc(pid, doc)
            try:
                return blind_steps.read(registry.state_dir(pid), target.id, lang, section, session,
                                        sk.parse_doc(target, lang), response)
            except (ValueError, KeyError) as exc:
                raise HTTPException(400, str(exc)) from None

        @app.get("/api/papers/{pid}/skeleton/blind-step")
        def current(pid: str, session: str, doc: str | None = None, lang: str = "zh", section: str | None = None):
            return advance(pid, doc, lang, section, session)

        @app.post("/api/papers/{pid}/skeleton/blind-step")
        def submit(pid: str, session: str, response: dict, doc: str | None = None, lang: str = "zh", section: str | None = None):
            return advance(pid, doc, lang, section, session, response)

        @app.get("/api/papers/{pid}/skeleton/flow")
        def get_flow(pid: str, doc: str | None = None, section: str | None = None, para: str | None = None,
                     session: str | None = None, lang: str = "zh"):
            target = registry.doc(pid, doc)
            skel = sk.load(sk.skeleton_path(target, filename))
            if skel is None:
                raise HTTPException(404, "没有骨架文件")
            try:
                return flow_view(target, skel, registry.state_dir(pid), section, para, session, lang)
            except (ValueError, KeyError) as exc:
                raise HTTPException(400, str(exc)) from None

        @app.get("/api/papers/{pid}/skeleton/story")
        def get_story(pid: str, doc: str | None = None) -> dict:
            path = sk.skeleton_path(registry.doc(pid, doc), filename)
            return story.payload(story.read(path.with_name("story.md")), sk.load(path))

        @app.post("/api/papers/{pid}/skeleton/story", status_code=201)
        def init_story(pid: str, doc: str | None = None) -> dict:
            path = sk.skeleton_path(registry.doc(pid, doc), filename)
            try:
                story.init(path.with_name("story.md"))
            except FileExistsError:
                raise HTTPException(409, "主旨文件已存在") from None
            return story.payload(story.TEMPLATE, sk.load(path))

        @app.put("/api/papers/{pid}/skeleton/story")
        def put_story(pid: str, doc: str | None = None, text: str = Body(embed=True)) -> dict:
            path = sk.skeleton_path(registry.doc(pid, doc), filename)
            path.with_name("story.md").write_bytes(text.encode("utf-8"))
            return story.payload(text, sk.load(path))

        def opened(pid, doc):
            found = registry.doc(pid, doc)
            path = sk.skeleton_path(found, filename)
            skel = sk.load(path)
            if skel is None:
                raise HTTPException(404, "没有骨架文件")
            return path, skel, desk.languages(found)

        def change_lock(change, pid, doc, reason, para, section) -> dict:
            if bool(para) == bool(section):
                raise HTTPException(400, "给出一段或一节")
            try:
                return change(*opened(pid, doc), "用户（网页）", reason, para=para, section=section)
            except KeyError as e:
                raise HTTPException(404, e.args[0]) from None
            except ValueError as e:
                raise HTTPException(409, str(e)) from None

        @app.post("/api/papers/{pid}/skeleton/lock")
        def post_lock(pid: str, doc: str | None = None, para: str = Body(""), section: str = Body(""), reason: str = Body("")) -> dict:
            return change_lock(lock.lock, pid, doc, reason, para, section)

        @app.post("/api/papers/{pid}/skeleton/unlock")
        def post_unlock(pid: str, doc: str | None = None, para: str = Body(""), section: str = Body(""), reason: str = Body("")) -> dict:
            return change_lock(lock.unlock, pid, doc, reason, para, section)

        @app.get("/api/papers/{pid}/skeleton/budget")
        def get_budget(pid: str, doc: str | None = None) -> dict:
            """套用画像要用的两边：内置画像与各顶层节的现有字数。"""
            _, skel, by_lang = opened(pid, doc)
            rep = budget.report(skel, by_lang, set())
            return {"profiles": budget.profiles(), "sections": [r for r in rep["sections"] if not r["depth"]]}

        @app.post("/api/papers/{pid}/skeleton/budget")
        def post_budget(pid: str, doc: str | None = None, profile: str = Body(), mapping: dict[str, str] = Body(),
                        overwrite: bool = Body(False)) -> dict:
            path, _, by_lang = opened(pid, doc)
            found = next((p for p in budget.profiles() if p["name"] == profile), None)
            if found is None:
                raise HTTPException(404, "没有这份画像")
            try:
                return budget.apply(path, found, mapping, by_lang, overwrite)
            except KeyError as e:
                raise HTTPException(404, e.args[0]) from None
            except ValueError as e:
                raise HTTPException(409, str(e)) from None

    def resolve(registry, link):
        paper = registry.paper(link["paper"])
        doc = registry.doc(paper.id, link["doc"])
        path = sk.skeleton_path(doc, filename)
        if not path.resolve().is_relative_to(paper.dir.resolve()):
            raise ValueError("骨架文件超出稿件目录")
        tree = sk.load(path)
        if not tree:
            raise ValueError("文档没有骨架")
        if link.get("para"):
            hits = [p for p in sk.places(tree) if not p["sentence"] and p["para"] == link["para"]]
            if len(hits) != 1:
                raise ValueError("骨架段落有歧义" if hits else "骨架段落不存在")
        return dict(link, paper=paper.id)

    def search(registry, pid):
        from ...objects import reference

        paper = registry.paper(pid)
        if getattr(paper, "is_briefs", False):
            return
        for doc in paper.docs()[0]:
            path = sk.skeleton_path(doc, filename)
            if not path.resolve().is_relative_to(paper.dir.resolve()):
                raise ValueError("骨架文件超出稿件目录")
            tree = sk.load(path)
            if not tree:
                continue
            identity = dict(paper=paper.id, doc=doc.id)
            if tree.get("thesis"):
                yield dict(key=doc.id, type="skeleton", title=doc.name, text=tree["thesis"],
                           ref=reference("skeleton", identity))
            for row in sk.places(tree):
                if row["text"]:
                    yield dict(key=[doc.id, row["para"], row["sentence"]], type="skeleton", title=row["title"],
                               text=row["text"], ref=reference("skeleton", identity, dict(para=row["para"])))

    ctx.add_search_source("skeleton", scan=search)
    ctx.add_link("skeleton", title="论证骨架", path=("paper", "doc"), fragment="para", resolve=resolve)
    ctx.add_command("skeleton", add_parser, run, group="skeleton", actions=mcp_actions())
    ctx.add_routes(routes)
    ctx.add_script("static/shell/apps/skeleton.js")
    ctx.add_style("static/skeleton.css")


SKELETON = Plugin(name="skeleton", display_name="论证骨架", category="写作质量", version="1", default=False, summary="论证骨架：全文 → 节 → 段 → 句的主张与关系（命令行、接口、应用“骨架”与段头徽标）",
                  setup=setup, capabilities=("write:<稿件目录>/story.md", "write:逐段盲读会话（paper-session）", "write:骨架中的目标段或 story（仅命令行）",
                                              "write:骨架中的 budget 字段", "write:<稿件目录>/skeleton-locks.yaml"))
