"""内部引用证据（kind="xref"）的索引、解析、机械检查与孤立标签反查。

复用已构建文档（built.doc）里的行、labels、heading anchor 与渲染 HTML，不另写 LaTeX 解析。
目标显示编号（如“补充材料表 S3”“第 IV-B 节”）按当前构建动态生成，不写入主张文件。
"""

from __future__ import annotations

import html
import re
from urllib.parse import parse_qs, urlsplit

from ...langs import cells_of
from ...model import SECTION_LEVELS

_CAP_LABEL = re.compile(r'<span\s+class="cap-label">([^<]+)</span>')
_ENV_LABEL = re.compile(r'<span\s+class="env-label">([^<]+)</span>')
_EQ_TAG = re.compile(r"\\tag\*?\{([^{}]+)\}")
_XREF_HREF = re.compile(r'href="([^"]*#L-(?:zh|en)-[^"]+)"')
_CAP_PREFIX = ((r"^(?:TABLE|Table)\s+", "表 "), (r"^(?:Fig\.|Figure)\s+", "图 "), (r"^Algorithm\s+", "算法 "))
_DEFAULT_DOC_NAMES = {"main": "正文", "supp": "补充材料"}
_SECTION_RANK = {lvl: i for i, lvl in enumerate(SECTION_LEVELS)}


def xref_items(claim: dict) -> list[tuple[int, dict]]:
    """返回主张里全部 kind="xref" 的证据项：[(1-based 序号, item), ...]。"""
    return [(n, item) for n, item in enumerate(claim.get("evidence") or [], 1) if item.get("kind") == "xref"]


def _heading_display(row: dict, side: dict) -> str:
    if num := (side.get("number") or "").strip():
        unit = {"chapter": "章", "part": "部分"}.get(row.get("level") or "", "节")
        return num if unit in num else f"第 {num} {unit}"
    return (side.get("text") or "").strip() or row.get("id") or row.get("key") or ""


def _block_display(row: dict, side: dict, label: str | None = None) -> str:
    frag = side.get("html") or ""
    if m := _CAP_LABEL.search(frag):
        text = html.unescape(m[1]).strip().rstrip(".")
        for pat, rep in _CAP_PREFIX:
            text = re.sub(pat, rep, text)
        return text
    if tags := _EQ_TAG.findall(html.unescape(frag)):
        labels = side.get("labels") or []
        idx = labels.index(label) if label and label in labels else 0
        return f"式 ({tags[idx] if idx < len(tags) else tags[0]})"
    if m := _ENV_LABEL.search(frag):
        return html.unescape(m[1]).strip().rstrip(". ")
    return f"段落 {row['id']}"


class DocIndex:
    """单个文档的 label/para → 目标索引，以及带 label 的节/表/图清单与节层级关系。"""

    def __init__(self, built_doc: dict):
        meta = built_doc.get("document") or {}
        self.doc_id = meta.get("id") or "main"
        self.doc_name = meta.get("name") or _DEFAULT_DOC_NAMES.get(self.doc_id, "")
        self.by_label: dict[str, dict] = {}
        self.by_para: dict[str, dict] = {}
        self.targets: list[dict] = []
        self.ancestors: dict[str, list[dict]] = {}
        self.nodes: dict[str, dict] = {}
        sec_stack: list[tuple[int, dict]] = []
        for row in built_doc.get("rows") or []:
            pref = None if row.get("deleted") else next((c for c in cells_of(row).values() if c), None)
            rtype = row.get("type")
            if not pref or rtype not in ("heading", "block"):
                continue
            para, is_head = row.get("id") or row.get("key"), rtype == "heading"
            kind = (row.get("level") or "section") if is_head else (row.get("kind") or "para")
            base = {"doc": self.doc_id, "doc_name": self.doc_name, "para": para, "label": None, "anchor": para,
                    "kind": kind, "display": _heading_display(row, pref) if is_head else _block_display(row, pref)}
            for pid in (para, row.get("key") if is_head else None):
                if pid:
                    self.by_para.setdefault(pid, base)
            added: list[dict] = []
            for lang, side in cells_of(row).items():
                if not side:
                    continue
                lbls = [side["anchor"]] if is_head and side.get("anchor") else ([] if is_head else (side.get("labels") or []))
                for lbl in lbls:
                    if lbl not in self.by_label:
                        disp = base["display"] if is_head else _block_display(row, next((c for c in cells_of(row).values() if c), None) or side, lbl)
                        self.by_label[lbl] = {**base, "label": lbl, "anchor": f"L-{lang}-{lbl}", "display": disp}
                        added.append(self.by_label[lbl])
            node = None
            if is_head and kind in _SECTION_RANK:
                rank = _SECTION_RANK[kind]
                while sec_stack and sec_stack[-1][0] >= rank:
                    sec_stack.pop()
                anc = [n for _, n in sec_stack]
                node = {"label": added[0]["label"] if added else None, "para": para, "children": []}
                if sec_stack:
                    sec_stack[-1][1]["children"].append(node)
                sec_stack.append((rank, node))
            elif not is_head and kind in ("table", "figure"):
                anc = [n for _, n in sec_stack]
            else:
                continue
            for entry in added:
                self.targets.append(entry)
                self.ancestors[entry["label"]] = anc
                if node is not None:
                    self.nodes[entry["label"]] = node


