"""段落对比：把渲染 IR 切成记号（中文逐字、英文逐词，数学式整体为一个记号），再做序列差分。

每个记号带着所在的行内样式（粗体、\\devnum 高亮等）生成 HTML，因此对比视图仍可读；
样式也进入记号键，单纯加粗/去粗也会显示为改动。

表格整张作为一个记号（``TableToken``），留着行与单元格的结构：对比时仍按表格显示，
先对齐行、再对齐单元格，改动的单元格内做逐字/逐词差分，整行或整格增删用底色标出。
"""

from __future__ import annotations

import difflib
import html
import re
from dataclasses import dataclass

from .render import Math, Node, to_html

ZH_TOKEN = re.compile(r"[A-Za-z0-9_]+(?:[.'’-][A-Za-z0-9_]+)*|\s+|.", re.S)
EN_TOKEN = re.compile(r"[A-Za-z0-9_À-ɏ]+(?:[.'’-][A-Za-z0-9_À-ɏ]+)*|\s+|.", re.S)
KEEP_TAGS = {"strong", "em", "code", "sup", "sub", "u", "b"}
KEEP_CLASSES = {"devnum", "todo", "revadd", "revdel", "sc", "cite", "xref", "unk", "fn", "cap-label", "parstart"}
SKIP_CLASSES = {"anchor"}
# 胶囊样式的元素整体作为一个记号，否则逐词拆开后每个词都会画成一个胶囊。
ATOMIC_CLASSES = {"todo", "unk", "cite"}


Token = tuple[str, str]
TABLE_KEY = "\x00TBL"  # 对齐段落时所有表格用同一个键，键不同的两张表再做表内对比


@dataclass
class TableCell:
    tag: str  # th / td
    attrs: dict
    tokens: list
    html: str  # 原样渲染（单元格未改动时用）

    @property
    def key(self) -> str:
        span = f"{self.tag}:{self.attrs.get('colspan', '')}:{self.attrs.get('rowspan', '')}:"
        return span + "\x1f".join(keys(self.tokens))


@dataclass
class TableRow:
    section: str  # thead / tbody
    attrs: dict
    cells: list

    @property
    def key(self) -> str:
        return "\x1e".join(c.key for c in self.cells)


class TableToken(tuple):
    """整张表这一个记号：(键, 原样 HTML)，另带表格属性与行。键含全部单元格的键，改任何一格都算改动。"""

    def __new__(cls, style: str, attrs: dict, rows: list, html_text: str):
        token = super().__new__(cls, (style + "TBL:" + "\x1d".join(r.key for r in rows), html_text))
        token.style = style
        token.attrs = attrs
        token.rows = rows
        return token


class ImgToken(tuple):
    """一张图这一个记号：(键, 占位 HTML)，另带图本身的 HTML。图没改时对比里照常显示图，删去或新增时只显示占位。"""

    def __new__(cls, key: str, placeholder: str, figure: str):
        token = super().__new__(cls, (key, placeholder))
        token.figure = figure
        return token


def pack_tokens(items: list) -> list:
    """JSON 会丢掉 tuple 子类的附加字段，显式保存图、表（含嵌套表格）。"""
    out = []
    for token in items:
        if isinstance(token, TableToken):
            rows = [[row.section, row.attrs, [[c.tag, c.attrs, pack_tokens(c.tokens), c.html] for c in row.cells]]
                    for row in token.rows]
            out.append([token.style, token.attrs, rows, token[1]])
        elif isinstance(token, ImgToken):
            out.append([*token, token.figure])
        else:
            out.append(token)
    return out


def unpack_tokens(items: list) -> list:
    out = []
    for fields in items:
        if len(fields) == 2:
            out.append(tuple(fields))
        elif len(fields) == 3:
            out.append(ImgToken(*fields))
        else:
            style, attrs, data, body = fields
            rows = [TableRow(section, props, [TableCell(tag, a, unpack_tokens(t), h) for tag, a, t, h in cells])
                    for section, props, cells in data]
            out.append(TableToken(style, attrs, rows, body))
    return out


