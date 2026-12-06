"""命令行：evidence 子命令（统筹与各代理写入主张、AI 签名与机械检查）。

  review evidence list    --paper my-paper [--doc main] [--status unverified|stale|disputed|awaiting-author|verified|author-rejected|unanchored]
                          [--blind] [--unsigned-by MODEL] [--json]
  review evidence show    --paper my-paper --claim c0007 [--json]
  review evidence para    --paper my-paper --para rel-02 [--lang zh]        # 段落的网页文字（anchor.quote 按它写）
  review evidence add     --paper my-paper --file claim.json [--by 会话名]
  review evidence import  --paper my-paper --file claims.jsonl [--by 会话名]  # 先全部校验再写
  review evidence sign    --paper my-paper --claim c0007 --hash <当前哈希> --model X --verdict support --reason "…" [--agent 会话名]
  review evidence sign    --paper my-paper --batch signs.json                  # [{"claim","hash","model","verdict","reason"}, …]
  review evidence check   --paper my-paper [--claim c0007] [--write]          # 摘录对 PDF、图片 sha、引文在段中；--write 记 tool 记录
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
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .evidence import EvidenceError, EvidenceStore, content_hash, mechanical_checks, para_texts, payload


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
    ev.add_argument("--claim", default=None)
    ev.add_argument("--para", default=None)
    ev.add_argument("--lang", default="zh", choices=("zh", "en"))
    ev.add_argument("--status", default=None)
    ev.add_argument("--blind", action="store_true", help="隐藏其他模型的结论与作者确认（独立交叉核验用）")
    ev.add_argument("--unsigned-by", default=None, help="只列出该模型尚未对当前内容签名的主张")
    ev.add_argument("--json", action="store_true")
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
    store = store_for(paper, args)
    try:
        return ACTIONS[args.action](cfg, paper, args, store)
    except EvidenceError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


def do_list(cfg, paper, args, store) -> int:
    doc = paper.doc(args.doc).id
    data = payload(store, rows_for(cfg, paper, args), doc, blind=args.blind)
    items = data["claims"]
    if args.status == "unanchored":
        items = [c for c in items if c["check"]["unanchored"]]
    elif args.status:
        items = [c for c in items if c["check"]["status"] == args.status]
    if args.unsigned_by:
        records = store.attestations()
        items = [c for c in items if not any(r.get("claim") == c["id"] and r.get("kind") == "ai" and
                                             r.get("model") == args.unsigned_by and r.get("hash") in c["check"]["accepted"]
                                             for r in records)]
    if args.json:
        print(json.dumps({"claims": items, "counts": data["counts"], "errors": data["errors"]}, ensure_ascii=False,
                         indent=2))
        return 0
    for c in items:
        q = (c["anchor"]["quote"].get("zh") or c["anchor"]["quote"].get("en") or "")[:60]
        flag = " 失锚" if c["check"]["unanchored"] else ""
        print(f"{c['id']}\t{c['check']['hash'][:12]}\t{c['type_name']}\t{c['anchor']['para']}\t"
              f"{c['check']['status_name']}{flag}\t{q}")
    for error in data["errors"]:
        print(f"警告：{error}", file=sys.stderr)
    if not args.blind:
        print("计数：" + "，".join(f"{data['statuses'].get(k, k)} {v}" for k, v in data["counts"].items()), file=sys.stderr)
    return 0


def do_show(cfg, paper, args, store) -> int:
    claim = store.claim(args.claim or "")
    data = payload(store, rows_for(cfg, paper, args), claim.get("doc", "main"), blind=args.blind)
    item = next(c for c in data["claims"] if c["id"] == claim["id"])
    print(json.dumps(item, ensure_ascii=False, indent=2))
    return 0


def do_para(cfg, paper, args, store) -> int:
    texts = para_texts(rows_for(cfg, paper, args))
    if args.para not in texts:
        raise EvidenceError(f"没有这个段落：{args.para}")
    print(texts[args.para].get(args.lang, ""))
    return 0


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
    for cid in ids:
        print(f"{cid}\t{content_hash(store.claim(cid))}")
    return 0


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
    bad = 0
    for claim in claims:
        ok, notes = mechanical_checks(store, claim, texts)
        bad += not ok
        print(f"{claim['id']}\t{'通过' if ok else '未通过'}\t" + "；".join(notes))
        records.append({"claim": claim["id"], "kind": "tool", "tool": "paper_review.evidence.check",
                        "verdict": "pass" if ok else "fail", "hash": content_hash(claim), "reason": "；".join(notes)})
    if args.write and records:
        store.append(records)
        print(f"已写入 {len(records)} 条机械检查记录")
    return 1 if bad else 0


def do_migrate(cfg, paper, args, store) -> int:
    """v2 签名登记到 v3 哈希。只追加 kind=migration 记录，不改已有记录；不加 --write 只列出。"""
    plan = store.migrate(write=args.write)
    for rec in plan:
        print(f"{rec['claim']}\tv2 {rec['from_hash'][:12]} → v3 {rec['hash'][:12]}")
    print(f"{'已追加' if args.write else '将追加（加 --write 写入）'} {len(plan)} 条迁移记录", file=sys.stderr)
    return 0


def do_crop(cfg, paper, args, store) -> int:
    from .evidence import crop

    if not (args.pdf and args.page and args.out):
        raise EvidenceError("crop 需要 --pdf --page --out")
    bbox = [float(x) for x in args.bbox.split(",")] if args.bbox else None
    item = crop(store, args.pdf, args.page, bbox, args.dpi, args.out)
    print(json.dumps(item, ensure_ascii=False))
    return 0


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
    for claim in claims:
        keys = (claim.get("anchor") or {}).get("cite") or []
        if not keys:
            continue
        sources = refs.sources(keys)
        missing = [s["bib"] for s in sources if s.get("pdf_status") != "local"]
        print(f"{claim['id']}\t{','.join(keys)}\t" + ("缺 PDF：" + ",".join(missing) if missing else "PDF 齐"))
        if claim.get("sources") != sources:
            before = content_hash(claim)
            claim = dict(claim, sources=sources)
            assert content_hash(claim) == before  # sources 不进哈希：已有签名不失效
            changed.append(claim)
    if args.write and changed:
        store.save_claims(changed, by=args.by or "evidence sources")
    print(f"{'已更新' if args.write else '需更新（加 --write 写入）'} {len(changed)} 条", file=sys.stderr)
    return 0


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
        rows = notes.listing()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        for r in rows if not args.json else []:
            print(f"{r['bib']}\t{r['status']}\t{r['reader']}\t摘录 {r['excerpts']}\t{r['updated']}")
        return 0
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
    print(notes.path(args.key) if args.op != "show" else notes.path(args.key).read_text(encoding="utf-8"))
    return 0


ACTIONS = {"list": do_list, "show": do_show, "para": do_para, "add": do_add, "import": do_add, "sign": do_sign,
           "check": do_check, "crop": do_crop, "extract": do_extract, "sources": do_sources,
           "refnote": do_refnote, "migrate": do_migrate}