class XrefChecker:
    """按需载入目标文档并缓存索引，校验与解析主张里的 xref 证据项。"""

    def __init__(self, store, *, docs: dict[str, dict] | None = None):
        self.store = store
        self._docs = dict(docs or {})
        self._indexes: dict[str, DocIndex | None] = {}

    def index(self, doc_id: str) -> DocIndex | None:
        if doc_id not in self._indexes:
            built = self._docs.get(doc_id)
            if built is None and self.store is not None and self.store.read_doc is not None:
                built = self.store.read_doc(doc_id)
            self._indexes[doc_id] = DocIndex(built) if built is not None else None
        return self._indexes[doc_id]

    def resolve(self, item: dict, source_doc: str | None = None) -> dict:
        target_doc, label, para = item["doc"], item.get("label"), item.get("para")
        idx = self.index(target_doc)
        hit = None if idx is None else (idx.by_label.get(label) if label else idx.by_para.get(para))
        if hit is None:
            detail = (f"文档 {target_doc} 不存在" if idx is None
                      else f"{target_doc} 中没有{'标签 ' + label if label else '段落 ' + str(para)}")
            return {"ok": False, "doc": target_doc, "label": label, "para": para, "reason": f"引用目标不存在（{detail}）"}
        prefix = hit["doc_name"] if (hit["doc"] != "main" or (source_doc and source_doc != hit["doc"])) else ""
        return {**hit, "ok": True, "display": f"{prefix}{hit['display']}"}

    def check(self, claim: dict) -> dict:
        source_doc = claim.get("doc", "main")
        targets = {str(n): self.resolve(item, source_doc) for n, item in xref_items(claim)}
        reasons = [res["reason"] for res in targets.values() if not res["ok"]]
        return {"ok": not reasons, "targets": targets, "reason": "；".join(reasons)}


def referenced_labels(from_doc: dict, target_id: str) -> set[str]:
    """从 from_doc 的渲染结果里找出指向 target_id 的全部 \\ref 标签名。"""
    from_id = (from_doc.get("document") or {}).get("id") or "main"
    refs: set[str] = set()
    for row in from_doc.get("rows") or []:
        if not row.get("deleted"):
            for side in cells_of(row).values():
                for raw in _XREF_HREF.findall((side or {}).get("html") or ""):
                    parsed = urlsplit(html.unescape(raw))
                    doc = parse_qs(parsed.query).get("doc", ["main"])[0] if parsed.query else from_id
                    if doc == target_id:
                        refs.add(parsed.fragment.split("-", 2)[2])
    for stat in ((from_doc.get("stats") or {}).get("render") or {}).values():
        refs.update(stat.get("unresolved_refs") or ())
    return refs


def find_orphans(target_doc: dict, from_doc: dict, claims: list[dict]) -> dict:
    """反查 target_doc 中带 label 的节、表、图，按直接引用、父节覆盖、子节覆盖与真正孤立分类。"""
    idx = DocIndex(target_doc)
    target_id, from_id = idx.doc_id, (from_doc.get("document") or {}).get("id") or "main"
    by_ref = referenced_labels(from_doc, target_id)
    xref_labels, xref_paras = set(), set()
    for claim in claims:
        if not claim.get("retracted") and claim.get("doc", "main") == from_id:
            for _, item in xref_items(claim):
                if item.get("doc") == target_id:
                    (xref_labels if item.get("label") else xref_paras).add(item.get("label") or item.get("para"))

    def is_direct(lbl: str | None, para: str | None) -> bool:
        return bool((lbl and (lbl in by_ref or lbl in xref_labels)) or (para and para in xref_paras))

    def has_target(node: dict) -> bool:
        return bool(node["label"]) or any(has_target(c) for c in node["children"])

    def by_children(node: dict) -> bool:
        kids = [k for k in node["children"] if has_target(k)]
        return bool(kids) and all(is_direct(k["label"], k["para"]) or by_children(k) for k in kids)

    counts = {"ref": 0, "xref": 0, "both": 0}
    orphans, covered_parent, covered_children = [], [], []
    for target in idx.targets:
        has_ref = target["label"] in by_ref
        has_xref = (target["label"] in xref_labels) or (target["para"] in xref_paras)
        if has_ref or has_xref:
            counts["both" if has_ref and has_xref else "ref" if has_ref else "xref"] += 1
            continue
        rec = {k: target[k] for k in ("label", "kind", "display", "para")}
        parent = next((a for a in reversed(idx.ancestors.get(target["label"], ())) if is_direct(a["label"], a["para"])), None)
        if parent:
            covered_parent.append({**rec, "by": parent["label"] or parent["para"]})
        elif (node := idx.nodes.get(target["label"])) and by_children(node):
            covered_children.append(rec)
        else:
            orphans.append(rec)
    return {"doc": target_id, "from": from_id, "total": len(idx.targets), "referenced": counts,
            "orphan_count": len(orphans), "orphans": orphans,
            "covered_by_parent": covered_parent, "covered_by_children": covered_children}
