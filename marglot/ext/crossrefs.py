"""交叉引用查询。按文档、语言和标签解析，每次查询读取当前稿件，不写回论文。"""

from __future__ import annotations

from collections import defaultdict
import re

from fastapi import HTTPException

from .. import output
from ..links import LinkCatalog
from ..objects import reference
from ..plugins import McpAction, Plugin

STATUSES = ["unused", "used", "unresolved", "ambiguous", "resolved"]
NAMES = {
    "figure": ("图", "Fig.", "Figure", "Figura"),
    "table": ("表", "Table", "Tabla"),
    "section": ("节", "Section", "Sección", "§"),
    "equation": ("式", "公式", "Eq.", "Equation", "Ecuación"),
}


def _aliases(row):
    number = row["number"]
    if not number:
        return []
    return [name + " " + number for name in NAMES.get(row["kind"], ())]


def _norm(value):
    return re.sub(
        r"[\s()（）]", "", value.casefold().replace("fig.", "fig").replace("eq.", "eq")
    )


def _link(pid, row):
    identity = dict(paper=pid, doc=row["doc"])
    if row["command"] == "label" and row.get("status") != "ambiguous":
        return reference(
            "label", dict(identity, label=row["label"]), dict(lang=row["lang"])
        )
    if row["para"]:
        return reference("paper", identity, dict(para=row["para"]))
    return None


def _index(paper, scan):
    docs = paper.docs()[0]
    targets = defaultdict(list)
    imports = defaultdict(set)
    definitions, occurrences, warnings = [], [], []
    paths = defaultdict(set)
    for doc in docs:
        for lang in doc.langs():
            path = doc.lang_dir(lang) / doc.build_dir / (doc.stem(lang) + ".aux")
            paths[path.resolve()].add((doc.id, lang))
    for doc in docs:
        for lang in doc.langs():
            scope = doc.id, lang
            try:
                rows, externals = scan(doc, lang, paper.render_settings())
            except (OSError, ValueError, RecursionError):
                warnings.append(
                    {"doc": doc.id, "lang": lang, "reason": "无法完整读取稿件"}
                )
                continue
            for prefix, name in externals:
                name = name if name.endswith(".aux") else name + ".aux"
                for root in (doc.lang_dir(lang), doc.root):
                    found = paths.get((root / name).resolve())
                    if found:
                        imports[scope].update((prefix, *other) for other in found)
                        break
            if doc.kind == "supplement" and ("main", lang) in paths.get(
                (doc.lang_dir(lang) / doc.build_dir / "main.aux").resolve(), ()
            ):
                imports[scope].add(("M-", "main", lang))
            for row in rows:
                if row["command"] == "label":
                    targets[(*scope, row["label"])].append(row)
                    definitions.append(row)
                else:
                    occurrences.append(row)
    incoming = defaultdict(list)
    ambiguous = set()
    for row in occurrences:
        scope = row["doc"], row["lang"]
        label = row["label"]
        keys = {(*scope, label)}
        for prefix, doc, lang in imports[scope]:
            if label.startswith(prefix):
                keys.add((doc, lang, label[len(prefix) :]))
        matches = [d for k in sorted(keys) for d in targets.get(k, ())]
        row["ref"] = _link(paper.id, row)
        row["status"] = (
            "resolved"
            if len(matches) == 1
            else "ambiguous"
            if matches
            else "unresolved"
        )
        if len(matches) > 1:
            ambiguous.update(map(id, matches))
        if len(matches) == 1:
            row["target"] = matches[0]
            incoming[id(matches[0])].append(row)
    for item in definitions:
        hits = incoming[id(item)]
        item["count"] = len(hits)
        item["paragraphs"] = len(
            {(r["doc"], r["lang"], r["para"]) for r in hits if r["para"]}
        )
        duplicate = len(targets[item["doc"], item["lang"], item["label"]]) > 1
        item["status"] = (
            "ambiguous"
            if duplicate or id(item) in ambiguous
            else "used"
            if hits
            else "unknown"
            if warnings
            else "unused"
        )
        item["ref"] = _link(paper.id, item)
    return definitions, occurrences, warnings


