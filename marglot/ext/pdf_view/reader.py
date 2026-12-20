"""论文和文献 PDF 阅读 API 与本机 Agent 命令，共用同一套版本和请求处理。"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import threading
from functools import lru_cache

from fastapi import HTTPException

from ...config import PaperConfig
from ...objects import reference
from ...output import emit
from ...sidecar import VersionedRecords
from . import review
from .references import lookup, registered_keys

ROUTE = "/api/papers/{pid}/pdf/reference/evidence"
ANNOTATIONS = "/api/papers/{pid}/pdf/{lang}/annotations"
Lang = str  # 取自论文配置的 langs


def manuscript(paper, doc, lang):
    """仅从登记的论文文档选择构建文件。键含斜线，与旧文献键互斥。"""
    if not isinstance(paper, PaperConfig) or not doc or not lang:
        raise HTTPException(400, "需要已登记的论文文档与语言")
    try:
        dcfg = paper.doc(doc)
    except KeyError:
        dcfg = None
    if lang not in {x for d in paper.docs()[0] for x in d.langs()}:
        raise HTTPException(422, "论文没有这种语言")
    path = dcfg.pdf(lang) if dcfg is not None else None
    if path is None or not path.is_file():
        raise HTTPException(404, "没有这份 PDF（尚未构建？）")
    root = paper.dir.resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved.suffix.lower() != ".pdf":
        raise HTTPException(404, "无效的论文 PDF")
    key = "document/" + json.dumps(
        [doc, lang, path.relative_to(root).as_posix()], separators=(",", ":")
    )
    return resolved, key


def parser(sub, add_common):
    p = sub.add_parser(
        "pdf-evidence",
        help="PDF 阅读：查任务、读原文、标注、回复和回填摘要",
        description="tasks 读取论文与文献待办。show [--page N] 查旁注与原文。"
        "用 --lang en|zh --doc main 或 --bib KEY 选择 PDF，写入加 --fingerprint SHA256 --data JSON。",
        epilog="annotate 提供 original、可选 page/prefix/suffix。reply 提供 id 和 text、translation 或 verdict+reason，"
        "可加 suggestion 和 task。verdict 为 direct、partial、contradiction、background、pending。"
        "summary 提供 question、method、conclusion、limitations、relation 和原文 sources 数组，"
        "每项含 field、page、quote。详见 docs/pdf-evidence.md。",
    )
    add_common(p)
    p.add_argument("action", choices=("tasks", "show", "annotate", "reply", "summary"))
    p.add_argument("--paper", required=True)
    target = p.add_mutually_exclusive_group()
    target.add_argument(
        "--lang", help="论文构建 PDF 的语言（取自论文配置的 langs），与 --doc 配合使用"
    )
    target.add_argument("--bib", help="本地文献键，tasks 可省略以列全篇待办")
    p.add_argument("--doc", default="main")
    p.add_argument("--para", default="")
    p.add_argument("--claim", default="")
    p.add_argument(
        "--page", type=int, help="show 额外返回指定物理页的文字（从 1 开始）"
    )
    p.add_argument("--fingerprint", help="写入时必填，使用任务或 show 的原件 SHA-256")
    p.add_argument("--data", help="annotate、reply 或 summary 的 JSON 对象")


def records(state):
    return VersionedRecords(state / "pdf-evidence" / "reader.sqlite")


def setup(ctx, version):
    extract = ctx.service("pages", "pdf_text")
    locate = ctx.service("pages", "pdf_locate")

    metadata = OrderedDict()
    metadata_lock = threading.Lock()

    def remember(path, token, value):
        with metadata_lock:
            metadata[path, token] = value
            metadata.move_to_end((path, token))
            if len(metadata) > 512:
                metadata.popitem(last=False)
        return value

    @lru_cache(maxsize=4)
    def load(path, signature):
        data = path.read_bytes()
        return hashlib.sha256(data).hexdigest(), extract(data)

    def find(paper, bib):
        if not bib:
            raise ValueError("请选择 --lang 或提供文献键 bib")
        path = lookup(paper, bib, (fn for _, fn in ctx.providers("doc.reference_pdf")))
        if not path:
            raise HTTPException(404, "没有本地文献 PDF")
        return path

    def document(path):
        stat = path.stat()
        signature = (
            stat.st_dev,
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
        )
        fingerprint, pages = load(path, signature)
        latest = path.stat()
        if stat.st_ctime_ns != latest.st_ctime_ns or stat.st_ino != latest.st_ino:
            raise HTTPException(409, "PDF 已变化，请重新打开")
        token = version(path)
        if latest.st_ctime_ns != path.stat().st_ctime_ns:
            raise HTTPException(409, "PDF 已变化，请重新打开")
        if pages:
            remember(path, token, (fingerprint, len(pages)))
        return fingerprint, pages, token

    def read(
        paper,
        state,
        bib,
        doc,
        para,
        claim,
        data=None,
        agent=False,
        page=None,
        lang=None,
        personal_change=False,
    ):
        if lang:
            path, key = manuscript(paper, doc, lang)
            identity = dict(doc=doc, lang=lang)
        else:
            path, key = find(paper, bib), bib
            identity = dict(bib=bib)
        fingerprint, pages, token = document(path)
        if data is not None and data.get("fingerprint") != fingerprint:
            raise HTTPException(409, "PDF 版本已改变，请重新打开后再提交")
        warnings = []
        source = (
            {}
            if lang
            else review.projection(
                ctx.providers("doc.reference_excerpts"), paper, bib, warnings
            )
        )
        # 文献各版核实互相隔离。论文保留同一讨论串，每条物理坐标各自绑定生成时的 PDF。
        with records(state).edit(key, "build" if lang else fingerprint) as record:
            review.initialize(record, pages, reference=not lang)
            if personal_change:
                stamp = review.change_personal(record, data)
            elif data is not None:
                review.apply(
                    record,
                    source,
                    data,
                    bib=bib,
                    doc=doc,
                    para=para,
                    claim=claim,
                    pages=pages,
                    locate=locate,
                    agent=agent,
                    lang=lang,
                )
            result = review.present(
                record, source, pages, locate, doc, para, claim, fingerprint
            )
            if personal_change:
                if version(path) != token:
                    raise HTTPException(409, "PDF 版本已改变")
                if data["action"] == "delete":
                    result["_revision"] = stamp
            if page is not None:
                if not 1 <= page <= len(pages):
                    raise ValueError("这页没有可用的文字层")
                text = "\n".join(
                    " ".join(word[0] for word in run) for run in pages[page - 1].runs()
                )
                result.update(page=page, page_text=text)
        return dict(
            **identity,
            fingerprint=fingerprint,
            version=token,
            pages=len(pages),
            warnings=warnings,
            **result,
        )

    @lru_cache(maxsize=512)
    def page_metadata(path, token):
        # 链接和搜索回放只验证原件及物理页，不读取正文层。
        with metadata_lock:
            known = metadata.get((path, token))
        if known is not None:
            return known
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        count = ctx.service("pages", "pdf_pages")(path)
        if version(path) != token:
            raise ValueError("PDF 版本已变化")
        return remember(path, token, (digest.hexdigest(), count))

    def object_link(registry, link):
        paper = registry.paper(link["paper"])
        doc = registry.doc(paper.id, link["doc"])
        lang = link.get("lang")
        if lang is not None and lang not in doc.langs():
            raise ValueError("PDF 语言不合法")
        bib = link.get("bib")
        if bib:
            memo = getattr(registry, "memo", lambda _space, _key, read: read())
            path, key = (
                memo("reference-path", (paper.id, bib), lambda: find(paper, bib)),
                bib,
            )
        else:
            path, key = manuscript(paper, doc.id, lang)
        result = dict(link, paper=paper.id, doc=doc.id)
        if not any(k in link for k in ("page", "note", "claim", "fingerprint")):
            return result
        if "note" in link or "claim" in link:
            sha, pages, _ = document(path)
            count = len(pages) or ctx.service("pages", "pdf_pages")(path)
        else:
            sha, count = page_metadata(path, version(path))
        if link.get("fingerprint", sha) != sha:
            raise ValueError("PDF 版本已变化")
        if "page" in link:
            page = link["page"]
            if not page.isdecimal() or not 1 <= int(page) <= (count or 0):
                raise ValueError("页码不在 PDF 中")
        if "note" in link or "claim" in link:
            state = registry.state_dir(paper.id)
            record = next(
                (
                    r
                    for _, v, r in records(state).all(key)
                    if v == (sha if bib else "build")
                ),
                dict(tasks=[], added={}, edits={}),
            )
            sources = (
                review.projection(ctx.providers("doc.reference_excerpts"), paper, bib)
                if bib
                else {}
            )
            view = review.present(record, sources, pages, locate, doc.id, "", "", sha)
            matches = [
                i
                for i in view["items"]
                if ("note" not in link or i["id"] == link["note"])
                and (
                    "claim" not in link
                    or (i["claim"] == link["claim"] and i["doc"] == doc.id)
                )
            ]
            if not matches:
                raise ValueError("当前原件没有这条批注或摘录")
            if "note" in link:
                item = matches[0]
                if item["location"] in ("ambiguous", "missing"):
                    raise ValueError(
                        "原句有歧义，需重新定位"
                        if item["location"] == "ambiguous"
                        else "原句已无法定位"
                    )
                if link.get("page") and int(link["page"]) != item["page"]:
                    raise ValueError("指定页码和批注位置不一致")
        return result

    def details(registry, link):
        related = []
        if "claim" in link and "evidence" in registry.plugins.links:
            related.append(
                reference("evidence", {k: link[k] for k in ("paper", "doc", "claim")})
            )
        return dict(
            preview=f"{link.get('bib', link['doc'])} · {link.get('page', 'PDF')}",
            relations=related,
        )

    fields = ("lang", "page", "note", "fingerprint")
    ctx.add_link(
        "pdf",
        title="稿件 PDF",
        path=("paper", "doc"),
        query=fields,
        resolve=object_link,
        version_field="fingerprint",
        describe_object=details,
    )
    ctx.add_link(
        "ref",
        title="参考文献 PDF",
        path=("paper", "doc", "bib"),
        query=(*fields, "claim"),
        resolve=object_link,
        version_field="fingerprint",
        describe_object=details,
    )

    def contents(registry, pid):
        """汇总仅遍历已有记录，不能调用 read 初始化文献摘要或创建任务。"""
        paper = registry.paper(pid)
        if not isinstance(paper, PaperConfig):
            return
        for key, fp, record in records(registry.state_dir(pid)).all():
            try:
                if key.startswith("document/"):
                    did, lang, _ = json.loads(key.split("/", 1)[1])
                    path, active = manuscript(paper, did, lang)
                    if key != active:
                        continue
                    target = dict(doc=did, lang=lang)
                else:
                    path = find(paper, key)
                    target = dict(bib=key)
                sha, pages, _ = document(path)
            except (OSError, HTTPException, ValueError):
                continue  # 已撤销的构建或文献不暴露历史副本
            if "bib" in target and fp != sha:
                continue
            target["fingerprint"] = sha
            projected = (
                review.projection(ctx.providers("doc.reference_excerpts"), paper, key)
                if "bib" in target
                else {}
            )
            view = review.present(record, projected, pages, locate, "", "", "", sha)
            yield target, view

    def files(paper):
        for doc in paper.docs()[0]:
            for lang in doc.langs():
                try:
                    path, _ = manuscript(paper, doc.id, lang)
                except (ValueError, HTTPException, OSError, RuntimeError):
                    continue
                yield (
                    path,
                    "pdf",
                    dict(paper=paper.id, doc=doc.id),
                    dict(lang=lang),
                    f"{doc.name} · {lang}",
                )
        seen = set()
        for bib in dict.fromkeys(
            registered_keys(paper, ctx.providers("doc.reference_keys"))
        ):
            try:
                path = find(paper, bib)
            except Exception:
                continue
            if path not in seen:
                seen.add(path)
                yield path, "ref", dict(paper=paper.id, doc="main", bib=bib), {}, bib

    def page_rows(registry, pid, previous=()):
        paper = registry.paper(pid)
        if not isinstance(paper, PaperConfig):
            return
        cached = {}
        for row in previous:
            if row["type"] == "pdf-page":
                ref = row["ref"]
                key = (
                    ref["kind"],
                    json.dumps(ref["identity"], sort_keys=True),
                    ref["anchor"].get("lang"),
                )
                cached.setdefault(key, []).append(row)

        def file_rows(item):
            path, kind, identity, anchor, title = item
            try:
                token = version(path)
                old = cached.get(
                    (kind, json.dumps(identity, sort_keys=True), anchor.get("lang")), []
                )
                if old:
                    same_token = all(row.get("revision") == token for row in old)
                    sha = (
                        old[0]["ref"]["version"]["id"]
                        if same_token
                        else page_metadata(path, token)[0]
                    )
                    if all(row["ref"]["version"]["id"] == sha for row in old):
                        return [
                            dict(row, key=["page", row["ref"]], revision=token)
                            for row in old
                        ]
                sha, pages, _ = document(path)
                entries = []
                for number, page in enumerate(pages, 1):
                    text = "\n".join(
                        " ".join(word[0] for word in run) for run in page.runs()
                    ).strip()
                    if text:
                        ref = reference(
                            kind, identity, dict(anchor, page=str(number)), sha
                        )
                        entries.append(
                            dict(
                                key=["page", ref],
                                title=f"{title} · 第 {number} 页",
                                type="pdf-page",
                                text=text,
                                ref=ref,
                                revision=token,
                            )
                        )
                if version(path) != token:
                    return []
                return entries
            except Exception:
                return []

        # At most four local extractors; map preserves deterministic source order.
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="pdf-index") as pool:
            for entries in pool.map(file_rows, files(paper)):
                yield from entries

    def search(registry, pid):
        yield from incremental(registry, pid, ())

    def incremental(registry, pid, previous):
        yield from page_rows(registry, pid, previous)

        for target, view in contents(registry, pid):
            sha = target["fingerprint"]
            if "bib" in target:
                bib = target["bib"]
                ref = reference(
                    "ref", dict(paper=pid, doc="main", bib=bib), version=sha
                )
                summary = view.get("summary") or {}
                text = " ".join(v for v in summary.values() if isinstance(v, str))
                if text:
                    yield dict(
                        key=[bib, sha],
                        title=bib,
                        type="pdf-extract",
                        text=text,
                        ref=ref,
                    )
            for item in view["items"]:
                if item.get("location") in ("missing", "ambiguous"):
                    continue
                if "bib" in target:
                    ref = reference(
                        "ref",
                        dict(paper=pid, doc=item["doc"], bib=bib),
                        dict(note=item["id"]),
                        sha,
                    )
                else:
                    ref = reference(
                        "pdf",
                        dict(paper=pid, doc=target["doc"]),
                        dict(lang=target["lang"], note=item["id"]),
                        sha,
                    )
                fields = (
                    "original",
                    "translation",
                    "reason",
                    "notes",
                    "suggestion",
                    "statement",
                )
                text = " ".join(str(item[k]) for k in fields if item.get(k))
                if text:
                    yield dict(
                        key=[target, item["id"]],
                        title=item.get("original", "")[:100] or "PDF",
                        type="pdf-extract",
                        text=text,
                        ref=ref,
                    )

    search.incremental = incremental
    ctx.add_search_source("pdf", scan=search)

    def scan(registry, pid):
        for target, view in contents(registry, pid):
            sha = target["fingerprint"]
            key, did, lang = target.get("bib"), target.get("doc"), target.get("lang")
            by_item = {}
            for task in view["tasks"]:
                by_item.setdefault(task["item"], []).append(task)

            def ref(note=None, doc="main"):
                anchor = {"note": note} if note else {}
                if "bib" in target:
                    return reference(
                        "ref", dict(paper=pid, doc=doc, bib=key), anchor, sha
                    )
                return reference(
                    "pdf", dict(paper=pid, doc=did), dict(anchor, lang=lang)
                )

            if "" in by_item:
                yield dict(
                    id=None,
                    ref=ref(),
                    target=target,
                    closed=False,
                    tasks=by_item[""],
                    pending=any(t["status"] == "pending" for t in by_item[""]),
                )
            for item in view["items"]:
                location = {
                    k: item.get(k)
                    for k in (
                        "page",
                        "rects",
                        "original",
                        "claim",
                        "doc",
                        "para",
                        "location",
                    )
                }
                history = item["history"]
                content = next(
                    (
                        h["text"]
                        for h in history
                        if h["action"] == "create" and h["text"]
                    ),
                    "",
                )
                yield dict(
                    id=item["id"],
                    ref=ref(item["id"], item["doc"]),
                    target=target,
                    location=location,
                    text=content or item["notes"] or item["original"],
                    actions=item["actions"],
                    revision=item.get("revision"),
                    closed=item["closed"],
                    pending=item["pending"],
                    history=history,
                    kind=item["kind"],
                    tasks=by_item.get(item["id"], []),
                )

    def dispatch(registry, pid, action, key, target, data):
        lang, bib = target.get("lang"), target.get("bib")
        if bool(lang) == bool(bib) or not target.get("fingerprint"):
            raise ValueError("需要 PDF 指纹并指定语言或文献键")
        payload = dict(data, fingerprint=target["fingerprint"])
        return read(
            registry.paper(pid),
            registry.state_dir(pid),
            bib,
            target.get("doc", "main"),
            target.get("para", ""),
            target.get("claim", ""),
            payload,
            lang=lang,
            personal_change=action in ("edit", "delete", "restore"),
        )

    ctx.add_note_source(
        "pdf",
        actions=("create", "request", "question", "locate", "agree", "close", "reopen", "delete", "edit"),
        scan=scan,
        dispatch=dispatch,
    )

    def routes(app, services):
        registry = services["registry"]

        def process(pid, bib, doc, para, claim, data=None, lang=None):
            try:
                return read(
                    registry.paper(pid),
                    registry.state_dir(pid),
                    bib,
                    doc,
                    para,
                    claim,
                    data,
                    lang=lang,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            except OSError:
                raise HTTPException(409, "无法读取 PDF 或保存批注") from None

        @app.get(ANNOTATIONS)
        def annotations(pid: str, lang: Lang, doc: str = "main"):
            return process(pid, None, doc, "", "", lang=lang)

        @app.post(ANNOTATIONS)
        def annotate(pid: str, lang: Lang, data: dict, doc: str = "main"):
            return process(pid, None, doc, "", "", data, lang=lang)

        @app.get(ROUTE)
        def reader(
            pid: str, bib: str, doc: str = "main", para: str = "", claim: str = ""
        ):
            return process(pid, bib, doc, para, claim)

        @app.post(ROUTE)
        def change(
            pid: str,
            bib: str,
            data: dict,
            doc: str = "main",
            para: str = "",
            claim: str = "",
        ):
            return process(pid, bib, doc, para, claim, data)

    def tasks(paper, state, bib, doc, lang):
        pending = []
        current = {}
        visible = {}
        selected = manuscript(paper, doc, lang)[1] if lang else bib
        for key, fp, record in records(state).all(selected):
            todo = [
                task for task in record["tasks"] if review.active_task(record, task)
            ]
            if not todo:
                continue
            if key.startswith("document/"):
                if bib is not None:
                    continue
                did, language, _ = json.loads(key.split("/", 1)[1])
                try:
                    path, active = manuscript(paper, did, language)
                    if key == active:
                        sha = hashlib.sha256(path.read_bytes()).hexdigest()
                        pending.extend(
                            dict(doc=did, lang=language, fingerprint=sha, **task)
                            for task in todo
                        )
                except (OSError, HTTPException):
                    pass  # 已撤销的文档或构建文件不向 Agent 派发
                continue
            if key not in current:
                try:
                    current[key] = hashlib.sha256(
                        find(paper, key).read_bytes()
                    ).hexdigest()
                    visible[key] = review.projection(
                        ctx.providers("doc.reference_excerpts"), paper, key
                    )
                except (OSError, HTTPException):
                    current[key] = None
            if fp != current[key]:
                continue
            for task in todo:
                if (
                    task["item"]
                    and task["item"] not in visible[key]
                    and task["item"] not in record["added"]
                ):
                    continue
                pending.append(dict(bib=key, fingerprint=fp, **task))
        return {"tasks": pending}

    def run(cfg, paper, args):
        state = paper.state_dir(args.state_dir)
        try:
            if args.action == "tasks":
                result = tasks(paper, state, args.bib, args.doc, args.lang)
            else:
                data = None
                if args.action != "show":
                    data = json.loads(args.data or "null")
                    if not isinstance(data, dict) or not args.fingerprint:
                        raise ValueError("写入需要 --fingerprint 与 --data JSON 对象")
                    action = "create" if args.action == "annotate" else args.action
                    data.update(fingerprint=args.fingerprint, action=action)
                result = read(
                    paper,
                    state,
                    args.bib,
                    args.doc,
                    args.para,
                    args.claim,
                    data,
                    True,
                    args.page,
                    args.lang,
                )
        except HTTPException as exc:
            raise ValueError(exc.detail) from None
        hint = "用 --lang 或 --bib 缩小范围，或重定向到本机文件。写入后请用 show 核对，不要重复提交。"
        return emit(json.dumps(result, ensure_ascii=False) + "\n", hint=hint)

    ctx.add_command("pdf-evidence", parser, run, mcp=False)
    ctx.add_routes(routes)
