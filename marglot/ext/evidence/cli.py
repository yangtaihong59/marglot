"""命令行：evidence 子命令（统筹与各代理写入主张、AI 签名与机械检查）。

  review evidence list    --paper my-paper [--doc main] [--status unverified|stale|disputed|awaiting-author|verified|author-rejected|unanchored]
                          [--blind] [--unsigned-by MODEL] [--claim c1,c2] [--para p1,p2] [--limit N] [--offset M] [--json] [--full]
  review evidence show    --paper my-paper --doc main --claim c0007 [--full]             # 默认列证据位置，核原文加 --full
  （输出写到终端或管道时最多 32 KB，超出整份不输出并提示；重定向到文件或加 --full 不限。AI 先看汇总，再按条下钻。）
  review evidence para    --paper my-paper --para rel-02 [--lang zh]        # 段落的网页文字（anchor.quote 按它写）
  review evidence add     --paper my-paper --file claim.json [--by 会话名]
  review evidence import  --paper my-paper --file claims.jsonl [--by 会话名]  # 先全部校验再写
  review evidence sign    --paper my-paper --claim c0007 --hash <当前哈希> --model X --verdict support --reason "…" [--agent 会话名]
  review evidence sign    --paper my-paper --batch signs.json                  # [{"claim","hash","model","verdict","reason"}, …]
  review evidence check   --paper my-paper [--claim c0007] [--failed-only] [--write]          # 摘录对 PDF、图片 sha、引文在段中；--write 记 tool 记录
  review evidence migrate --paper my-paper [--write]                      # 哈希 v2→v3：列出（--write 才追加）migration 记录
  review evidence crop    --paper my-paper --pdf materials/…/x.pdf --page 3 [--bbox x,y,w,h] [--dpi 200] --out img/c0007-1.png
  review evidence extract --paper my-paper [--doc main] [--para rel-01,rel-02] [--lang zh]
  review evidence extract --paper my-paper --doc supp --per-cite [--pdf-search DIR …]  # 每个 \\cite 一条可 import 的主张
  review evidence sources --paper my-paper [--pdf-search DIR …] [--write]              # 按引用键补全/刷新 sources（不进哈希）
  review evidence refnote --paper my-paper --op list                                    # 共享文献笔记（paper-session/evidence/refnotes/）
  review evidence refnote --paper my-paper --key K --op show|init|start|append|done [--file part.md] [--by 会话名] [--force]
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ...output import add_page_args, compact, continuation, emit, navigated, next_step, page, read_step
from ...plugins import McpAction
from .evidence import STATUS_NAMES, EvidenceError, EvidenceStore, content_hash, mechanical_checks, para_texts, payload


def mcp_actions():
    """共享解析器按动作列出适用的 dest，参数类型、默认值与说明沿用 CLI。"""
    def action(signature, fields, help_text, example=None, required=()):
        return McpAction(signature, help_text, example or {},
                         fields=("paper", "evidence_repo", "full", *fields.split()), required=required)

    return {
        "list": action("主张核验 list(paper) blind 隐藏结论",
                       "doc claim para status blind unsigned_by json limit offset",
                       "默认 main 段目录，para 或 claim 支持逗号列表，筛选取交集，选中后每页 20 条。"
                       "status 可选 " + "、".join(STATUS_NAMES) + "、unanchored。签名前取单条全文并复查完整 hash。",
                       {"json": True}),
        "show": action("show(paper,claim)", "doc claim blind",
                       "按证据序号查位置，doc 要与主张一致，补充材料显式传 supp。全文含原文、译文及记录，独立核验全程 blind。",
                       {"claim": "c0001", "doc": "main", "blind": True}, ("claim",)),
        "para": action("para(paper,para)", "doc para lang", "查看指定语言网页原文，供核对 anchor.quote。", required=("para",)),
        "add": action("add*(paper,file)", "doc file by", "写单条 JSON 主张，by 署名，回 ID 与完整 hash。",
                      {"file": "claim.json"}, ("file",)),
        "import": action("import*(paper,file)", "doc file by", "批量 JSON 数组或 JSONL，全部校验后写入，by 署名。",
                         {"file": "claims.jsonl"}, ("file",)),
        "sign": action("sign*(paper,batch 或 claim,hash,model,verdict,reason)",
                       "claim hash model agent verdict reason batch",
                       "单条需 claim、当前完整 hash、model、verdict、reason，agent 可选。或用 batch JSON 数组，"
                       "每项字段同单条。追加 AI 签名，先核对原件并复查哈希，不能用 TSV 短哈希。",
                       {"batch": "signs.json"}),
        "check": action("check(paper) write* 追加", "doc claim failed_only write",
                        "机械核对 PDF 摘录、图片和引文。failed_only 只影响显示，write 仍追加所选范围全部记录。"),
        "crop": action("crop*(paper,pdf,page,out)", "pdf page out bbox dpi",
                       "pdf 相对论文目录，page 从 1 起按 PDF 文件页序。bbox 为左上原点的 x,y,w,h（PDF 点），"
                       "省略裁整页。out 为相对 paper-session/evidence/ 的 PNG 路径。",
                       {"pdf": "materials/x.pdf", "page": 3, "bbox": "0,0,200,100", "out": "img/part.png"},
                       ("pdf", "page", "out")),
        "extract": action("extract*(paper) 写候选", "doc para lang per_cite pdf_search",
                          "写候选文件。para 可逗号分隔，per_cite 按引文去重，配合 pdf_search 可复制 PDF。"),
        "sources": action("sources(paper) write* 更新，pdf_search* 可复制", "claim by write pdf_search",
                          "跨文档按引用键补齐来源，by 署名。预览单条只传 claim，省略 write 与 pdf_search。"),
        "refnote": action("refnote*(paper,非 list 需 key，append 需 file) show 缺篇建模板",
                          "op key status json file by force pdf_search",
                          "只读查询用 op=list，可按 status 或 key 筛选。默认 show，缺篇建模板。init 建模板，"
                          "start 开读，force 接手，append 追加 Markdown 文件，done 读完，by 署名。"
                          "建模板时 pdf_search 可复制 PDF。", {"op": "list", "json": True}),
        "migrate": action("migrate(paper) write* 追加", "write", "预览 v2 到 v3 的哈希映射，write 追加迁移记录。"),
    }


def add_parser(sub, add_common) -> None:
    ev = sub.add_parser("evidence", help="结构化证据与双重核实：主张、AI 签名、机械检查、候选抽取",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ev.add_argument("action", choices=("list", "show", "para", "add", "import", "sign", "check", "crop", "extract",
                                        "sources", "refnote", "migrate"))
    add_common(ev)
    ev.add_argument("--paper", required=True)
    ev.add_argument("--doc", default=None, help="文档 id（默认 main）")
    ev.add_argument("--evidence-repo", type=Path, default=None,
                    help="证据库所在的 papers checkout（默认同 --repo，即论文目录下的 evidence/）")
    ev.add_argument("--claim", default=None, help="主张 ID，list 可用逗号分隔多个")
    ev.add_argument("--para", default=None, help="段 ID，list 或 extract 可用逗号分隔多个")
    ev.add_argument("--lang", default="zh", choices=("zh", "en"))
    ev.add_argument("--status", default=None, help="list 按主张状态筛选，refnote list 按 empty、reading、done 筛选")
    ev.add_argument("--blind", action="store_true", help="隐藏其他模型的结论与作者确认（独立交叉核验用）")
    ev.add_argument("--unsigned-by", default=None, help="只列出该模型尚未对当前内容签名的主张")
    ev.add_argument("--json", action="store_true")
    ev.add_argument("--full", action="store_true",
                    help="list、show、sources、refnote list 输出完整数据；任何命令免 32 KB 输出上限")
    add_page_args(ev)
    ev.add_argument("--failed-only", action="store_true", help="check：只列出未通过的主张")
    ev.add_argument("--file", type=Path, default=None)
    ev.add_argument("--by", default="", help="写入者（模型或会话名）")
    ev.add_argument("--hash", default=None)
    ev.add_argument("--model", default=None)
    ev.add_argument("--agent", default=None)
    ev.add_argument("--verdict", default=None, choices=("support", "partial", "refute", "unknown"))
    ev.add_argument("--reason", default=None)
    ev.add_argument("--batch", type=Path, default=None)
    ev.add_argument("--write", action="store_true",
                    help="check：把结果追加为 tool 记录；migrate：追加迁移记录（不加只列出）")
    ev.add_argument("--pdf", default=None)
    ev.add_argument("--page", type=int, default=None)
    ev.add_argument("--bbox", default=None, help="x,y,w,h（PDF 点，原点左上）")
    ev.add_argument("--dpi", type=int, default=200)
    ev.add_argument("--out", default=None, help="crop：相对 paper-session/evidence/ 的输出路径")
    ev.add_argument("--per-cite", action="store_true",
                    help="extract：每个 \\cite 一条文献主张（可直接 import），附 sources，按已有主张去重")
    ev.add_argument("--key", default=None, help="refnote：bib 键")
    ev.add_argument("--op", default="show", choices=("show", "init", "start", "append", "done", "list"),
                    help="refnote：show 读（没有则建模板）/ init 建模板 / start 标记在读 / append 追加 --file / done 读完 / list")
    ev.add_argument("--force", action="store_true", help="refnote start：接手别人标记在读的笔记")
    ev.add_argument("--pdf-search", type=Path, action="append", default=[],
                    help="extract --per-cite / sources：manifest 没有本地 PDF 时，按题目在这些目录里找（可重复）；"
                         "找到的复制到 paper-session/evidence/pdfs/")


def store_for(paper, args) -> EvidenceStore:
    base = (args.evidence_repo.resolve() / paper.name) if args.evidence_repo else paper.dir
    return EvidenceStore(base, pdf_base=paper.dir)


def rows_for(cfg, paper, args) -> list[dict]:
    from ...document import build_doc

    _, built = build_doc(cfg, paper, args.state_dir, doc=args.doc)
    return built.doc["rows"]


def read_items(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("items") or data.get("claims") or data.get("signatures") or [data]
    return data


def run(cfg, paper, args) -> int:
    try:
        return ACTIONS[args.action](cfg, paper, args, store_for(paper, args))
    except EvidenceError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def summary(c: dict) -> dict:
    """list --json 的每条摘要：定位、状态、签名所需的哈希、各模型最新结论。"""
    ai = {m: r.get("verdict") for m, r in (c["check"].get("ai_latest") or {}).items()}
    statement = c.get("statement")
    if statement and len(statement) > 48:
        statement = statement[:48] + "…"
    return {"id": c["id"], "doc": c.get("doc", "main"), "type": c.get("type"), "para": c["anchor"]["para"],
            "status": c["check"]["status"], "unanchored": c["check"]["unanchored"], "hash": c["check"]["hash"],
            "statement": statement, "ai": ai}


def brief(c: dict) -> dict:
    """位置序号与 mechanical_checks 一致，从 1 开始。"""
    items = [{"index": i, **{k: e[k] for k in ("kind", "source", "file") if k in e}}
             for i, e in enumerate(c.get("evidence") or [], 1)]
    return {**summary(c), "evidence_count": len(items), "evidence": items}


def step(args, action, **kwargs):
    repo = str(args.evidence_repo) if args.evidence_repo else None
    return read_step(args, "evidence", action, evidence_repo=repo, **kwargs)


def do_list(cfg, paper, args, store) -> int:
    doc = paper.doc(args.doc).id
    data = payload(store, rows_for(cfg, paper, args), doc, blind=args.blind)
    items = data["claims"]
    if args.status == "unanchored":
        items = [c for c in items if c["check"]["unanchored"]]
    elif args.status:
        items = [c for c in items if c["check"]["status"] == args.status]
    if args.claim:
        items = [c for c in items if c["id"] in set(args.claim.split(","))]
    if args.para:
        items = [c for c in items if c["anchor"]["para"] in set(args.para.split(","))]
    if args.unsigned_by:
        records = store.attestations()
        items = [c for c in items if not any(r.get("claim") == c["id"] and r.get("kind") == "ai" and
                                             r.get("model") == args.unsigned_by and r.get("hash") in c["check"]["accepted"]
                                             for r in records)]
    matched = len(items)
    directory = not (args.para or args.claim or args.full)
    out = {"matched": matched, "counts": data["counts"], "errors": data["errors"]}
    if directory:
        counts = Counter(c["anchor"]["para"] for c in items)
        items = [{"para": k, "count": v} for k, v in counts.items()]
        out["doc"] = doc
    total = len(items)
    if not directory or args.limit is not None or args.offset:
        items = page(items, args)
        out["offset"] = args.offset
        if directory:
            out["para_count"] = total
    steps = []
    if not args.full:
        filters = dict(doc=doc, blind=args.blind or None, unsigned_by=args.unsigned_by, status=args.status, json=True)
        if not items:
            steps.append(next_step("evidence", action="help", topic="list"))
        elif directory:
            steps.append(step(args, "list", **filters, para=items[0]["para"]))
        else:
            steps.append(step(args, "show", doc=doc, claim=items[0]["id"], blind=args.blind or None))
        steps.extend(continuation(args, "evidence", items, total, **filters, claim=args.claim, para=args.para,
                                  evidence_repo=str(args.evidence_repo) if args.evidence_repo else None))
    hint = "用 --claim/--para/--status 筛选或用 --limit/--offset 分页。"
    if args.json:
        if args.full:
            text = json.dumps({"claims": items, "counts": data["counts"], "errors": data["errors"]},
                              ensure_ascii=False, indent=2)
        elif directory:
            text = compact({**out, "paras": items, "nextSteps": steps})
        else:
            rows = ",\n".join(compact(summary(c)) for c in items)
            text = compact({**out, "nextSteps": steps})[:-1] + ',"claims":[\n' + rows + "\n]}"
        return emit(text + "\n", full=args.full, hint=hint)
    if directory:
        text = "".join(f"{r['para']}\t{r['count']}\n" for r in items)
    else:
        lines = []
        for c in items:
            q = (c["anchor"]["quote"].get("zh") or c["anchor"]["quote"].get("en") or "")[:60]
            flag = " 失锚" if c["check"]["unanchored"] else ""
            lines.append(f"{c['id']}\t{c['check']['hash'][:12]}\t{c['type_name']}\t{c['anchor']['para']}\t"
                         f"{c['check']['status_name']}{flag}\t{q}\n")
        text = "".join(lines)
    code = emit(navigated(text, steps, args), full=args.full, hint=hint)
    if code:
        return code
    if directory:
        print(f"{doc}，共 {total} 段，匹配 {matched} 条", file=sys.stderr)
    elif not args.full or args.offset or args.limit is not None:
        end = args.offset + len(items)
        span = f"{args.offset + 1}–{end}" if items else "空页"
        print(f"{span}，共 {matched} 条", file=sys.stderr)
    for error in data["errors"]:
        print(f"警告：{error}", file=sys.stderr)
    if not args.blind:
        print("计数：" + "，".join(f"{data['statuses'].get(k, k)} {v}" for k, v in data["counts"].items()), file=sys.stderr)
    return 0


def do_show(cfg, paper, args, store) -> int:
    claim = store.claim(args.claim or "")
    doc = claim.get("doc", "main")
    data = payload(store, rows_for(cfg, paper, args), doc, blind=args.blind)
    item = next(c for c in data["claims"] if c["id"] == claim["id"])
    if args.full:
        text = json.dumps(item, ensure_ascii=False, indent=2)
    else:
        call = step(args, "show", doc=doc, claim=claim["id"], blind=args.blind or None, full=True)
        text = compact({**brief(item), "nextSteps": [call]})
    return emit(text + "\n", full=args.full, hint=f"摘要用 list --json --claim {claim['id']}。")


def do_para(cfg, paper, args, store) -> int:
    texts = para_texts(rows_for(cfg, paper, args))
    if args.para not in texts:
        raise EvidenceError(f"没有这个段落：{args.para}")
    return emit(texts[args.para].get(args.lang, "") + "\n", full=args.full, hint="可用 --para 选择较短的段落。")


def do_add(cfg, paper, args, store) -> int:
    if not args.file:
        raise EvidenceError("需要 --file")
    items = read_items(args.file)
    if args.action == "add" and len(items) != 1:
        raise EvidenceError("add 一次一条；多条用 import")
    texts = para_texts(rows_for(cfg, paper, args))
    for claim in items:
        para = (claim.get("anchor") or {}).get("para")
        for lang, quote in ((claim.get("anchor") or {}).get("quote") or {}).items():
            if quote and para in texts and not _in(texts[para].get(lang, ""), quote):
                print(f"警告：{para} 的 {lang} 文字里找不到引文：{quote[:40]}…（用 evidence para 查看网页文字）",
                      file=sys.stderr)
            elif para not in texts:
                print(f"警告：没有段落 {para}", file=sys.stderr)
    ids = store.save_claims(items, by=args.by)
    text = "".join(f"{cid}\t{content_hash(store.claim(cid))}\n" for cid in ids)
    return emit(text, full=args.full, hint=f"已写入 {len(ids)} 条，请用 list --json --limit 20 分页核对。")


def _in(text: str, quote: str) -> bool:
    from .evidence import find_quote

    return find_quote(text, quote)


def do_sign(cfg, paper, args, store) -> int:
    if args.batch:
        records = read_items(args.batch)
    else:
        if not (args.claim and args.hash and args.model and args.verdict and args.reason):
            raise EvidenceError("单条签名需要 --claim --hash --model --verdict --reason")
        records = [{"claim": args.claim, "hash": args.hash, "model": args.model, "verdict": args.verdict,
                    "reason": args.reason, "agent": args.agent}]
    for rec in records:
        rec["kind"] = "ai"
        rec.setdefault("agent", args.agent)
    done = store.append(records)
    print(f"已写入 {len(done)} 条签名")
    return 0


def do_check(cfg, paper, args, store) -> int:
    doc = paper.doc(args.doc).id
    if args.claim:
        claims = [store.claim(args.claim)]
        args.doc = claims[0].get("doc", "main")  # 按主张所在文档取段落文字
    else:
        claims = [c for c in store.claims()[0] if c.get("doc", "main") == doc]
    texts = para_texts(rows_for(cfg, paper, args))
    records = []
    lines = []
    bad = 0
    for claim in claims:
        ok, notes = mechanical_checks(store, claim, texts)
        bad += not ok
        reason = "；".join(notes)
        if not (ok and args.failed_only):
            lines.append(f"{claim['id']}\t{'通过' if ok else '未通过'}\t{reason}\n")
        records.append({"claim": claim["id"], "kind": "tool", "tool": "paper_review.evidence.check",
                        "verdict": "pass" if ok else "fail", "hash": content_hash(claim), "reason": reason})
    receipt = ""
    if args.write and records:
        store.append(records)
        receipt = f"已写入 {len(records)} 条机械检查记录"
        lines.append(receipt + "\n")
    total = f"共 {len(claims)} 条：通过 {len(claims) - bad}，未通过 {bad}"
    lines.append(total + "\n")
    return emit("".join(lines), code=1 if bad else 0, full=args.full,
                hint=f"{total}。{receipt} 查看结果用 check --failed-only 或 --claim，不加 --write。")


def do_migrate(cfg, paper, args, store) -> int:
    """v2 签名登记到 v3 哈希。只追加 kind=migration 记录，不改已有记录；不加 --write 只列出。"""
    plan = store.migrate(write=args.write)
    text = "".join(f"{rec['claim']}\tv2 {rec['from_hash'][:12]} → v3 {rec['hash'][:12]}\n" for rec in plan)
    result = f"{'已追加' if args.write else '将追加（加 --write 写入）'} {len(plan)} 条迁移记录"
    code = emit(text, full=args.full, hint=result + "。")
    if not code:
        print(result, file=sys.stderr)
    return code


def do_crop(cfg, paper, args, store) -> int:
    from .evidence import crop

    if not (args.pdf and args.page and args.out):
        raise EvidenceError("crop 需要 --pdf --page --out")
    bbox = [float(x) for x in args.bbox.split(",")] if args.bbox else None
    item = crop(store, args.pdf, args.page, bbox, args.dpi, args.out)
    return emit(json.dumps(item, ensure_ascii=False) + "\n", full=args.full, hint=f"已生成 {args.out}。")


# 读 .bib 条目的函数：插件 setup 时取 source-latex 的服务 parse_bib_entries 注入（插件之间不互相 import）。
PARSE_BIB = None


def references(paper, args, store):
    from .extract import References

    parse_bib_entries = PARSE_BIB

    root = paper.manuscript
    bibs = sorted(root.glob("*.bib")) + sorted((root / "zh").glob("*.bib"))
    return References(paper.dir, parse_bib_entries(bibs), paper.dir / "materials" / "references" / "manifest.json",
                      [p.resolve() for p in args.pdf_search], store.media / "pdfs")


def do_sources(cfg, paper, args, store) -> int:
    refs = references(paper, args, store)
    claims = [store.claim(args.claim)] if args.claim else store.claims()[0]
    changed = []
    lines = []
    cited, missing_ids = [], []
    for claim in claims:
        keys = (claim.get("anchor") or {}).get("cite") or []
        if not keys:
            continue
        cited.append(claim["id"])
        sources = refs.sources(keys)
        missing = [s["bib"] for s in sources if s.get("pdf_status") != "local"]
        if missing:
            missing_ids.append(claim["id"])
        status = "缺 PDF：" + ",".join(missing) if missing else "PDF 齐"
        lines.append(f"{claim['id']}\t{','.join(keys)}\t{status}\n")
        if claim.get("sources") != sources:
            before = content_hash(claim)
            claim = dict(claim, sources=sources)
            assert content_hash(claim) == before  # sources 不进哈希：已有签名不失效
            changed.append(claim)
    if args.write and changed:
        store.save_claims(changed, by=args.by or "evidence sources")
    result = f"{'已更新' if args.write else '需更新（加 --write 写入）'} {len(changed)} 条"
    text = "".join(lines)
    if not args.full:
        if args.claim:
            call = step(args, "show", claim=args.claim, doc=claims[0].get("doc", "main"), full=True)
            text = text or f"{args.claim}\t无引用键\n"
        else:
            text = (f"有引用 {len(cited)} 条，缺 PDF {len(missing_ids)} 条\t{','.join(missing_ids)}\n"
                    f"{result}\n")
            call = (step(args, "sources", claim=(missing_ids or cited)[0]) if cited
                    else next_step("evidence", action="help", topic="sources"))
        text = navigated(text, [call], args)
    code = emit(text, full=args.full, hint=f"{result}，证据库 {store.root}。用 --claim 查看单条。")
    if not code:
        print(result, file=sys.stderr)
    return code


def do_extract(cfg, paper, args, store) -> int:
    from .extract import cite_claims, dedupe_against, extract, write_candidates

    doc = paper.doc(args.doc)
    if args.per_cite:
        items = cite_claims(rows_for(cfg, paper, args), doc.id, args.lang, "en" if args.lang == "zh" else "zh")
        if args.para:
            items = [c for c in items if c["anchor"]["para"] in set(args.para.split(","))]
        total = len(items)
        items, matched = dedupe_against(items, store.claims()[0])
        refs = references(paper, args, store)
        for item in items:
            item["sources"] = refs.sources(item["anchor"]["cite"])
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = store.media / f"cites-{doc.id}-{stamp}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(path)
        print(f"{doc.id}：\\cite 命令 {total} 处，已有主张覆盖 {len(matched)}（" +
              "，".join(cid for cid, _ in matched) + f"），新主张 {len(items)}", file=sys.stderr)
        return 0
    claims = store.claims()[0]
    used = {q for c in claims for q in (c["anchor"].get("quote") or {}).values() if q}
    paras = set(args.para.split(",")) if args.para else None
    items = extract(rows_for(cfg, paper, args), args.lang, paper.manuscript / "numbers_ledger.md",
                    paper.dir / "materials" / "figure-scripts", used, paras, doc.id)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = write_candidates(items, store.media, stamp)
    counts: dict[str, int] = {}
    for item in items:
        counts[item["type"]] = counts.get(item["type"], 0) + 1
    print(path)
    print("候选：" + "，".join(f"{k} {v}" for k, v in counts.items()), file=sys.stderr)
    return 0


def do_refnote(cfg, paper, args, store) -> int:
    from .refnotes import RefNotes

    notes = RefNotes(store.media)
    if args.op == "list":
        rows = [r for r in notes.listing() if (not args.status or r["status"] == args.status)
                and (not args.key or r["bib"] == args.key)]
        if args.full or args.key:
            text = "".join(f"{r['bib']}\t{r['status']}\t{r['reader']}\t摘录 {r['excerpts']}\t{r['updated']}\n" for r in rows)
        else:
            by_status = {}
            for row in rows:
                by_status.setdefault(row["status"], []).append(row["bib"])
            groups = [{"status": k, "count": len(keys), "keys": keys} for k, keys in by_status.items()]
            text = "".join(f"{g['status']}\t{g['count']}\t{','.join(g['keys'])}\n" for g in groups)
        if args.full:
            if args.json:
                text = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
            return emit(text, full=True)
        call = (step(args, "refnote", op="list", key=rows[0]["bib"], status=args.status, json=True)
                if rows and not args.key else next_step("evidence", action="help", topic="refnote"))
        if args.json:
            out = {"notes": rows} if args.key else {"groups": groups}
            text = compact({**out, "nextSteps": [call]}) + "\n"
        else:
            text = navigated(text, [call], args)
        return emit(text, hint="用 --op list --key K 只查单篇元数据。")
    if not args.key:
        raise EvidenceError("refnote 需要 --key（list 除外）")
    if args.op in ("show", "init") and notes.read(args.key) is None:
        claims = store.claims()[0]
        ids = [c["id"] for c in claims if args.key in ((c.get("anchor") or {}).get("cite") or [])]
        source = next((s for c in claims for s in c.get("sources") or [] if s.get("bib") == args.key), None)
        if source is None:
            source = references(paper, args, store).source(args.key)
        notes.init(args.key, source, ids)
        print(f"已建模板：{notes.path(args.key)}", file=sys.stderr)
    elif args.op == "init":
        print(f"已存在：{notes.path(args.key)}", file=sys.stderr)
    if args.op == "start":
        notes.set_state(args.key, "reading", args.by, force=args.force)
    elif args.op == "done":
        notes.set_state(args.key, "done", args.by)
    elif args.op == "append":
        if not args.file:
            raise EvidenceError("append 需要 --file（一段 Markdown：若干“### p.N §节 定位”小节）")
        notes.append(args.key, args.file.read_text(encoding="utf-8"), args.by)
    path = notes.path(args.key)
    text = path.read_text(encoding="utf-8") if args.op == "show" else str(path)
    return emit(text + "\n", full=args.full, hint=f"可直接读取 {path}。")


ACTIONS = {"list": do_list, "show": do_show, "para": do_para, "add": do_add, "import": do_add, "sign": do_sign,
           "check": do_check, "crop": do_crop, "extract": do_extract, "sources": do_sources,
           "refnote": do_refnote, "migrate": do_migrate}