def tokens(nodes: list, lang: str, trim: bool = True) -> list[Token]:
    """trim：去掉首尾的段落分隔与空白（单元格不去，保留 \\quad 之类的缩进）。"""
    out: list[Token] = []
    pattern = ZH_TOKEN if lang == "zh" else EN_TOKEN

    def emit_text(text: str, opens: list[str], closes: list[str], style: str) -> None:
        for match in pattern.finditer(text):
            piece = match[0]
            key = " " if piece.isspace() else piece
            # 普通空白折成一个空格；\\quad 等排版空白（全角空格等）原样保留，缩进才不会丢。
            body = " " if set(piece) <= set(" \t\r\n") else html.escape(piece, quote=False)
            out.append((style + key, "".join(opens) + body + "".join(reversed(closes))))

    def walk(items: list, opens: list[str], closes: list[str], style: str) -> None:
        for node in items:
            if isinstance(node, str):
                emit_text(node, opens, closes, style)
            elif isinstance(node, Math):
                out.append((style + ("D:" if node.display else "M:") + node.tex,
                            "".join(opens) + to_html([node]) + "".join(reversed(closes))))
            elif isinstance(node, Node):
                classes = set(node.attrs.get("class", "").split())
                if classes & SKIP_CLASSES:
                    continue
                if classes & ATOMIC_CLASSES:
                    from .render import visible_text

                    key = "A:" + ".".join(sorted(classes)) + ":" + visible_text([node])
                    out.append((style + key, "".join(opens) + to_html([node]) + "".join(reversed(closes))))
                    continue
                tag = node.tag
                if tag == "img" or classes & {"fig-img", "missing-fig"}:
                    # 以 LaTeX 中写的图文件名为键（URL 带版本号，不能参与比较）；位图 <img>、PDF 占位 span 与缺图占位
                    # 三种渲染只是显示方式不同，同一个文件必须得到同一个键，否则只改图注也会显示成删图加图。
                    label = "[图]" if lang == "zh" else "[Figure]"
                    name = node.attrs.get("alt") or node.attrs.get("aria-label") or node.attrs.get("data-img", "")
                    placeholder = f'<span class="dimg">{label} {html.escape(name)}</span>'
                    figure = placeholder if "missing-fig" in classes else to_html([node])
                    out.append(ImgToken("IMG:" + name, placeholder, figure))
                    continue
                if tag == "br":
                    out.append(("\n", "<br>"))
                    continue
                if tag == "table":
                    out.append(table_token(node, style, lang))
                    continue
                if tag in ("p", "div", "figure", "ol", "ul", "pre", "h1", "details"):
                    walk(node.children, opens, closes, style)
                    if tag in ("p", "div", "h1", "pre"):
                        out.append(("¶", '<span class="dsep"></span>'))
                    continue
                if tag == "summary":
                    walk(node.children, opens, closes, style)
                    continue
                if tag == "li":
                    out.append(("•", '<span class="dbullet">• </span>'))
                    walk(node.children, opens, closes, style)
                    out.append(("¶", '<span class="dsep"></span>'))
                    continue
                keep = tag in KEEP_TAGS or bool(classes & KEEP_CLASSES)
                if keep:
                    attrs = {k: v for k, v in node.attrs.items() if k in ("class", "data-cite", "data-cites", "title", "href", "style")}
                    attr_text = "".join(f' {k}="{html.escape(str(v), quote=True)}"' for k, v in attrs.items())
                    walk(node.children, opens + [f"<{tag}{attr_text}>"], closes + [f"</{tag}>"],
                         style + f"<{tag}.{'.'.join(sorted(classes))}>")
                else:
                    walk(node.children, opens, closes, style)

    walk(nodes, [], [], "")
    if not trim:
        return out
    # 去掉首尾的段落分隔与空白记号。
    while out and out[-1][0] in ("¶", " ", "\n"):
        out.pop()
    while out and out[0][0] in ("¶", " ", "\n"):
        out.pop(0)
    return out


