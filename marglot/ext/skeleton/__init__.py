"""内置插件 skeleton：论文的论证骨架（全文 → 节 → 段 → 句），存于稿件目录的 skeleton.yaml（只对中文主稿）。

- 命令行（也是 MCP 工具）：``skeleton extract | check | show | story | zoom | trace | refresh | blind-pack | blind-compare | dismiss``；
- HTTP：``GET /api/papers/{pid}/skeleton``、``GET /api/papers/{pid}/skeleton/blind``、``GET/POST/PUT /api/papers/{pid}/skeleton/story``；
- 前端：应用“骨架”、段头的段作用徽标与段首的骨架主张（页边对照）（static/shell/apps/skeleton.js、static/skeleton.css）。

正文只读。骨架文件由人或 AI 编辑，主旨文件 story.md 由作者编辑。格式见 docs/skeleton.md。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import Body, HTTPException

from ...plugins import Plugin, PluginContext
from ...store import Store
from . import blind, reading, story, zoom
from . import skeleton as sk
from .churn import churn
from .source import merges


def blind_file(state_dir, doc_id: str, lang: str = "zh"):
    """最近一次盲读对照的数据：<state_dir>/skeleton/blind-<doc>.json，英文稿为 blind-<doc>-en.json（在 paper-session 下，不入库）。"""
    return state_dir / "skeleton" / f"blind-{doc_id}{'-en' if lang == 'en' else ''}.json"


def read_blind(state_dir: Path, doc_id: str, lang: str = "zh") -> dict | None:
    path = blind_file(state_dir, doc_id, lang)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def write_blind(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


def payload(doc, filename: str, state_dir: Path, repo: Path, paper: str) -> dict:
    """接口与 check --json 共用：骨架、逐段状态、全部问题与视图数据（读稿、论证地图、排好序的问题、按问题、主张索引）。
    没有骨架文件时 skeleton 为 null。"""
    path = sk.skeleton_path(doc, filename)
    skel = sk.load(path)
    if skel is None:
        return {"skeleton": None, "file": path.name, "paras": {}, "issues": [], "views": None}
    sections = sk.parse_doc(doc)
    rounds = Store.submitted_rounds(state_dir / "annotations.sqlite", paper)
    issues = sk.check(skel, sections, sk.parse_doc(doc, "en") if doc.en else None,
                      blind=read_blind(state_dir, doc.id), merged=merges(doc), churn=churn(doc, repo, rounds))
    issues += story.check(skel, story.payload(story.read(path.with_name("story.md")), skel))
    issues.sort(key=lambda i: sk.LEVELS.index(i["level"]))
    views = {**sk.views(skel), "reading": reading.reading(skel), "map": reading.argument_map(skel),
             "issues": reading.ordered_issues(skel, issues, sections)}
    return {"skeleton": skel, "file": path.name, "paras": sk.para_status(issues), "issues": issues, "views": views}


def add_parser(sub, add_common) -> None:
    p = sub.add_parser("skeleton", help="论证骨架：extract 生成空骨架、check 检查、show 打印大纲 / 按问题 / 主张索引、"
                                        "zoom 按层级逐块看、trace 从段与句追到主场、refresh 刷新句级骨架、"
                                        "blind-pack 导出盲读阅读包、blind-compare 对照读者作答与骨架、dismiss 标记盲读误报、story 查看主旨")
    add_common(p)
    p.add_argument("action", choices=("extract", "check", "show", "zoom", "trace", "refresh", "blind-pack", "blind-compare", "dismiss", "story"))
    p.add_argument("--paper", required=True)
    p.add_argument("--doc", default="main")
    p.add_argument("--section", default=None,
                   help="extract / blind-pack：只要这一节（节的 \\label，无 label 时为标题文字；blind-pack 含其子节）")
    p.add_argument("--level", type=int, choices=(0, 1, 2, 3), default=0,
                   help="zoom：0 全文、1 一节、2 一段、3 一段原文（逐句核对）")
    p.add_argument("--block", default=None, help="zoom：块编号（节 ref 或段编号）；不给时列出该层全部块与字数")
    p.add_argument("--ends", action="store_true", help="zoom --level 3：每句超过 28 字时只显示首尾各 14 字")
    p.add_argument("--leads", action="store_true", help="zoom --level 1：串看节内各论证段的首句")
    p.add_argument("--out", default=None, help="blind-pack：分块导出到这个目录（每块一个文件，便于每块单独派读者）")
    p.add_argument("--reread", action="store_true", help="blind-pack：只导出含需重读段或有合并来源段的节")
    p.add_argument("--reader", action="append", default=None,
                   help="blind-compare：读者按阅读包模板写的 reader.json；分块派读时可给多次，作答合并后对照")
    p.add_argument("--lang", choices=("zh", "en"), default="zh",
                   help="blind-pack / blind-compare：读哪种语言的稿（en 为里程碑英文盲读，仍与中文骨架对照）")
    p.add_argument("--sentences", action="store_true", help="extract：每段切句，每句给原文前 20 字作提示")
    p.add_argument("--para", help="trace / refresh：段编号；dismiss：读着散用段编号，断裂用段编号/后一句编号")
    p.add_argument("--reason", help="dismiss：判定为误报的理由")
    p.add_argument("--write", action="store_true", help="refresh：更新该段指纹，句数变动时重建句级骨架")
    p.add_argument("--json", action="store_true", help="check：输出 JSON")
    story_opts = p.add_mutually_exclusive_group()
    story_opts.add_argument("--init", action="store_true", help="story：新建 story.md 模板")
    story_opts.add_argument("--ack", action="store_true", help="story：记录已对齐的主旨指纹")
    view = p.add_mutually_exclusive_group()
    view.add_argument("--by-question", action="store_const", const="question", dest="view",
                      help="show：每个问题下的节、主场段与引用处")
    view.add_argument("--claims", action="store_const", const="claims", dest="view",
                      help="show：主张索引（每个主场 key 的主场段与全部引用处）")


def setup(ctx: PluginContext) -> None:
    filename = ctx.config.get("file", "skeleton.yaml")

    def run_story(path: Path, args) -> int:
        target = path.with_name("story.md")
        if args.init:
            try:
                story.init(target)
            except FileExistsError:
                raise ValueError(f"主旨文件 {target} 已存在") from None
            print(f"已写入 {target}")
            return 0
        text = story.read(target)
        if text is None:
            raise FileNotFoundError(f"没有主旨文件 {target}；先用 skeleton story --init 新建")
        if args.ack:
            story.ack(path, text)
            print(f"已更新 {path} 的 story_zh")
        else:
            print(text, end="")
        return 0

    def run_blind_pack(doc, cfg, paper, args) -> int:
        reread = None
        if args.reread:
            res = payload(doc, filename, paper.state_dir(args.state_dir), cfg.repo, paper.name)
            reread = {i["para"] for i in res["issues"] if i["code"] in ("reread", "merged_para")}
            if not reread:
                print("没有需要重读的段")
                return 0
        sections = sk.parse_doc(doc, args.lang)
        if args.out:
            blocks = blind.pack_blocks(sections, doc.id, args.section, args.lang, reread=reread)
            if args.reread and not blocks:
                print("没有需要重读的段")
                return 0
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            for k, (bid, text) in enumerate(blocks, 1):
                name = f"{k:02d}-{bid.replace('@', '-')}.md"
                (out / name).write_text(text, encoding="utf-8")
                print(f"{name} {len(text)}")
        else:
            text = blind.pack(sections, doc.id, args.section, args.lang, reread=reread)
            print(text or "没有需要重读的段\n", end="")
        return 0

    def run(cfg, paper, args) -> int:
        doc = paper.doc(args.doc)
        if args.leads and args.level != 1:
            raise ValueError("--leads 只用于 --level 1")
        if args.action == "extract":
            print(sk.extract(sk.parse_doc(doc), doc.id, args.section, args.sentences), end="")
            return 0
        if args.action == "blind-pack":
            return run_blind_pack(doc, cfg, paper, args)
        path = sk.skeleton_path(doc, filename)
        if not path.is_file() and (args.action != "story" or args.ack):
            raise FileNotFoundError(f"没有骨架文件 {path}；先用 skeleton extract 生成")
        if args.action == "story":
            return run_story(path, args)
        if args.action == "refresh":
            if not args.para:
                raise ValueError("refresh 需要 --para ID")
            real = next((p for sec in sk.parse_doc(doc) for p in sec.paras if p.id == args.para), None)
            if real is None:
                raise KeyError(f"正文里没有段 {args.para}")
            print(sk.refresh(path, real, args.write), end="")
            return 0
        if args.action == "blind-compare":
            if not args.reader:
                raise ValueError("blind-compare 需要 --reader reader.json")
            reader = blind.merge([json.loads(Path(f).read_text(encoding="utf-8")) for f in args.reader])
            text = story.read(path.with_name("story.md"))
            res = blind.compare(sk.load(path), sk.parse_doc(doc, args.lang), reader, args.lang,
                                story_thesis=story.thesis(text) if text is not None else None)
            write_blind(blind_file(paper.state_dir(args.state_dir), doc.id, args.lang), res)
            print(blind.report(res), end="")
            return 0
        if args.action == "dismiss":
            if args.lang != "zh":
                raise ValueError("dismiss 只用于 check 的中文盲读警告")
            reason = (args.reason or "").strip()
            if not args.para or not reason:
                raise ValueError("dismiss 需要 --para 段编号[/后一句编号] 和非空的 --reason 理由")
            state = paper.state_dir(args.state_dir)
            report = read_blind(state, doc.id)
            if report is None:
                raise FileNotFoundError("没有中文盲读报告，先用 skeleton blind-compare 生成")
            blind.dismiss(report, sk.parse_doc(doc), args.para, reason)
            write_blind(blind_file(state, doc.id), report)
            print(f"{args.para} 误报：{reason}")
            return 0
        if args.action == "zoom":
            text = story.read(path.with_name("story.md")) if args.level == 0 else None
            merged = merges(doc) if args.level in (2, 3) else None
            print(zoom.zoom(sk.load(path), sk.parse_doc(doc), args.level, args.block, ends=args.ends,
                            story_text=text, leads=args.leads, merged=merged), end="")
            return 0
        if args.action == "trace":
            if not args.para:
                raise ValueError("trace 需要 --para ID")
            print(sk.trace(sk.load(path), sk.parse_doc(doc), args.para, merged=merges(doc)), end="")
            return 0
        if args.action == "show":
            print(sk.show(sk.load(path), args.view or "tree"), end="")
            return 0
        res = payload(doc, filename, paper.state_dir(args.state_dir), cfg.repo, paper.name)
        if args.json:
            print(json.dumps({"file": str(path), "issues": res["issues"]}, ensure_ascii=False, indent=1))
        else:
            counts = {lv: sum(i["level"] == lv for i in res["issues"]) for lv in sk.LEVELS}
            print(f"{path}：error {counts['error']}，warn {counts['warn']}，info {counts['info']}")
            for i in res["issues"]:
                where = "/".join(str(i[k]) for k in ("section", "para", "sentence", "home") if k in i)
                print(f"  [{i['level']}] {where} {i['message']}")
        return 1 if any(i["level"] == "error" for i in res["issues"]) else 0

    def routes(app, services) -> None:
        registry = services["registry"]

        @app.get("/api/papers/{pid}/skeleton")
        def skeleton(pid: str, doc: str | None = None) -> dict:
            return payload(registry.doc(pid, doc), filename, registry.state_dir(pid), registry.cfg.repo, registry.paper(pid).name)

        @app.get("/api/papers/{pid}/skeleton/blind")
        def skeleton_blind(pid: str, doc: str | None = None, lang: str = "zh") -> dict:
            return {"report": read_blind(registry.state_dir(pid), registry.doc(pid, doc).id, lang)}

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

    ctx.add_command("skeleton", add_parser, run)
    ctx.add_routes(routes)
    ctx.add_script("static/shell/apps/skeleton.js")
    ctx.add_style("static/skeleton.css")


SKELETON = Plugin(name="skeleton", version="1", summary="论证骨架：全文 → 节 → 段 → 句的主张与关系（命令行、接口、应用“骨架”与段头徽标）",
                  setup=setup, capabilities=("write:<稿件目录>/story.md", "write:骨架中的目标段或 story_zh（仅命令行）"))
