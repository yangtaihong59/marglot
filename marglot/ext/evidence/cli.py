"""命令行：evidence 子命令（统筹与各代理写入主张、AI 签名与机械检查）。

  review evidence list    --paper my-paper [--doc main] [--status unverified|stale|disputed|awaiting-author|verified|author-rejected|retracted|unanchored]
                          [--blind] [--unsigned-by MODEL] [--claim c1,c2] [--para p1,p2] [--limit N] [--offset M] [--json]
  review evidence show    --paper my-paper --doc main --claim c0007             # 单条原件、摘录与核验记录
  （输出写到终端或管道时最多 32 KiB，超出整份不输出并提示；直接重定向到普通文件 不限。AI 先看汇总，再按条下钻。）
  review evidence data-list --paper P [--doc supp] [--para ID] [--status unbound|bound|preview|stale]
  review evidence data-show --paper P --id ID [--used-by]
  review evidence data-put  --paper P --file node.json [--hash REV] [--write]
  review evidence data-bind --paper P --file bind.json [--claim C --hash HASH] [--write]
  review evidence data-check --paper P (--id ID | --claim C [--write])
  （数据动作始终限 32 KiB，列表每页最多 50 项。）
  review evidence para    --paper my-paper --para rel-02 [--lang zh]        # 段落的网页文字（anchor.quote 按它写）
  review evidence add     --paper my-paper --file claim.json [--hash 旧哈希] [--by 会话名]  # 带 id 即更新，须传当前哈希
  review evidence import  --paper my-paper --file claims.jsonl [--by 会话名]                # 全部校验后写入；带 id 即更新（条目写 hash）
  review evidence retract --paper my-paper --claim c0007 --hash <当前哈希> --reason "…" --by 会话名  # 软删除，保留历史
  review evidence sign    --paper my-paper --claim c0007 --hash <当前哈希> --model X --verdict support --reason "…" [--agent 会话名]
  review evidence sign    --paper my-paper --batch signs.json                  # [{"claim","hash","model","verdict","reason"}, …]
  review evidence check   --paper my-paper [--claim c0007] [--failed-only] [--write]          # 摘录对 PDF、图片 sha、内部引用、引文在段中；--write 记 tool 记录
  review evidence xref-orphans --paper my-paper --doc supp [--from main] [--json]             # 反查未被 \\ref 或 xref 证据指向的带 label 节/表/图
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
from contextlib import nullcontext
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ...output import OUTPUT_LIMIT, add_page_args, compact, continuation, emit, navigated, next_step, page, read_step
from ...plugins import McpAction
from .bindings import Bindings, data_items
from .data import Graph
from .evidence import (
    STATUS_NAMES,
    EvidenceError,
    EvidenceStore,
    content_hash,
    find_quote,
    has_tex_backslash,
    mechanical_checks,
    para_texts,
    payload,
    select_claims,
)
from .xref import find_orphans


def mcp_actions():
    """共享解析器按动作列出适用的 dest，参数类型、默认值与说明沿用 CLI。"""
    def action(signature, fields, help_text, example=None, required=()):
        return McpAction(signature, help_text, example or {},
                         fields=("paper", "evidence_repo", *fields.split()), required=required)

    return {
        "list": action("主张核验 list(paper) blind 隐藏结论",
                       "doc claim para status blind unsigned_by json limit offset",
                       "默认 main 段目录，para 或 claim 支持逗号列表，筛选取交集，选中后每页 20 条。"
                       "status 可选 " + "、".join(STATUS_NAMES) + "、unanchored。签名前取单条全文并复查完整 hash。",
                       {"json": True}),
        "show": action("show(paper,claim)", "doc claim blind",
                       "按编号读单条，doc 要与主张一致，补充材料显式传 supp。全文含原文、译文及记录，独立核验全程 blind。",
                       {"claim": "c0001", "doc": "main", "blind": True}, ("claim",)),
        "para": action("para(paper,para)", "doc para lang", "查看指定语言网页原文，供核对 anchor.quote。", required=("para",)),
        "add": action("add*(paper,file)", "doc file hash by",
                      "写单条 JSON 主张（带 id 即更新，须传当前 hash 或在 JSON 中写 hash），by 署名，回 ID 与完整 hash。",
                      {"file": "claim.json"}, ("file",)),
        "import": action("import*(paper,file)", "doc file hash by",
                         "批量 JSON 数组或 JSONL（带 id 即更新，条目须写当前 hash），按各自 doc 校验段落与引文后整批写入，by 署名。",
                         {"file": "claims.jsonl"}, ("file",)),
        "retract": action("retract*(paper,claim,hash,reason,by)", "claim hash reason by",
                          "软删除主张，保留文件与历史；list/check/网页默认隐藏，可用 status=retracted 查看。",
                          {"claim": "c0001", "hash": "0" * 64, "reason": "改由他条替代", "by": "agent"},
                          ("claim", "hash", "reason", "by")),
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
        "sources": action("sources(paper) write* 更新", "claim by write pdf_search",
                          "跨文档按引用键补齐来源，by 署名，pdf_search 可复制 PDF。预览单条只传 claim，省略 write 与 pdf_search。"),
        "refnote": action("refnote*(paper,op[,key,file])",
                          "op key status json file by force pdf_search",
                          "只读查询用 op=list，可按 status 或 key 筛选；非 list 需 key，append 需 file。默认 show，缺篇建模板。init 建模板，"
                          "start 开读，force 接手，append 追加 Markdown 文件，done 读完，by 署名。"
                          "建模板时 pdf_search 可复制 PDF。", {"op": "list", "json": True}),
        "data-list": action("data-list", "doc para lang status limit offset",
                            "先列段号和缺口，再按 para 查位置 ID。status 为 unbound/bound/preview/stale。"),
        "data-show": action("data-show(id)", "id used_by limit offset", "单项及直接上游，used_by 反查稿件位置。", required=("id",)),
        "data-put": action("data-put(file,write*)", "file hash write", "预检一项 JSON，write 写入，更新带旧 rev 作 hash。", required=("file",)),
        "data-bind": action("data-bind(file,write*)", "file doc lang claim hash by write",
                            "一个数字或一个复合格的 bindings 数组，每项含 position 和 ref。更新带 claim 和 hash。", required=("file",)),
        "data-check": action("data-check(id/claim)", "doc id claim write", "复核一个数据项或主张，记录结果需 claim 与 write。"),
        "migrate": action("migrate(paper) write* 追加", "write", "预览 v2 到 v3 的哈希映射，write 追加迁移记录。"),
        "xref-orphans": action("xref-orphans(paper,doc)", "doc from_doc json",
                               "反查目标文档带 label 节、表、图，分列真正孤立（orphans）、祖先节已指向（covered_by_parent）与全部子节已指向（covered_by_children）。",
                               {"doc": "supp", "json": True}, ("doc",)),
    }


def add_parser(sub, add_common) -> None:
    ev = sub.add_parser("evidence", help="结构化证据与双重核实：主张、AI 签名、机械检查、候选抽取",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ev.add_argument("action", choices=("list", "show", "para", "add", "import", "retract", "sign", "check", "crop", "extract",
                                        "sources", "refnote", "migrate", "xref-orphans",
                                        "data-list", "data-show", "data-put", "data-bind", "data-check"))
    add_common(ev)
    ev.add_argument("--paper", required=True)
    ev.add_argument("--doc", default=None, help="文档 id（默认 main）")
    ev.add_argument("--from", dest="from_doc", default="main", help="xref-orphans：来源文档 id（默认 main）")
    ev.add_argument("--evidence-repo", type=Path, default=None,
                    help="证据库所在的 papers checkout（默认同 --repo，即论文目录下的 evidence/）")
    ev.add_argument("--id", help="数据项 ID")
    ev.add_argument("--used-by", action="store_true", help="反查直接或间接引用此项的主张")
    ev.add_argument("--claim", default=None, help="主张 ID，list 可用逗号分隔多个")
    ev.add_argument("--para", default=None, help="段 ID，list 或 extract 可用逗号分隔多个")
    ev.add_argument("--lang", default="zh", help="语言代码（须是论文声明的语言之一）")
    ev.add_argument("--status", default=None, help="list 按主张状态筛选，refnote list 按 empty、reading、done 筛选")
    ev.add_argument("--blind", action="store_true", help="隐藏其他模型的结论与作者确认（独立交叉核验用）")
    ev.add_argument("--unsigned-by", default=None, help="只列出该模型尚未对当前内容签名的主张")
    ev.add_argument("--json", action="store_true")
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


def store_for(paper, args, cfg) -> EvidenceStore:
    base = (args.evidence_repo.resolve() / paper.name) if args.evidence_repo else paper.dir
    from ...document import build_doc

    docs: dict[str, dict | None] = {}

    def read_doc(doc_id: str) -> dict | None:
        if doc_id not in docs:
            try:
                docs[doc_id] = build_doc(cfg, paper, args.state_dir, doc=doc_id)[1].doc
            except KeyError:
                docs[doc_id] = None
        return docs[doc_id]

    return EvidenceStore(base, pdf_base=paper.dir, paper_id=paper.id,
                         read_rows=lambda doc: build_doc(cfg, paper, args.state_dir, doc=doc)[1].doc["rows"],
                         read_doc=read_doc)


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
        store = store_for(paper, args, cfg)
        if args.action.startswith("data-"):
            try:
                return do_data(paper, args, store)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                raise EvidenceError(str(exc)[:500]) from exc
        return ACTIONS[args.action](cfg, paper, args, store)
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


def step(args, action, **kwargs):
    repo = str(args.evidence_repo) if args.evidence_repo else None
    return read_step(args, "evidence", action, evidence_repo=repo, **kwargs)


def do_list(cfg, paper, args, store) -> int:
    doc = paper.doc(args.doc).id
    data = payload(store, rows_for(cfg, paper, args), doc, blind=args.blind,
                   include_retracted=(args.status == "retracted"))
    items = select_claims(data, store, status=args.status, claim=args.claim, para=args.para, unsigned_by=args.unsigned_by)
    matched = len(items)
    directory = not (args.para or args.claim)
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
        if directory:
            text = compact({**out, "paras": items, "nextSteps": steps})
        else:
            rows = ",\n".join(compact(summary(c)) for c in items)
            text = compact({**out, "nextSteps": steps})[:-1] + ',"claims":[\n' + rows + "\n]}"
        return emit(text + "\n", hint=hint)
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
    code = emit(navigated(text, steps, args), hint=hint)
    if code:
        return code
    if directory:
        print(f"{doc}，共 {total} 段，匹配 {matched} 条", file=sys.stderr)
    else:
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
    data = payload(store, rows_for(cfg, paper, args), doc, blind=args.blind, include_retracted=True)
    item = next(c for c in data["claims"] if c["id"] == claim["id"])
    text = json.dumps(item, ensure_ascii=False, indent=2)
    return emit(text + "\n", hint=f"摘要用 list --json --claim {claim['id']}。")


def do_para(cfg, paper, args, store) -> int:
    texts = para_texts(rows_for(cfg, paper, args))
    if args.para not in texts:
        raise EvidenceError(f"没有这个段落：{args.para}")
    return emit(texts[args.para].get(args.lang, "") + "\n", hint="可用 --para 选择较短的段落。")


def do_add(cfg, paper, args, store) -> int:
    if not args.file:
        raise EvidenceError("需要 --file")
    items = read_items(args.file)
    if args.action == "add" and len(items) != 1:
        raise EvidenceError("add 一次一条；多条用 import")
    texts_by_doc: dict[str, dict[str, dict[str, str]] | None] = {}

    def texts_of(doc_id: str) -> dict[str, dict[str, str]] | None:
        if doc_id not in texts_by_doc:
            built = store.read_doc(doc_id)
            texts_by_doc[doc_id] = para_texts(built["rows"]) if built is not None else None
        return texts_by_doc[doc_id]

    missing: list[str] = []
    cleaned: list[dict] = []
    expected_hashes: dict[str, str | None] = {}
    for raw in items:
        if not isinstance(raw, dict):
            raise EvidenceError("主张必须是 JSON 对象")
        claim = dict(raw)
        item_hash = claim.pop("hash", None)
        if claim.get("id"):
            if args.hash and item_hash and args.hash != item_hash:
                raise EvidenceError(f"{claim['id']}：--hash 与条目中的 hash 不一致")
            expected_hashes[claim["id"]] = item_hash or (args.hash if len(items) == 1 else None)
        anchor = claim.get("anchor")
        para = anchor.get("para") if isinstance(anchor, dict) else None
        if para:
            doc_id = claim.get("doc") or "main"
            texts = texts_of(doc_id)
            if texts is None or para not in texts:
                missing.append(f"段落 {para} 不在文档 {doc_id} 中")
        cleaned.append(claim)
    if missing:
        raise EvidenceError("；".join(missing))
    ids = store.save_claims(cleaned, by=args.by, expected_hashes=expected_hashes, require_hash=True)
    warnings: list[str] = []
    for cid, claim in zip(ids, cleaned):
        doc_id = claim.get("doc") or "main"
        para = claim["anchor"]["para"]
        para_map = (texts_of(doc_id) or {}).get(para, {})
        for lang, quote in (claim["anchor"].get("quote") or {}).items():
            if quote and not find_quote(para_map.get(lang, ""), quote):
                if has_tex_backslash(quote):
                    warnings.append(f"{cid} ({doc_id}/{para} {lang})：引文似为 TeX 源码，请按 `evidence para` 显示的文字写：{quote[:40]}…")
                else:
                    warnings.append(f"{cid} ({doc_id}/{para} {lang})：文字里找不到引文：{quote[:40]}…（用 evidence para 查看网页文字）")
    text = "".join(f"{cid}\t{content_hash(store.claim(cid))}\n" for cid in ids)
    if warnings:
        text += f"\n警告（{len(warnings)} 条）：\n" + "".join(f"- {w}\n" for w in warnings)
        for w in warnings:
            print(f"警告：{w}", file=sys.stderr)
    return emit(text, hint=f"已写入 {len(ids)} 条，请用 list --json --limit 20 分页核对。")


def do_retract(cfg, paper, args, store) -> int:
    if not (args.claim and args.hash and args.reason and args.by):
        raise EvidenceError("retract 需要 --claim --hash --reason --by")
    claim = store.retract(args.claim, args.hash, args.reason, args.by)
    ret = claim["retracted"]
    return emit(f"{claim['id']}\tretracted\t{ret['at']}\t{ret['by']}\t{ret['reason']}\n",
                hint=f"已撤回 {claim['id']}；可用 list --status retracted 查看。")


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
        claim = store.claim(args.claim)
        if claim.get("retracted"):
            raise EvidenceError(f"{claim['id']} 已撤回")
        claims = [claim]
        args.doc = claim.get("doc", "main")  # 按主张所在文档取段落文字
    else:
        claims = [c for c in store.claims()[0] if c.get("doc", "main") == doc and not c.get("retracted")]
    rows = rows_for(cfg, paper, args)
    texts = para_texts(rows)
    bindings = Bindings(store, rows, paper.doc(args.doc).id)
    records = []
    lines = []
    bad = 0
    for claim in claims:
        ok, notes = mechanical_checks(store, claim, texts)
        if data_items(claim):
            check = bindings.check(claim)
            ok &= check["ok"]
            notes.append(check.get("reason", "汇总复算一致"))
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
    return emit("".join(lines), code=1 if bad else 0,
                hint=f"{total}。{receipt} 查看结果用 check --failed-only 或 --claim，不加 --write。")


def do_migrate(cfg, paper, args, store) -> int:
    """v2 签名登记到 v3 哈希。只追加 kind=migration 记录，不改已有记录；不加 --write 只列出。"""
    plan = store.migrate(write=args.write)
    text = "".join(f"{rec['claim']}\tv2 {rec['from_hash'][:12]} → v3 {rec['hash'][:12]}\n" for rec in plan)
    result = f"{'已追加' if args.write else '将追加（加 --write 写入）'} {len(plan)} 条迁移记录"
    code = emit(text, hint=result + "。")
    if not code:
        print(result, file=sys.stderr)
    return code


def do_crop(cfg, paper, args, store) -> int:
    from .evidence import crop

    if not (args.pdf and args.page and args.out):
        raise EvidenceError("crop 需要 --pdf --page --out")
    bbox = [float(x) for x in args.bbox.split(",")] if args.bbox else None
    item = crop(store, args.pdf, args.page, bbox, args.dpi, args.out)
    return emit(json.dumps(item, ensure_ascii=False) + "\n", hint=f"已生成 {args.out}。")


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
    claims = [store.claim(args.claim)] if args.claim else [c for c in store.claims()[0] if not c.get("retracted")]
    changed = []
    detail = ""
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
        if args.claim:
            status = "缺 PDF：" + ",".join(missing) if missing else "PDF 齐"
            detail = f"{claim['id']}\t{','.join(keys)}\t{status}\n"
        if claim.get("sources") != sources:
            before = content_hash(claim)
            claim = dict(claim, sources=sources)
            assert content_hash(claim) == before  # sources 不进哈希：已有签名不失效
            changed.append(claim)
    if args.write and changed:
        store.save_claims(changed, by=args.by or "evidence sources")
    result = f"{'已更新' if args.write else '需更新（加 --write 写入）'} {len(changed)} 条"
    if args.claim:
        call = step(args, "show", claim=args.claim, doc=claims[0].get("doc", "main"))
        text = detail or f"{args.claim}\t无引用键\n"
    else:
        text = (f"有引用 {len(cited)} 条，缺 PDF {len(missing_ids)} 条\t{','.join(missing_ids)}\n"
                f"{result}\n")
        call = (step(args, "sources", claim=(missing_ids or cited)[0]) if cited
                else next_step("evidence", action="help", topic="sources"))
    text = navigated(text, [call], args)
    code = emit(text, hint=f"{result}，证据库 {store.root}。用 --claim 查看单条。")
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
        items, matched = dedupe_against(items, [c for c in store.claims()[0] if not c.get("retracted")])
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
    claims = [c for c in store.claims()[0] if not c.get("retracted")]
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
        if args.key:
            text = "".join(f"{r['bib']}\t{r['status']}\t{r['reader']}\t摘录 {r['excerpts']}\t{r['updated']}\n" for r in rows)
        else:
            by_status = {}
            for row in rows:
                by_status.setdefault(row["status"], []).append(row["bib"])
            groups = [{"status": k, "count": len(keys), "keys": keys} for k, keys in by_status.items()]
            text = "".join(f"{g['status']}\t{g['count']}\t{','.join(g['keys'])}\n" for g in groups)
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
        claims = [c for c in store.claims()[0] if not c.get("retracted")]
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
    return emit(text + "\n", hint=f"可直接读取 {path}。")


def do_xref_orphans(cfg, paper, args, store) -> int:
    """反查目标文档里带 label 的节、表、图，按直接引用、父节覆盖、子节覆盖与真正孤立分类输出。"""
    if not args.doc:
        raise EvidenceError("xref-orphans 需要 --doc")
    try:
        target_id = paper.doc(args.doc).id
        from_id = paper.doc(args.from_doc).id
    except KeyError as exc:
        raise EvidenceError(str(exc)) from None
    result = find_orphans(store.read_doc(target_id), store.read_doc(from_id), store.claims()[0])
    if args.json:
        return emit(compact(result) + "\n")

    def fmt(items: list[dict]) -> str:
        return "".join(f"{o['label']}\t{o['kind']}\t{o['display']}\t{o['para']}\n" for o in items)

    orphans, by_parent, by_children = result["orphans"], result["covered_by_parent"], result["covered_by_children"]
    if by_parent or by_children:
        blocks = [f"# {title}（{len(items)}）\n{fmt(items)}"
                  for title, items in (("孤立", orphans), ("祖先节已指向", by_parent), ("全部子节已指向", by_children)) if items]
        text = "\n".join(blocks)
    else:
        text = fmt(orphans)
    code = emit(text)
    if not code:
        extra = (f"，祖先节覆盖 {len(by_parent)} 个" if by_parent else "") + (f"，子节覆盖 {len(by_children)} 个" if by_children else "")
        print(f"{target_id}（来源 {from_id}）：共 {result['total']} 个带 label 的节/表/图，孤立 {result['orphan_count']} 个{extra}",
              file=sys.stderr)
    return code


ACTIONS = {"list": do_list, "show": do_show, "para": do_para, "add": do_add, "import": do_add, "retract": do_retract,
           "sign": do_sign, "check": do_check, "crop": do_crop, "extract": do_extract, "sources": do_sources,
           "refnote": do_refnote, "migrate": do_migrate, "xref-orphans": do_xref_orphans}


def do_data(paper, args, store):
    from .extract import data_index

    graph = Graph(store)
    steps = []
    code = 0

    def response(out):
        text = compact({**out, "nextSteps": steps}) + "\n"
        if len(text.encode()) > OUTPUT_LIMIT:
            raise EvidenceError("超过 32 KiB，请缩小范围或减少 --limit")
        return text

    def paged(items, **filters):
        if args.limit is not None and args.limit > 50:
            raise EvidenceError("每页最多 50 项")
        chunk = page(items, args)
        offset = args.offset + len(chunk)
        if chunk and offset < len(items):
            steps.append(step(args, args.action, offset=offset, limit=args.limit, **filters))
        return {"total": len(items), "offset": args.offset, "items": chunk}

    if args.action == "data-list":
        doc = paper.doc(args.doc).id
        bindings = Bindings(store, store.read_rows(doc), doc)
        entries = list(data_index(bindings, [c for c in store.claims()[0] if not c.get("retracted")], args.lang, args.para, args.status))
        filters = dict(doc=doc, lang=args.lang, status=args.status)
        if args.para:
            out = paged(entries, para=args.para, **filters)
            first = next((item for item in out["items"] if item.get("ref")), None)
            if first:
                steps.append(step(args, "data-show", id=first["ref"]))
        else:
            counts = {}
            for entry in entries:
                counts.setdefault(entry["para"], Counter())[entry["status"]] += 1
            out = paged([dict(para=k, **v) for k, v in counts.items()], **filters)
            if out["items"]:
                steps.append(step(args, "data-list", para=out["items"][0]["para"], **filters))
        out["counts"] = Counter(x["status"] for x in entries)
        out["blocking"] = len(entries) - out["counts"]["bound"]
    elif args.action == "data-show":
        node = graph.node(args.id)
        if args.used_by:
            out = paged(graph.used_by(args.id), id=args.id, used_by=True)
            if out["items"]:
                dest = out["items"][0]
                steps.append(step(args, "show", doc=dest["doc"], claim=dest["claim"], blind=True))
        else:
            out = {"node": node, "rev": graph.rev(args.id)}
            if node.get("inputs"):
                out["node"] = {k: v for k, v in node.items() if k != "inputs"}
                out["inputs"] = paged(node["inputs"], id=args.id)
                if out["inputs"]["items"]:
                    steps.append(step(args, "data-show", id=out["inputs"]["items"][0]["ref"]))
            elif node.get("producer"):
                steps.append(step(args, "data-show", id=node["producer"]))
            steps.append(step(args, "data-check", id=args.id))
    elif args.action in ("data-put", "data-bind"):
        if not args.file:
            raise EvidenceError("需要 --file")
        spec = json.loads(args.file.read_text(encoding="utf-8"))
        with store.locked() if args.write else nullcontext():
            if args.action == "data-put":
                out = graph.put(spec, args.hash, args.write)
                if args.write:
                    steps.append(step(args, "data-show", id=out["id"]))
            else:
                doc = paper.doc(args.doc).id
                bindings = Bindings(store, store.read_rows(doc), doc)
                claim = bindings.bind(spec, args.lang, args.claim, args.hash)
                out = {"written": args.write, "hash": content_hash(claim), "statement": claim["statement"],
                       "refs": [item["ref"] for item in data_items(claim)]}
                if args.write:
                    out["claim"], = store.save_locked([claim], args.by)
                    steps.append(step(args, "data-check", claim=out["claim"]))
    else:
        if args.claim:
            claim = store.claim(args.claim)
            items = data_items(claim)
            if not items or (args.id and not any(x["ref"] == args.id for x in items)):
                raise EvidenceError("该主张没有对应的数据绑定")
            doc = claim["doc"]
            bindings = Bindings(store, store.read_rows(doc), doc)
            out = bindings.check(claim)
            out.pop("marks", None)
            out.update(claim=args.claim, hash=content_hash(claim),
                       results=[{"id": i["ref"], **bindings.graph.check(i["ref"])} for i in items])
            steps.append(step(args, "show", doc=doc, claim=args.claim, blind=True))
            if args.write:
                response(out)
                store.append([{"claim": args.claim, "hash": out["hash"], "kind": "tool",
                               "tool": "marglot.data-check.v1", "verdict": "pass" if out["ok"] else "fail",
                               "reason": out.get("reason", "预览值，汇总复算一致，禁止发布" if out.get("preview") else "汇总复算与稿件一致"),
                               "results": out["results"]}])
        elif args.id and not args.write:
            out = {"id": args.id, **graph.check(args.id)}
            steps.append(step(args, "data-show", id=args.id, used_by=True))
        else:
            raise EvidenceError("需要 --id 或 --claim，--write 需要 --claim")
        code = 0 if out["ok"] else 1

    return emit(response(out), code=code)