def table_token(node: Node, style: str, lang: str) -> TableToken:
    rows = []
    for part in node.children:
        if not isinstance(part, Node):
            continue
        section, trs = (part.tag, part.children) if part.tag in ("thead", "tbody") else ("tbody", [part])
        for tr in trs:
            if isinstance(tr, Node) and tr.tag == "tr":
                cells = [TableCell(c.tag, dict(c.attrs), tokens(c.children, lang, trim=False), to_html(c.children))
                         for c in tr.children if isinstance(c, Node)]
                rows.append(TableRow(section, dict(tr.attrs), cells))
    return TableToken(style, dict(node.attrs), rows, '<div class="table-wrap">' + to_html([node]) + "</div>")


def keys(toks: list[Token]) -> list[str]:
    return [k for k, _ in toks]


def _small(op: tuple, old: list[Token], lang: str) -> bool:
    _, i1, i2, _, _ = op
    span = old[i1:i2]
    if lang == "zh":
        return len(span) <= 2 and all(len(k) <= 2 or k.isspace() for k, _ in span)
    return len(span) <= 1 and all(not re.search(r"[A-Za-z0-9]", k) for k, _ in span)


def align_keys(toks: list[Token]) -> list[str]:
    return [TABLE_KEY if isinstance(t, TableToken) else t[0] for t in toks]


def diff_html(old: list[Token], new: list[Token], lang: str) -> str:
    a, b = align_keys(old), align_keys(new)
    if len(a) * len(b) > 40_000_000:
        # 极长段落：退化为整体替换，避免平方复杂度。
        ops = [("replace", 0, len(a), 0, len(b))]
    else:
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    # 合并被很短的相等片段隔开的改动，减少逐字对比的碎片。
    changed = True
    while changed:
        changed = False
        merged: list[tuple] = []
        i = 0
        while i < len(ops):
            op = ops[i]
            if (
                op[0] == "equal"
                and merged
                and merged[-1][0] != "equal"
                and i + 1 < len(ops)
                and ops[i + 1][0] != "equal"
                and _small(op, old, lang)
            ):
                prev, nxt = merged.pop(), ops[i + 1]
                merged.append(("replace", prev[1], nxt[2], prev[3], nxt[4]))
                i += 2
                changed = True
                continue
            merged.append(op)
            i += 1
        ops = merged
    out = []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            for o, n in zip(old[i1:i2], new[j1:j2]):
                if isinstance(n, TableToken) and o[0] != n[0]:
                    out.append(table_diff(o, n, lang))
                else:
                    out.append(n.figure if isinstance(n, ImgToken) else n[1])
            continue
        out.append(wrapped(old[i1:i2], "del"))
        out.append(wrapped(new[j1:j2], "ins"))
    return "".join(out)


def wrapped(toks: list[Token], tag: str) -> str:
    """一串整体删去或新增的记号：文字包进 <del>/<ins>，表格整张按表格显示、每格标成删去或新增。"""
    out, run = [], []

    def flush() -> None:
        if run:
            out.append(f'<{tag} class="d">' + "".join(run) + f"</{tag}>")
            run.clear()

    for token in toks:
        if token[0] == "¶":  # 段落分隔是块级元素，放在 <ins>/<del> 外面
            flush()
            out.append(token[1])
        elif isinstance(token, TableToken):
            flush()
            mark = "add" if tag == "ins" else "del"
            out.append(table_html(token.attrs, [(row, f"dr-{mark}", [(c, f"dc-{mark}", whole_cell(c, tag)) for c in row.cells])
                                                for row in token.rows]))
        else:
            run.append(token[1])
    flush()
    return "".join(out)


def whole(toks: list[Token], kind: str) -> str:
    """新增或删除的整段：全部记为插入或删除。"""
    return wrapped(toks, "ins" if kind == "added" else "del")


# ---------------------------------------------------------------------------
# 表内对比
# ---------------------------------------------------------------------------

ROW_PAIR_MIN = 0.5  # 被替换的行里，相似度不低于此值的才当作“同一行改了”，否则记为删一行、加一行


def whole_cell(cell: TableCell, tag: str) -> str:
    return wrapped(cell.tokens, tag) if cell.tokens else ""


def row_similarity(a: TableRow, b: TableRow) -> float:
    flat = lambda row: [k for c in row.cells for k in ("\x1e", *keys(c.tokens))]  # noqa: E731
    return difflib.SequenceMatcher(None, flat(a), flat(b), autojunk=False).ratio()