def query(
    paper,
    scan,
    *,
    doc=None,
    lang=None,
    key=None,
    para=None,
    status=None,
    limit=10,
    offset=0,
):
    if not 1 <= limit <= 30 or offset < 0:
        raise ValueError("limit 应为 1–30，offset 不能为负")
    if para and key:
        raise ValueError("请分别按段号或对象查询")
    if status and status not in STATUSES:
        raise ValueError("未知引用状态")
    definitions, occurrences, warnings = _index(paper, scan)

    def scoped(row):
        return (not doc or row["doc"] == doc) and (not lang or row["lang"] == lang)

    def summary(row):
        result = dict(row)
        result.pop("target", None)
        if row.get("ref"):
            ref = row["ref"]
            result["link"] = LinkCatalog().format(
                dict(kind=ref["kind"], **ref["identity"], **ref["anchor"])
            )[0]
        return result

    def edge(row):
        obj = summary(row)
        if "target" in row:
            obj["target"] = summary(row["target"])
        return obj

    key = (key or "").strip()
    defs = [d for d in definitions if scoped(d)]
    exact = [d for d in defs if d["label"] == key]
    if para:
        mode = "paragraph"
        rows = [d for d in defs if d["para"] == para]
        rows += [r for r in occurrences if scoped(r) and r["para"] == para]
    elif status in ("unresolved", "resolved"):
        mode = "references"
        rows = [r for r in occurrences if scoped(r) and (not key or r["label"] == key)]
    elif key and not exact and not status and (
        mentions := [r for r in occurrences if scoped(r) and r["label"] == key]
    ):
        mode = "references"
        rows = mentions
    elif exact and not status:
        mode = "incoming"
        selected = set(map(id, exact))
        rows = exact + [r for r in occurrences if id(r.get("target")) in selected]
    else:
        mode = "objects"
        rows = exact or [
            d
            for d in defs
            if not key
            or key.casefold() in (d["label"] + " " + d["title"]).casefold()
            or _norm(key) in {_norm(x) for x in _aliases(d)}
        ]
        if status == "ambiguous":
            rows += [
                r for r in occurrences if scoped(r) and (not key or r["label"] == key)
            ]
    if status:
        rows = [r for r in rows if r["status"] == status]
    items = []
    size = 0
    for row in rows[offset : offset + limit]:
        item = edge(row) if mode != "incoming" else summary(row)
        if mode == "incoming" and "target" in row:
            item["destination"] = {
                k: row["target"][k] for k in ("doc", "lang", "label")
            }
        length = len(output.compact(item).encode())
        if items and size + length > 26000:
            break
        size += length
        items.append(item)
    next_offset = offset + len(items)
    return dict(
        mode=mode,
        total=len(rows),
        items=items,
        warnings=warnings,
        next_offset=next_offset if next_offset < len(rows) else None,
    )


def add_parser(sub, common):
    parser = sub.add_parser("xref", help="查询图、表、章节和公式的引用与被引位置")
    common(parser)
    parser.add_argument("--paper", required=True)
    parser.add_argument("--doc", help="定义所在文档，按段查询时为来源文档")
    parser.add_argument("--lang", help="语言代码")
    selector = parser.add_mutually_exclusive_group()
    selector.add_argument(
        "--key",
        help="标签、标题或编号，如 fig:arch 或 图 3。精确标签返回定义和被引位置",
    )
    selector.add_argument("--para", help="段号，返回该段的定义、引用和引用目标")
    parser.add_argument("--status", choices=STATUSES)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--offset", type=int, default=0)


def setup(ctx):
    scan = ctx.service("source-latex", "scan_crossrefs")

    def run(cfg, paper, args):
        opts = {
            k: getattr(args, k)
            for k in ("doc", "lang", "key", "para", "status", "limit", "offset")
        }
        return output.emit(output.compact(query(paper, scan, **opts)) + "\n")

    def routes(app, services):
        @app.get("/api/papers/{pid}/crossrefs")
        def get(
            pid: str,
            doc: str = "",
            lang: str = "",
            key: str = "",
            para: str = "",
            status: str = "",
            limit: int = 10,
            offset: int = 0,
        ):
            paper = services["registry"].paper(pid)
            if getattr(paper, "is_briefs", False):
                raise HTTPException(404, "仅支持论文")
            try:
                return query(
                    paper,
                    scan,
                    doc=doc,
                    lang=lang,
                    key=key,
                    para=para,
                    status=status,
                    limit=limit,
                    offset=offset,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    def search(registry, pid):
        paper = registry.paper(pid)
        if getattr(paper, "is_briefs", False):
            return
        defs, _, _ = _index(paper, scan)
        for d in defs:
            if d["ref"]:
                yield dict(
                    key=[d["doc"], d["lang"], d["file"], d["line"], d["column"]],
                    type="label",
                    title=f"{d['label']} · {d['doc']} · {d['lang']} · 被引 {d['count']} 次",
                    text=" ".join([d["label"], d["title"], *_aliases(d)]),
                    ref=d["ref"],
                )

    ctx.add_command(
        "xref",
        add_parser,
        run,
        group="evidence",
        actions={
            "xref": McpAction(
                "引用/被引 xref(key|para)",
                "key 查标签、标题或编号，para 查段落。",
                {"key": "fig:arch"},
            )
        },
    )
    ctx.add_routes(routes)
    ctx.add_search_source("crossrefs", scan=search)
    ctx.add_script("static/shell/ext/crossrefs.js")
    ctx.add_style("static/crossrefs.css")


CROSSREFS = Plugin(
    name="crossrefs",
    display_name="双向引用",
    category="阅读与导航",
    version="1",
    setup=setup,
    default=False,
    requires=("source-latex",),
    summary="按标签、标题或编号查被引位置，按段落查引用目标。",
)
