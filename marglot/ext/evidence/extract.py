"""确定性抽取证据候选（工作流第 6a 步）：从渲染后的主语言段落中找出

- 文献候选：含 \\cite 的句子（句子文字与网页上的引文写法一致，可直接作 anchor.quote）；
- 数据候选：\\devnum 数字，并按数值匹配 numbers_ledger.md 的行（展开来源缩写为路径）；
- 图表候选：每个图表，附图中文件名与 materials/figure-scripts 里引用了它的脚本。

候选写到 <论文>/paper-session/evidence/candidates-<UTC>.jsonl（不入库），由代理筛选、补证据后用 evidence import 入库。
已有主张用过的引文不再重复给出。

``--per-cite``（全量文献主张骨架）：每个 \\cite 命令一条，可直接 import 的主张（锚点 = 所在句子，表格里为所在单元格的
分句；英文段落里同一组引文按出现次序配对，找不到时留空并在 notes 说明），附 ``sources``（bib 元数据与本地 PDF，
不进哈希）。已有主张按段落、引用键与引文去重。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import shutil

from ... import tools
from ...langs import cells_of
from .bindings import positions
from .evidence import _loose, cite_commands, flatten_html, quote_key

LANG_LABEL = {"en": "英文", "zh": "中文", "es": "西班牙文"}
SENTENCE_END = {"zh": "。！？；", "en": ""}  # 分号也切：前后两半常引不同文献
DEVNUM = re.compile(r'<span class="devnum"[^>]*>(.*?)</span>', re.S)
IMG_ALT = re.compile(r'<img[^>]*\balt="([^"]+)"')
TAG = re.compile(r"<[^>]+>")


def sentences(text: str, lang: str) -> list[tuple[int, int]]:
    """按句末标点切句，返回 (起, 止)；英文按 '. ' 后接大写或引号切。"""
    spans = []
    start = 0
    if lang == "zh":
        for i, ch in enumerate(text):
            if ch in SENTENCE_END["zh"]:
                spans.append((start, i + 1))
                start = i + 1
    else:
        for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z¿¡\"(])", text):
            spans.append((start, m.start()))
            start = m.end()
    if start < len(text):
        spans.append((start, len(text)))
    out = []
    for s, e in spans:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            out.append((s, e))
    return out


# ---------------------------------------------------------------------------
# numbers_ledger.md
# ---------------------------------------------------------------------------


def parse_ledger(path: Path) -> tuple[list[dict], dict[str, str]]:
    """返回 (行列表, 缩写 → 路径)。行含 section、value、meaning、source（原样）与展开后的 paths。"""
    if not path.is_file():
        return [], {}
    rows: list[dict] = []
    keys: dict[str, str] = {}
    section = ""
    header: list[str] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            header = []
            continue
        if not line.startswith("|"):
            header = []
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        if not header:
            header = [c.lower() for c in cells]
            continue
        if header[:2] == ["key", "path"] and len(cells) >= 2:
            keys[cells[0]] = cells[1]
            continue
        if header and header[0] == "value" and len(cells) >= 3:
            rows.append({"section": section, "value": cells[0], "meaning": cells[1], "source": cells[2], "line": line_no})
    for row in rows:
        paths = []
        for key, target in keys.items():
            if re.search(rf"(?<![A-Za-z0-9-]){re.escape(key)}(?![A-Za-z0-9-])", row["source"]):
                paths.append({"key": key, "path": target.strip("`")})
        row["paths"] = paths
    return rows, keys


def _number_pattern(value: str) -> re.Pattern | None:
    value = value.replace("−", "-").strip()
    if not re.search(r"\d", value):
        return None
    return re.compile(rf"(?<![\d.]){re.escape(value)}(?![\d])")


def ledger_matches(value: str, rows: list[dict], file_hint: str = "", limit: int = 5) -> list[dict]:
    pattern = _number_pattern(TAG.sub("", value))
    if pattern is None:
        return []
    hits = [r for r in rows if pattern.search(r["value"].replace("−", "-"))]
    stem = Path(file_hint).stem
    hits.sort(key=lambda r: (stem not in r["section"] if stem else True, r["line"]))
    return [{"section": r["section"], "value": r["value"], "meaning": r["meaning"], "source": r["source"],
             "line": r["line"], "paths": r["paths"]} for r in hits[:limit]]


# ---------------------------------------------------------------------------
# 抽取
# ---------------------------------------------------------------------------


def extract(rows: list[dict], lang: str, ledger: Path | None, scripts_dir: Path | None,
            used_quotes: set[str] | None = None, paras: set[str] | None = None, doc: str = "main") -> list[dict]:
    used = {re.sub(r"\s+", "", q) for q in (used_quotes or set())}
    ledger_rows = parse_ledger(ledger)[0] if ledger else []
    scripts = sorted(scripts_dir.glob("*.py")) if scripts_dir and scripts_dir.is_dir() else []
    script_text = {p: p.read_text(encoding="utf-8", errors="replace") for p in scripts}
    out: list[dict] = []
    for row in rows:
        if row.get("type") != "block" or row.get("deleted") or not cells_of(row).get(lang):
            continue
        pid = row["id"]
        if paras and pid not in paras:
            continue
        html = cells_of(row)[lang]["html"]
        text, cites = flatten_html(html)
        source = {"file": cells_of(row)[lang].get("file"), "line": cells_of(row)[lang].get("line")}
        if row.get("kind") in ("figure", "table"):
            files = IMG_ALT.findall(html)
            hits = []
            for f in files:
                stem = Path(f).stem
                hits += [str(p.name) for p, t in script_text.items() if stem and stem in t]
            out.append({"type": "figure", "doc": doc, "anchor": {"para": pid, "quote": {lang: text.strip()[:160]}},
                        "figure_files": files, "script_candidates": sorted(set(hits)), "source": source})
            continue
        for s, e in sentences(text, lang):
            sentence = text[s:e]
            keys = []
            for a, b, key in cites:
                if a >= s and b <= e and key not in keys:
                    keys.append(key)
            if keys and re.sub(r"\s+", "", sentence) not in used:
                out.append({"type": "literature", "doc": doc,
                            "anchor": {"para": pid, "quote": {lang: sentence}, "cite": keys}, "source": source})
        for m in DEVNUM.finditer(html):
            value = TAG.sub("", m.group(1)).strip()
            before = flatten_html(html[:m.start()])[0]
            pos = len(before)
            span = next(((s, e) for s, e in sentences(text, lang) if s <= pos <= e), (0, len(text)))
            out.append({"type": "data", "doc": doc, "value": value,
                        "anchor": {"para": pid, "quote": {lang: text[span[0]:span[1]]}},
                        "ledger_matches": ledger_matches(value, ledger_rows, cells_of(row)[lang].get("file", "")),
                        "source": source})
    return out


def write_candidates(items: list[dict], out_dir: Path, stamp: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"candidates-{stamp}.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for item in items:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return path


# ---------------------------------------------------------------------------
# 每个 \\cite 一条主张（全量骨架）
# ---------------------------------------------------------------------------


LONG_SENTENCE = 200
CLAUSE = re.compile(r"[，：,:]|\$[^$]{40,}\$")


def _table_rows(html: str, cells: list[tuple[int, int]]) -> list[tuple[int, int, int]]:
    """每个单元格所在表格行：(行起, 行止, 首格序号)。行内单元格在扁平文字里相连。"""
    firsts = [len(re.findall(r"<t[dh]\b", html[:m.start()])) for m in re.finditer(r"<tr\b", html)]
    out = []
    for i in range(len(cells)):
        first = max((f for f in firsts if f <= i), default=0)
        nxt = min((f for f in firsts if f > i), default=len(cells))
        out.append((cells[first][0], cells[nxt - 1][1], first))
    return out


def _trim(text: str, s: int, e: int, start: int, end: int) -> tuple[int, int]:
    """过长的句子（多半夹着行间公式）只取引文所在的分句，向两侧补到至少 30 字，不跨长公式。"""
    if e - s <= LONG_SENTENCE:
        return s, e
    cuts = [s, e]
    for m in CLAUSE.finditer(text, s, e):
        cuts += [m.start(), m.end()] if m.group().startswith("$") else [m.end()]
    cuts = sorted({c for c in cuts if s <= c <= e})
    pieces = [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]
    k = next(i for i, (a, b) in enumerate(pieces) if a <= start < b)
    lo, hi = k, k
    while pieces[hi][1] < end and hi + 1 < len(pieces):
        hi += 1

    def is_math(i: int) -> bool:
        a, b = pieces[i]
        return text[a:b].startswith("$") and b - a > 40

    while pieces[hi][1] - pieces[lo][0] < 30:
        if lo > 0 and not is_math(lo - 1):
            lo -= 1
        elif hi + 1 < len(pieces) and not is_math(hi + 1):
            hi += 1
        else:
            break
    a, b = pieces[lo][0], pieces[hi][1]
    while a < b and text[a] in "  ，：,:":
        a += 1
    return a, b


def _content(text: str) -> int:
    return len(re.sub(r"\[[^\]]*\]|[\s ；;。.,，–-]", "", text))


def _anchor_span(text: str, lang: str, start: int, end: int, cells: list[tuple[int, int]],
                 rows: list[tuple[int, int, int]]) -> tuple[int, int, int | None]:
    """引文所在句子（表格里限在所在单元格内；单元格里只有编号时取整行）。返回 (起, 止, 单元格序号或 None)。"""
    cell = next((i for i, (a, b) in enumerate(cells) if a <= start < b), None)
    lo, hi = cells[cell] if cell is not None else (0, len(text))
    span = (lo, hi)
    for s, e in sentences(text[lo:hi], lang):
        if s + lo <= start < e + lo:
            span = (s + lo, e + lo)
            break
    if cell is not None and _content(text[span[0]:span[1]]) < 6:
        span = rows[cell][:2]
    elif cell is None and lang == "zh" and _content(text[span[0]:span[1]]) < 10:
        # 分号切出的短分句（列举项）缺上下文：取整句（只按句号、问号、叹号切）。
        for s, e in sentences(text.replace("；", "，"), lang):
            if s <= start < e:
                span = (s, e)
                break
    span = _trim(text, span[0], span[1], start, end)
    while span[1] > span[0] and text[span[1] - 1].isspace():
        span = (span[0], span[1] - 1)
    return span[0], span[1], cell


def cite_claims(rows: list[dict], doc: str, lang: str = "zh", other: str = "en") -> list[dict]:
    """每个 \\cite 命令一条文献主张（未去重）。"""
    out: list[dict] = []
    for row in rows:
        if row.get("type") != "block" or row.get("deleted") or not cells_of(row).get(lang):
            continue
        html = cells_of(row)[lang]["html"]
        text, cmds, cells = cite_commands(html)
        if not cmds:
            continue
        trs = _table_rows(html, cells)
        o_html = cells_of(row)[other]["html"] if cells_of(row).get(other) else ""
        o_text, o_cmds, o_cells = cite_commands(o_html)
        o_trs = _table_rows(o_html, o_cells)
        o_used: set[int] = set()
        for start, end, keys in cmds:
            s, e, cell = _anchor_span(text, lang, start, end, cells, trs)
            quote = {lang: text[s:e].strip()}
            notes = []
            if cell is not None:
                fa, fb = cells[trs[cell][2]]
                notes.append(f"表格；所在行首格：{text[fa:fb].strip()[:40]}")
            match = next((i for i, (_, _, k) in enumerate(o_cmds) if i not in o_used and sorted(k) == sorted(keys)), None)
            if match is not None:
                o_used.add(match)
                os_, oe, _ = _anchor_span(o_text, other, o_cmds[match][0], o_cmds[match][1], o_cells, o_trs)
                quote[other] = o_text[os_:oe].strip()
            elif cells_of(row).get(other):
                notes.append(f"{LANG_LABEL.get(other, other)}段落里没有同一组引文（可能未同步），{other} 引文留空")
            else:
                notes.append(f"{LANG_LABEL.get(other, other)}稿没有这一段（可能未同步），{other} 引文留空")
            claim = {"type": "literature", "doc": doc,
                     "anchor": {"para": row["id"], "quote": quote, "cite": list(keys)},
                     "statement": "", "evidence": [],
                     "source_tex": {"file": cells_of(row)[lang].get("file"), "line": cells_of(row)[lang].get("line")}}
            if notes:
                claim["notes"] = "；".join(notes)
            out.append(claim)
    return out


def dedupe_against(items: list[dict], existing: list[dict]) -> tuple[list[dict], list[tuple[str, int]]]:
    """去掉已有主张覆盖的引文：同文档、同段落、引用键集合相同，且已有引文与候选句子互相包含。每条已有主张只抵一条。"""
    taken: set[int] = set()
    matched: list[tuple[str, int]] = []
    for claim in existing:
        anchor = claim.get("anchor") or {}
        keys = sorted(anchor.get("cite") or [])
        quotes = [quote_key(q) for q in (anchor.get("quote") or {}).values() if q]  # 编号漂移不影响去重
        for i, item in enumerate(items):
            if i in taken or item["doc"] != claim.get("doc", "main") or item["anchor"]["para"] != anchor.get("para"):
                continue
            if sorted(item["anchor"]["cite"]) != keys:
                continue
            cand = [quote_key(q) for q in item["anchor"]["quote"].values() if q]
            if any(q in c or c in q for q in quotes for c in cand):
                taken.add(i)
                matched.append((claim["id"], i))
                break
    return [it for i, it in enumerate(items) if i not in taken], matched


# ---------------------------------------------------------------------------
# 来源元数据：bib 字段 + 本地 PDF（manifest 映射，或在给定目录按题目找）
# ---------------------------------------------------------------------------


def _title_key(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", text.lower())


def _authors(raw: str) -> list[str]:
    out = []
    for name in re.split(r"\s+and\s+", raw or ""):
        name = name.strip()
        if not name:
            continue
        if "," in name:
            last, first = name.split(",", 1)
            name = f"{first.strip()} {last.strip()}".strip()
        out.append(name)
    return out


class References:
    """bib 键 → 来源元数据。PDF 优先取 manifest（key / manuscript_key / alias → local_file）；否则在 search_dirs 里
    按文件名与题目匹配（文件名不完全一致时再用 PDF 前两页文字核对题目），找到后复制到 copy_dir（论文目录内、不入库），
    因为 check/crop 只读论文目录内的 PDF。"""

    def __init__(self, paper_dir: Path, bib: dict[str, dict], manifest: Path | None = None,
                 search_dirs: list[Path] | None = None, copy_dir: Path | None = None):
        self.paper_dir = paper_dir.resolve()
        self.bib = bib
        self.manifest: dict[str, dict] = {}
        self.manifest_dir = manifest.parent if manifest else None
        if manifest and manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            for entry in data.get("entries", data if isinstance(data, list) else []):
                for k in (entry.get("key"), entry.get("manuscript_key"), entry.get("alias")):
                    for kk in (k if isinstance(k, list) else [k]):
                        if kk:
                            self.manifest.setdefault(kk, entry)
        self.search_dirs = [d for d in (search_dirs or []) if d.is_dir()]
        self.copy_dir = copy_dir
        self._pdfs: list[Path] | None = None
        self._cache: dict[str, dict] = {}

    def pdfs(self) -> list[Path]:
        if self._pdfs is None:
            self._pdfs = sorted({p.resolve() for d in self.search_dirs for p in d.rglob("*") if p.suffix.lower() == ".pdf"})
        return self._pdfs

    def _rel(self, path: Path) -> str | None:
        path = path.resolve()
        return str(path.relative_to(self.paper_dir)) if path.is_relative_to(self.paper_dir) else None

    def _search(self, title: str) -> tuple[Path, str] | None:
        tk = _title_key(title)
        if len(tk) < 12:
            return None
        loose = []
        for path in self.pdfs():
            fk = _title_key(path.stem)
            if fk == tk:
                return path, "filename"
            if len(tk) >= 25 and (tk in fk or (len(fk) >= 25 and fk in tk)):
                loose.append(path)
        for path in loose:
            try:
                text = tools.run("evidence", ["pdftotext", "-f", "1", "-l", "2", str(path), "-"], timeout=60).stdout
            except (OSError, tools.SubprocessError):
                continue
            if _loose(title)[:40] in _loose(text):
                return path, "filename+title"
        return None

    def source(self, key: str) -> dict:
        if key in self._cache:
            return self._cache[key]
        bib = self.bib.get(key, {})
        entry = self.manifest.get(key, {})
        arxiv = bib.get("eprint") or entry.get("arxiv")
        if not arxiv:
            m = re.search(r"arXiv[:\s]*([0-9]{4}\.[0-9]{4,5})", bib.get("note", "") + " " + bib.get("url", ""))
            arxiv = m[1] if m else None
        out = {"bib": key, "title": bib.get("title") or entry.get("title") or "",
               "authors": _authors(bib.get("author", "")) or entry.get("authors") or [],
               "year": bib.get("year") or (str(entry["year"]) if entry.get("year") else ""),
               "venue": bib.get("journal") or bib.get("booktitle") or bib.get("publisher") or entry.get("venue") or "",
               "doi": bib.get("doi") or entry.get("doi") or "", "arxiv": arxiv or ""}
        if not bib:
            out["bib_missing"] = True
        pdf = None
        local = entry.get("local_file")
        if local and self.manifest_dir and (self.manifest_dir / local).is_file():
            pdf = self.manifest_dir / local
            out["pdf_via"] = "manifest"
        elif self.copy_dir is not None and (self.copy_dir / f"{key}.pdf").is_file():
            # 已按约定放在 paper-session/evidence/pdfs/<键>.pdf（手工或脚本下载的公开全文、用户补的 PDF）
            pdf = self.copy_dir / f"{key}.pdf"
            out["pdf_via"] = "session-pdfs"
        elif out["title"]:
            hit = self._search(out["title"])
            if hit:
                pdf, how = hit
                out["pdf_via"] = how
                out["pdf_origin"] = str(pdf)
                if self._rel(pdf) is None and self.copy_dir is not None:
                    self.copy_dir.mkdir(parents=True, exist_ok=True)
                    target = self.copy_dir / f"{key}.pdf"
                    if not target.is_file():
                        shutil.copy2(pdf, target)
                    pdf = target
        rel = self._rel(pdf) if pdf else None
        if rel:
            out["pdf"] = rel
            out["pdf_status"] = "local"
        else:
            out["pdf_status"] = "source_unavailable"
        out = {k: v for k, v in out.items() if v not in ("", None, [])}
        self._cache[key] = out
        return out

    def sources(self, keys: list[str]) -> list[dict]:
        return [self.source(k) for k in keys]


def data_index(bindings, claims, lang, para=None, status=None):
    """当前文档数字目录。已失锚的绑定单独列出，不能随原数字一起消失。"""
    from .bindings import data_items

    by_id = {}
    for claim in claims:
        if claim.get("doc", "main") != bindings.doc:
            continue
        items = data_items(claim)
        if items:
            checked = bindings.check(claim)
            state = "stale" if not checked["ok"] else "preview" if checked["preview"] else "bound"
            for item in items:
                for use in item["uses"]:
                    if use["lang"] == lang:
                        by_id[use["id"]] = dict(use, claim=claim["id"], ref=item["ref"], status=state)
    for pos in positions(bindings.rows, bindings.doc, lang, para):
        bound = by_id.pop(pos["id"], {})
        entry = {"status": "unbound", **bound, **pos}
        if not status or entry["status"] == status:
            yield entry
    for entry in by_id.values():
        if (not para or entry["para"] == para) and (not status or status == entry["status"]):
            yield entry