def pair_rows(old: list, new: list) -> list[tuple]:
    """被替换的一段行：按相似度做保序配对（动态规划，相似度和最大），返回 [(旧行|None, 新行|None)]。"""
    n, m = len(old), len(new)
    sim = [[row_similarity(o, w) for w in new] for o in old]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            pair = best[i + 1][j + 1] + sim[i][j] if sim[i][j] >= ROW_PAIR_MIN else -1.0
            best[i][j] = max(pair, best[i + 1][j], best[i][j + 1])
    out, i, j = [], 0, 0
    while i < n and j < m:
        if sim[i][j] >= ROW_PAIR_MIN and best[i][j] == best[i + 1][j + 1] + sim[i][j]:
            out.append((old[i], new[j]))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            out.append((old[i], None))
            i += 1
        else:
            out.append((None, new[j]))
            j += 1
    out += [(o, None) for o in old[i:]] + [(None, w) for w in new[j:]]
    return out


def cell_diff(old: TableCell, new: TableCell, lang: str) -> tuple:
    if old.key == new.key:
        return (new, "", new.html)
    return (new, "dc-mod", diff_html(old.tokens, new.tokens, lang))


def row_diff(old: TableRow, new: TableRow, lang: str) -> tuple:
    """同一行改了：单元格按位置对齐；格数变了先按内容对齐，多出的格标为新增或删去。"""
    if len(old.cells) == len(new.cells):
        cells = [cell_diff(o, w, lang) for o, w in zip(old.cells, new.cells)]
    else:
        cells = []
        matcher = difflib.SequenceMatcher(None, [c.key for c in old.cells], [c.key for c in new.cells], autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            olds, news = old.cells[i1:i2], new.cells[j1:j2]
            paired = min(len(olds), len(news)) if tag == "replace" else 0
            cells += [cell_diff(o, w, lang) for o, w in zip(olds[:paired], news[:paired])]
            cells += [(o, "dc-del", whole_cell(o, "del")) for o in olds[paired:]]
            cells += [(w, "dc-add", whole_cell(w, "ins")) for w in news[paired:]]
    changed = any(mark for _, mark, _ in cells)
    return (new, "dr-mod" if changed else "", cells)


def table_diff(old: TableToken, new: TableToken, lang: str) -> str:
    rows = []
    matcher = difflib.SequenceMatcher(None, [r.key for r in old.rows], [r.key for r in new.rows], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [(r, "", [(c, "", c.html) for c in r.cells]) for r in new.rows[j1:j2]]
            continue
        for o, w in pair_rows(old.rows[i1:i2], new.rows[j1:j2]):
            if o is not None and w is not None:
                rows.append(row_diff(o, w, lang))
            elif o is not None:
                rows.append((o, "dr-del", [(c, "dc-del", whole_cell(c, "del")) for c in o.cells]))
            else:
                rows.append((w, "dr-add", [(c, "dc-add", whole_cell(c, "ins")) for c in w.cells]))
    return table_html(new.attrs, rows)


def table_html(attrs: dict, rows: list) -> str:
    """rows：[(行, 行标记, [(单元格, 单元格标记, 内容 HTML)])]；连续的表头行放进 thead。"""
    out, section = [], None
    for row, mark, cells in rows:
        if row.section != section:
            if section:
                out.append(f"</{section}>")
            section = row.section
            out.append(f"<{section}>")
        out.append(f"<tr{_attrs(row.attrs, mark)}>")
        for cell, cell_mark, body in cells:
            out.append(f"<{cell.tag}{_attrs(cell.attrs, cell_mark)}>{body}</{cell.tag}>")
        out.append("</tr>")
    if section:
        out.append(f"</{section}>")
    return f'<div class="table-wrap"><table{_attrs(attrs, "dtable")}>' + "".join(out) + "</table></div>"


def _attrs(attrs: dict, extra: str = "") -> str:
    merged = dict(attrs)
    if extra:
        merged["class"] = (merged.get("class", "") + " " + extra).strip()
    return "".join(f' {k}="{html.escape(str(v), quote=True)}"' for k, v in merged.items() if v not in (None, False))
