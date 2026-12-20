"""渲染位置 ↔ 数据主张。保存语义定位，页面偏移量只在读取时计算。"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

from ...langs import cells_of
from .data import Graph, decimal, digest
from .evidence import EvidenceError, _Flatten, content_hash, quote_key

NUMBER = re.compile(r"(?<![A-Za-z0-9_.])[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?%?")


class Numbers(_Flatten):
    """复用证据扁平化的数学与锚点规则，额外保留单元格和开发数位置。"""

    def __init__(self):
        super().__init__()
        self.tables = []
        self.marked = set()
        self.ignore = set()
        self.hidden = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "table":
            self.tables.append([])
        if tag == "tr":
            self.tables[-1].append([])
        if tag in ("td", "th"):
            self.tables[-1][-1].append((len(self.text), tag, a))
        if "devnum" in classes:
            self.marked.add(len(self.text))
        if set(classes) & {"cite", "xref", "cap-label"}:
            self.hidden[len(self.stack)] = len(self.text)
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        start = self.hidden.pop(len(self.stack), None)
        if start is not None:
            self.ignore.update(range(start, len(self.text)))


def positions(rows, doc, lang, para=None):
    """一个位置一项。分量从 1 计，手写行与 TD 行可以在同一表混排。"""
    for row in rows:
        if row.get("type") != "block" or row.get("deleted") or not cells_of(row).get(lang) or (para and row["id"] != para):
            continue
        src = cells_of(row)[lang]
        p = Numbers()
        p.feed(src.get("html", ""))
        p.close()
        base = {"doc": doc, "lang": lang, "para": row["id"]}
        spans = iter(p.cells)
        in_table = set()
        cell_no = 0
        for ti, table in enumerate(p.tables):
            headers = {}
            for ri, line in enumerate(table):
                col = 0
                row_name = ""
                for start, tag, attrs in line:
                    _, end = next(spans)
                    cell = p.text[start:end].strip()
                    if col == 0:
                        row_name = cell
                    in_table.update(range(start, end))
                    width = int(attrs.get("colspan", 1))
                    if tag == "th" or (ri == 0 and not NUMBER.search(cell)):
                        for i in range(col, col + width):
                            headers[i] = (headers.get(i, "") + " " + cell).strip()
                    if tag == "td":
                        loc = dict(base, table=ti, label=src.get("labels", []), row=row_name if col else "",
                                   column=headers.get(col, ""), col=col + 1)
                        if "data-td-row" in attrs:
                            loc.update(tdTable=attrs["data-td-table"], tdRow=attrs["data-td-row"])
                        for part, m in enumerate(NUMBER.finditer(cell), 1):
                            yield position(dict(loc, part=part), m, cell, cell_no, "td" if "tdRow" in loc else "table")
                    col += width
                    cell_no += 1
        for m in NUMBER.finditer(p.text):
            if m.start() in in_table or m.start() in p.ignore:
                continue
            start, end = max(0, m.start() - 22), m.end() + 22
            quote = p.text[start:end].strip()
            start = p.text.index(quote, start, end)
            loc = dict(base, context=quote_key(p.text[start:m.start()] + "□" + p.text[m.end():end]))
            kind = "devnum" if m.start() in p.marked or m.start() - 1 in p.marked else "text"
            yield position(loc, m, quote, None, kind, start)


def position(loc, match, quote, cell_no, kind, start=0):
    return {**loc, "id": "u" + digest(loc)[:24], "display": match[0], "quote": quote, "kind": kind,
            "cell": cell_no, "offset": match.start() - start}


def data_items(claim):
    return [item for item in claim.get("evidence", []) if item.get("kind") == "data" and "ref" in item]


def display(actual, use):
    """先核实原始值，再按登记的显示精度舍入。"""
    token = use["display"].replace("−", "-").replace(",", "")
    number = decimal(token.removesuffix("%"))
    value = decimal(actual) * decimal(use["scale"])
    if value.quantize(Decimal(1).scaleb(number.as_tuple().exponent), rounding=ROUND_HALF_UP) != number:
        raise EvidenceError(f"稿件 {token} 与复算 {value} 不符")


class Bindings:
    def __init__(self, store, rows, doc):
        self.graph = Graph(store)
        self.rows = rows or []
        self.doc = doc
        self.index = {}

    def scan(self, lang):
        if lang not in self.index:
            found = {}
            for pos in positions(self.rows, self.doc, lang):
                found[pos["id"]] = None if pos["id"] in found else pos
            self.index[lang] = found
        return self.index[lang]

    def locate(self, lang, key):
        pos = self.scan(lang).get(key)
        if not pos:
            raise EvidenceError(f"位置 {key} 已丢失或不唯一，请重新定位")
        return pos

    def bind(self, spec, lang, cid=None, old_hash=None):
        """一条主张对应一个数字或同一格的几个分量。"""
        existing = [c for c in self.graph.store.claims()[0] if not c.get("retracted")]
        taken = {u["id"] for c in existing if c["id"] != cid for item in data_items(c) for u in item["uses"]}
        if cid:
            prev = self.graph.store.claim(cid)
            if not data_items(prev) or content_hash(prev) != old_hash:
                raise EvidenceError("更新数据绑定需要当前主张的完整 --hash")
        items = []
        target = None
        for binding in spec["bindings"]:
            key = binding["position"]
            pos = self.locate(lang, key)
            if key in taken:
                raise EvidenceError(f"位置 {key} 已绑定")
            taken.add(key)
            here = pos["para"], pos["cell"] if pos["cell"] is not None else key
            if target and target != here:
                raise EvidenceError("一次只能绑定一个数字或同一单元格")
            target = here
            ref = binding["ref"]
            node = self.graph.node(ref)
            if node["kind"] != "value":
                raise EvidenceError("请绑定 value 节点")
            use = {k: v for k, v in pos.items() if k not in ("kind", "cell", "quote", "offset")}
            scale = binding.get("scale", "100" if pos["display"].endswith("%") and node["unit"] != "%" else "1")
            if decimal(scale) <= 0:
                raise EvidenceError("显示比例必须大于零")
            use.update(scale=str(scale), unit=node["unit"])
            items.append({"kind": "data", "ref": ref, "rev": self.graph.rev(ref), "uses": [use]})
        if not 1 <= len(items) <= 50:
            raise EvidenceError("一次需要 1 到 50 个绑定")
        claim = {"type": "data", "doc": self.doc, "anchor": {"para": pos["para"], "quote": {lang: pos["quote"]}},
                 "statement": spec.get("statement") or pos["quote"], "evidence": items}
        if cid:
            claim["id"] = cid
            if "created" in prev:
                claim["created"] = prev["created"]
        result = self.check(claim)
        if not result["ok"]:
            raise EvidenceError(result["reason"])
        return claim

    def check(self, claim):
        result = {"ok": True, "marks": [], "preview": False}
        for item in data_items(claim):
            key = item["ref"]
            checked = self.graph.check(key)
            if not checked["ok"]:
                return checked
            if checked["rev"] != item["rev"]:
                return {"ok": False, "reason": f"{key} 的来源版本已变"}
            result["preview"] |= checked["preview"]
            for use in item["uses"]:
                try:
                    pos = self.locate(use["lang"], use["id"])
                    if pos["para"] != claim["anchor"]["para"] or pos["display"] != use["display"]:
                        raise EvidenceError(f"位置或数字已变，原为 {use['display']}，现为 {pos['display']}")
                    if quote_key(claim["anchor"]["quote"].get(use["lang"], "")) != quote_key(pos["quote"]):
                        raise EvidenceError("对应的引文或单元格已变")
                    if checked.get("unit") != use["unit"]:
                        raise EvidenceError("单位已变")
                    display(checked["actual"], use)
                    result["marks"].append({k: pos[k] for k in ("lang", "cell", "quote", "offset", "display")})
                except (EvidenceError, ArithmeticError) as exc:
                    return {"ok": False, "unanchored": True, "reason": str(exc)}
        return result
