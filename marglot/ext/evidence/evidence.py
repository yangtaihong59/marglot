"""结构化证据与双重核实（AI 签名 + 作者确认）。

存储（<论文>/evidence/，进 git，便于审查）：
- ``claims/<id>.json``：一条主张一个文件（schema ``paper_review.claim.v1``），含锚点（段落、中英引文、引用键）
  与证据项（原文摘录与翻译、原图、数据来源、图表数据）；
- ``attestations.jsonl``：只追加的核实记录：AI 签名（kind=ai）、机械检查（kind=tool）、作者确认（kind=author）。
  每条记录带被核实内容的哈希与算法版本 hash_v（v3：引文去掉引用编号与交叉引用编号后再计；v2：原样引文，
  历史记录仍按 v2 校验）；主张或证据一变，哈希不同，旧记录自动失效。英文引文变化只作提示（记录里另存 en_hash）。
  另有 kind=migration 记录（evidence migrate 写入）：把某条主张的 v2 哈希登记为等同于 v3 哈希，此后单纯改引文里的编号
  不再让这些旧签名失效。
- 锚点：引文与段落文字比对前都去掉引用编号（[n]、[n–m]、作者年份式等）、把交叉引用编号（表 VII、图 4、第 V-B 节）
  换成占位符——编号属于版面，不属于主张内容。

原图与截图放 ``<论文>/paper-session/evidence/``（不入库），主张里记 sha256 与裁剪方法，可重新生成。
网页只允许写 ``attestations.jsonl`` 的作者确认，这是“稿件只读”约定的唯一例外。
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from ...langs import cells_of

SCHEMA = "paper_review.claim.v1"
TYPES = ("literature", "data", "figure", "other")
TYPE_NAMES = {"literature": "文献主张", "data": "数据", "figure": "图表", "other": "其他"}
EVIDENCE_KINDS = ("excerpt", "image", "data", "figure-data", "note", "xref")
VERDICTS = {
    "ai": ("support", "partial", "refute", "unknown"),
    "tool": ("pass", "fail"),
    "author": ("confirm", "reject", "revoke"),
}
STATUS_NAMES = {
    "unverified": "未核实",
    "stale": "已失效",
    "disputed": "有分歧",
    "awaiting-author": "待作者确认",
    "verified": "已核实",
    "author-rejected": "作者存疑",
    "retracted": "已撤回",
}
CLAIM_ID = re.compile(r"^c\d{4,}$")
HASH_EXCLUDE = {"notes", "created", "updated", "doc", "id", "schema"}
ITEM_EXCLUDE = {"notes"}


class EvidenceError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 哈希
# ---------------------------------------------------------------------------


HASH_VERSION = 3  # v3：引文先去掉版面编号；v2：英文引文移出哈希（v1 含中英引文）。记录里的 hash_v 标明按哪一版计算。
HASH_VERSIONS = (2, 3)  # 能校验的版本；没有 hash_v 的 v1 记录一律失效


# ---------------------------------------------------------------------------
# 版面编号：引用编号与交叉引用编号随文献表、图表、章节的增删整体漂移，不属于主张内容。
# 锚点匹配与 v3 哈希都先经 layout_free；前端经接口拿到同一份规则（layout_rules），在页面上标出引文。
# ---------------------------------------------------------------------------

# 交叉引用的编号：罗马数字、阿拉伯数字（可带一个小写字母）、附录字母（可带数字，如 S3、A1），可带“-B”“.2”下级编号与
# “(a)”分图；“??”是未解析的标签。后面不能紧跟字母数字（Table In… 不算）。
# 两端写法一致：只用 [0-9] 与 (?<![A-Za-z])，不用随实现变化的 \d、\b（Python 的 \b 把汉字当词字符，JS 不当）。
_NUM = r"(?:[IVXLCDM]+|[0-9]+[a-z]?|[A-Z][0-9]*|\?\?|#)(?:[-–.][A-Z0-9]+)*(?:\s?\([a-z]\))?(?![A-Za-z0-9])"
_NUMS = _NUM + r"(?:\s*(?:[–—‒,，、-]|and|or|to|与|和|及|或|至|到)\s*" + _NUM + r")*"
_PAREN = r"\([0-9]+[a-z]?\)"
_PARENS = _PAREN + r"(?:\s*(?:[–—‒,，、-]|and|to|与|和|至|到)\s*" + _PAREN + r")*"
_CITE_ONE = (r"\[\s*(?:[1-9][0-9]*|\?)(?:\s*[–—‒,，;；-]\s*(?:[1-9][0-9]*|\?))*"
             r"(?:\s*,\s*(?:Sec|Ch|Chap|App|Th|Thm|Lem|Eq|Fig|Tab|Prop|Def|Cor|Alg|p|pp|Section|Chapter|Appendix|Theorem"
             r"|Lemma|Table|Figure|Proposition|Definition|Corollary|Algorithm|第)[^\[\]]{0,30})?\s*\]")
_YEAR = r"(?:19|20)[0-9]{2}[a-z]?"
_AUTHOR_YEAR = (r"[(（](?:e\.g\.,?\s*|see\s+|cf\.\s*)?[A-Z][^()（）\[\]]{0,80}?[,，]?\s?" + _YEAR
                + r"(?:\s*[;；]\s*[A-Z][^()（）\[\];；]{0,80}?[,，]?\s?" + _YEAR + r")*[)）]")
_EN_LABEL = (r"(?<![A-Za-z])(?:Tables?|Tab\.|Figs?\.|Figures?|Sections?|Secs?\.|Appendix|Appendices|App\.|Algorithms?|Alg\.|"
             r"Theorems?|Thm\.|Lemmas?|Propositions?|Prop\.|Corollary|Corollaries|Definitions?|Def\.|Assumptions?|"
             r"Remarks?|Chapters?|Ch\.|Supplementary\s+(?:Table|Figure|Fig\.|Section)s?|§)")
_ZH_LABEL = r"(?:(?<![代列发外地意试企构蓝视草])[表图]|定理|引理|命题|推论|定义|假设|算法|附录|附表|附图)"

# (名字, 模式, 是否保留第 1 组, 替换文字)。前端由接口拿到同一份规则（layout_rules），不另写一套。
LAYOUT_RULES: list[tuple[str, re.Pattern, bool, str]] = [
    # LaTeX 残留：未展开的 \cite{…} 去掉，\ref{…} 当作编号
    ("tex-cite", re.compile(r"\\[A-Za-z]*cite[A-Za-z]*\*?(?:\[[^\]]*\])*\{[^}]*\}"), False, ""),
    ("tex-ref", re.compile(r"\\(?:eq|auto|c|C|page|name|v|sub)?ref\*?\{[^}]*\}"), False, "#"),
    ("tilde", re.compile(r"~"), False, " "),
    # 数字引用：[3]、[1–3]、[1, 2]、IEEE 的 [1]–[3], [5]、带页节附注的 [5, Sec. 3]、未解析的 [?]
    ("cite", re.compile(_CITE_ONE + r"(?:\s*[–—‒,，-]\s*" + _CITE_ONE + r")*"), False, ""),
    # 作者年份：(Smith et al., 2020; Doe 2019)、Smith et al. (2020)
    ("author-year", re.compile(_AUTHOR_YEAR), False, ""),
    ("al-year", re.compile(r"((?<![A-Za-z])al\.)\s*[(（]" + _YEAR + r"[)）]"), True, ""),
    # 交叉引用：标签保留，编号换成 #
    ("eq-ref", re.compile(r"((?<![A-Za-z])(?:Eqs?\.|Equations?)|式)\s*" + _PARENS), True, "#"),
    ("section-zh", re.compile(r"第\s*" + _NUMS + r"\s*(?=节|章|部分|小节)"), False, "第#"),
    ("label-en", re.compile("(" + _EN_LABEL + r")[\s\u00a0]*" + _NUMS), True, "#"),
    ("label-zh", re.compile("(" + _ZH_LABEL + r")\s*" + _NUMS), True, "#"),
    ("paren-num", re.compile(r"(?<![A-Za-z0-9_])\([0-9]{1,3}[a-z]?\)"), False, "(#)"),  # \eqref 渲染成的 (3)
]
# 数学式（段落文字里记为 $tex$）原样保留：$[1,5]$、$x(3)$ 是内容，不是编号。
LAYOUT_PROTECT = re.compile(r"\$[^$]*\$")


def layout_free(text: str) -> str:
    """去掉引用编号、把交叉引用编号换成 #（不动空白，不动数学式）。"""
    out, last = [], 0
    for m in [*LAYOUT_PROTECT.finditer(text), None]:
        part = text[last:m.start() if m else len(text)]
        for _, pattern, keep, literal in LAYOUT_RULES:
            part = pattern.sub(lambda g, keep=keep, literal=literal: (g.group(1) if keep else "") + literal, part)
        out.append(part + (m.group(0) if m else ""))
        last = m.end() if m else last
    return "".join(out)


def layout_rules_json() -> dict:
    """给前端的同一份规则（JS 正则与这里的写法兼容：没有 \\d、\\b 之类两边语义不同的写法）。"""
    return {"protect": LAYOUT_PROTECT.pattern,
            "rules": [{"name": name, "re": pattern.pattern, "keep": keep, "text": literal}
                      for name, pattern, keep, literal in LAYOUT_RULES]}


def quote_key(text: str) -> str:
    """引文的比较键：去版面编号后删去全部空白（中文排版里的空白也属于版面）。v3 哈希与锚点比对都用它。"""
    return re.sub(r"\s+", "", layout_free(text or ""))


def primary_quote(claim: dict) -> dict:
    """进哈希的引文：以中文为准；没有中文时才用英文。"""
    quote = (claim.get("anchor") or {}).get("quote") or {}
    if quote.get("zh"):
        return {"zh": quote["zh"]}
    if quote.get("en"):
        return {"en": quote["en"]}
    other = next(((k, v) for k, v in quote.items() if v and isinstance(v, str)), None)  # 论文的其他语言
    return {other[0]: other[1]} if other else {}


def hash_payload(claim: dict, version: int = HASH_VERSION) -> dict:
    """进哈希的内容：哈希版本、类型、复述、中文引文与引用键、全部证据项（去掉备注；图片以 sha256 计）。

    英文引文与段落编号不进哈希：主张核实的是“被引文献说了什么”，以中文锚点和证据为准；英文段落变化只作提示
    （见 en_hash 与 summarize 的 en_hint），不让签名失效。v3 的引文先经 quote_key：引用编号、交叉引用编号与空白
    不计，参考文献或图表增删引起的编号漂移不让签名失效。v2 引文原样计入（只用于校验历史记录）。
    """
    if version not in HASH_VERSIONS:
        raise EvidenceError(f"不支持的哈希版本：{version}")
    anchor = claim.get("anchor") or {}
    quote = primary_quote(claim)
    if version >= 3:
        quote = {lang: quote_key(text) for lang, text in quote.items()}
    return {
        "hash_v": version,
        "type": claim.get("type"),
        "statement": claim.get("statement") or "",
        "quote": quote,
        "cite": sorted(anchor.get("cite") or []),
        "evidence": [{k: v for k, v in item.items() if k not in ITEM_EXCLUDE} for item in claim.get("evidence") or []],
    }


def content_hash(claim: dict, version: int = HASH_VERSION) -> str:
    text = json.dumps(hash_payload(claim, version), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def accepted_hashes(claim: dict, records: list[dict]) -> dict[int, set[str]]:
    """各哈希版本下算作“当前内容”的哈希：v3 是当前哈希；v2 是按 v2 算的当前哈希，加上迁移记录登记为等同于当前
    v3 哈希的旧 v2 哈希（迁移时引文与现在只差版面编号）。"""
    current = content_hash(claim, 3)
    v2 = {content_hash(claim, 2)}
    for rec in records:
        if (rec.get("kind") == "migration" and rec.get("claim") == claim.get("id") and rec.get("hash_v") == 3
                and rec.get("from_v") == 2 and rec.get("hash") == current and rec.get("from_hash")):
            v2.add(rec["from_hash"])
    return {3: {current}, 2: v2}


def record_current(rec: dict, accepted: dict[int, set[str]]) -> bool:
    """核实记录是否对应当前内容：按记录自己的 hash_v 比对（没有 hash_v 的 v1 记录一律不算）。"""
    return rec.get("hash") in accepted.get(rec.get("hash_v"), ())


def migration_plan(claims: list[dict], records: list[dict], at: str | None = None) -> list[dict]:
    """v2 → v3 迁移记录：主张的当前 v2 哈希下有核实记录、且还没有登记过时，追加一条 kind=migration 把它登记为
    等同于当前 v3 哈希。只依据当前主张文件计算（迁移那一刻 v2 签名必须仍然有效），不改动任何已有记录。"""
    at = at or now()
    out = []
    for claim in claims:
        v2, v3 = content_hash(claim, 2), content_hash(claim, 3)
        mine = [r for r in records if r.get("claim") == claim["id"]]
        if not any(r.get("hash_v") == 2 and r.get("hash") == v2 for r in mine):
            continue
        if any(r.get("kind") == "migration" and r.get("from_hash") == v2 and r.get("hash") == v3 for r in mine):
            continue
        out.append({"claim": claim["id"], "kind": "migration", "tool": "marglot.evidence.migrate", "from_v": 2,
                    "from_hash": v2, "hash_v": 3, "hash": v3, "at": at,
                    "reason": "哈希算法 v2→v3（引文去掉引用与交叉引用编号）：此刻 v2 哈希下的核实记录对应 v3 的这一内容"})
    return out


def en_hash(claim: dict) -> str:
    """英文引文的指纹（合并空白后 SHA-256 前 16 位；没有英文为空串）。写入每条核实记录，用来提示“英文引文已变”。"""
    quote = ((claim.get("anchor") or {}).get("quote") or {}).get("en") or ""
    quote = re.sub(r"\s+", " ", quote).strip()
    return hashlib.sha256(quote.encode("utf-8")).hexdigest()[:16] if quote else ""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# 段落文字（与前端 flatten 一致：数学式记为 $tex$，引文编号保留为可见文字）
# ---------------------------------------------------------------------------


class _Flatten(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = ""
        self.skip = 0  # >0 时处于数学式或锚点内部
        self.stack: list[bool] = []
        self.cites: list[tuple[int, int, str]] = []  # (起, 止, 键)
        self.spans: list[tuple[int, int, str, str, int | None]] = []  # 每个编号：(起, 止, 本键, 整组键, citegroup 序号)
        self._cite: list[tuple[int, str, str] | None] = []
        self._groups: list[int] = []  # 正在其中的 citegroup 序号
        self._group_no = 0
        self.cells: list[tuple[int, int]] = []  # 表格单元格 (起, 止)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if self.skip:
            self.stack.append(True)
            self.skip += 1
            self._cite.append(None)
            return
        if "math" in cls:
            self.text += "$" + (a.get("data-tex") or "") + "$"
            self.skip = 1
            self.stack.append(True)
            self._cite.append(None)
            return
        if "anchor" in cls or "katex-mathml" in cls:
            self.skip = 1
            self.stack.append(True)
            self._cite.append(None)
            return
        self.stack.append(False)
        if tag in ("td", "th"):
            self._cite.append(("cell", len(self.text)))
            return
        if "citegroup" in cls:
            self._group_no += 1
            self._groups.append(self._group_no)
            self._cite.append(("group",))
            return
        keys = a.get("data-cites") or a.get("data-cite")
        self._cite.append((len(self.text), keys, a.get("data-cite") or keys) if "cite" in cls and keys else None)

    def handle_endtag(self, tag):
        if not self.stack:
            return
        skipping = self.stack.pop()
        cite = self._cite.pop() if self._cite else None
        if skipping:
            self.skip = max(0, self.skip - 1)
        elif cite and cite[0] == "group":
            self._groups.pop()
        elif cite and cite[0] == "cell":
            self.cells.append((cite[1], len(self.text)))
        elif cite:
            self.spans.append((cite[0], len(self.text), cite[2], cite[1], self._groups[-1] if self._groups else None))
            for key in cite[1].split(","):
                if key.strip():
                    self.cites.append((cite[0], len(self.text), key.strip()))

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_data(self, data):
        if not self.skip:
            self.text += data


def flatten_html(fragment: str) -> tuple[str, list[tuple[int, int, str]]]:
    parser = _Flatten()
    parser.feed(fragment or "")
    parser.close()
    return parser.text, parser.cites


def cite_commands(fragment: str) -> tuple[str, list[tuple[int, int, list[str]]], list[tuple[int, int]]]:
    """段落文字、其中每个 \\cite 命令 (起, 止, 全部键)、表格单元格 (起, 止)。

    数字引用（\\citep、\\cite）整组包在 span.citegroup 里，按它归组。\\citet 没有 citegroup，多个作者之间夹着姓名：
    同一命令的编号带相同的 data-cites（整组键；单键命令没有，取 data-cite），按“整组键相同且本键在组内未出现过”
    把相邻编号归为一个命令，键重复即另起一个（同一句里写了两次相同的 \\cite）。
    """
    parser = _Flatten()
    parser.feed(fragment or "")
    parser.close()
    out: list[list] = []
    seen: set[str] = set()
    current = None
    for start, end, key, group, group_no in parser.spans:
        keys = [k.strip() for k in group.split(",") if k.strip()]
        if current is not None and group_no is not None and current[4] == group_no:
            current[1] = end
            continue
        if (current is not None and group_no is None and current[4] is None and current[3] == group
                and "," in group and key not in seen):
            current[1] = end
            seen.add(key)
            continue
        current = [start, end, keys, group, group_no]
        out.append(current)
        seen = {key}
    return parser.text, [(s, e, k) for s, e, k, _, _ in out], parser.cells


_TEX_UNWRAP = re.compile(r"\\(?:textsuperscript|emph|textbf)\{([^{}]*)\}")
_TEX_REF = re.compile(r"\\(?:eq|auto|c|C|page|name|v|sub)?ref\*?\{[^}]*\}")
_TEX_CITE = re.compile(r"\\[A-Za-z]*cite[A-Za-z]*\*?(?:\[[^\]]*\])*\{[^}]*\}")
_TEX_CHARS = (("---", "—"), ("--", "–"), (r"\%", "%"), (r"\,", " "), ("~", " "))
_W_REF, _W_CITE = "\x01", "\x02"


def has_tex_backslash(text: str) -> bool:
    """除 $...$ 数学式外，引文是否仍含反斜杠（似为未渲染的 TeX 源码）。"""
    return "\\" in LAYOUT_PROTECT.sub("", text or "")


def _normalize_tex_quote(quote: str) -> str:
    """把引文里的常见 TeX 写法规范化为渲染文字，\\ref/\\eqref/\\cite* 换成通配标记（数学式 $...$ 原样保留）。"""
    maths: list[str] = []

    def stash(m: re.Match) -> str:
        maths.append(m.group(0))
        return f"\x03{len(maths) - 1}\x03"

    s = LAYOUT_PROTECT.sub(stash, quote)
    while (nxt := _TEX_UNWRAP.sub(r"\1", s)) != s:
        s = nxt
    for old, new in _TEX_CHARS:
        s = s.replace(old, new)
    s = _TEX_REF.sub(_W_REF, s)
    s = _TEX_CITE.sub(_W_CITE, s)
    return re.sub(r"\x03(\d+)\x03", lambda m: maths[int(m[1])], s)


def find_quote(text: str, quote: str) -> bool:
    """引文是否在段落文字中：两边都去掉版面编号与空白后比对；未命中时再做常见 TeX→渲染文字规范化与通配比对。"""
    if not quote:
        return False
    hay_key = quote_key(text)
    needle = quote_key(quote)
    if needle and needle.strip("#") and needle in hay_key:
        return True
    norm = _normalize_tex_quote(quote)
    if _W_REF not in norm and _W_CITE not in norm:
        norm_key = quote_key(norm)
        return bool(norm_key) and norm_key in hay_key
    parts = re.split(f"([{_W_REF}{_W_CITE}])", layout_free(norm))
    if not any(re.sub(r"\s+", "", p) for p in parts if p not in (_W_REF, _W_CITE)):
        return False
    pat = []
    for part in parts:
        if part == _W_REF:
            pat.append(r"\s*\S{1,16}?\s*")
        elif part == _W_CITE:
            pat.append(r"\s*\S{0,16}?\s*")
        elif chars := re.sub(r"\s+", "", part):
            pat.append(r"\s*".join(re.escape(ch) for ch in chars))
    return bool(re.search("".join(pat), layout_free(text)))


def para_texts(rows: list[dict]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.get("type") != "block" or row.get("deleted"):
            continue
        for lang, payload in cells_of(row).items():
            if payload:
                out.setdefault(row["id"], {})[lang] = flatten_html(payload.get("html", ""))[0]
    return out


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------


class EvidenceStore:
    """一篇论文的证据库。root = <论文>/evidence；media = <论文>/paper-session/evidence；pdf_base = 论文目录（只读）。"""

    def __init__(self, paper_dir: Path, pdf_base: Path | None = None, *, paper_id=None, read_rows=None, read_doc=None):
        self.paper_id = paper_id or paper_dir.name
        self.read_rows = read_rows
        self.read_doc = read_doc
        self.paper_dir = paper_dir.resolve()
        self.root = self.paper_dir / "evidence"
        self.claims_dir = self.root / "claims"
        self.log = self.root / "attestations.jsonl"
        self.media = self.paper_dir / "paper-session" / "evidence"
        self.pdf_base = (pdf_base or paper_dir).resolve()

    # -- 读 ------------------------------------------------------------------
    def claims(self) -> tuple[list[dict], list[str]]:
        items, errors = [], []
        if not self.claims_dir.is_dir():
            return items, errors
        for path in sorted(self.claims_dir.glob("c*.json")):
            try:
                claim = json.loads(path.read_text(encoding="utf-8"))
                validate_claim(claim)
                if claim["id"] != path.stem:
                    raise EvidenceError(f"文件名与 id 不一致：{claim['id']}")
                items.append(claim)
            except (OSError, ValueError) as exc:
                errors.append(f"{path.name}: {exc}")
        return items, errors

    def claim(self, cid: str) -> dict:
        if not CLAIM_ID.match(cid or ""):
            raise EvidenceError(f"主张编号不合法：{cid}")
        path = self.claims_dir / f"{cid}.json"
        if not path.is_file():
            raise EvidenceError(f"没有这条主张：{cid}")
        claim = json.loads(path.read_text(encoding="utf-8"))
        validate_claim(claim)
        return claim

    def attestations(self) -> list[dict]:
        if not self.log.is_file():
            return []
        out = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                with contextlib.suppress(ValueError):
                    out.append(json.loads(line))
        return out

    # -- 写 ------------------------------------------------------------------
    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / ".lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def save_claims(self, claims: list[dict], by: str = "", *, expected_hashes: dict[str, str | None] | None = None,
                    require_hash: bool = False) -> list[str]:
        """新增（无 id）或更新（有 id）主张；先全部校验再写。返回 id 列表。"""
        with self.locked():
            return self.save_locked(claims, by, expected_hashes=expected_hashes, require_hash=require_hash)

    def save_locked(self, claims, by, *, expected_hashes=None, require_hash=False):
        self.claims_dir.mkdir(parents=True, exist_ok=True)
        existing = [int(p.stem[1:]) for p in self.claims_dir.glob("c*.json") if CLAIM_ID.match(p.stem)]
        next_no = max(existing, default=0) + 1
        seen_ids: set[str] = set()
        prepared = []
        for claim in claims:
            claim = dict(claim)
            item_hash = claim.pop("hash", None)
            claim.setdefault("schema", SCHEMA)
            if not claim.get("id"):
                claim["id"] = f"c{next_no:04d}"
                next_no += 1
                claim.setdefault("created", {"by": by, "at": now()})
            else:
                cid = claim["id"]
                if cid in seen_ids:
                    raise EvidenceError(f"同一批中重复出现主张 {cid}")
                seen_ids.add(cid)
                if require_hash:
                    prev = self.claim(cid)
                    if prev.get("retracted"):
                        raise EvidenceError(f"{cid} 已撤回，不能更新")
                    expected = expected_hashes.get(cid) if expected_hashes is not None else item_hash
                    if not expected:
                        raise EvidenceError(f"更新主张 {cid} 需要当前哈希（--hash 或条目中的 hash）")
                    cur = content_hash(prev)
                    if expected != cur:
                        raise EvidenceError(f"{cid} 的哈希不符（当前 {cur[:12]}，提供 {str(expected)[:12]}）：请先重新读取主张")
                    if "created" in prev:
                        claim.setdefault("created", prev["created"])
                claim["updated"] = {"by": by, "at": now()}
            validate_claim(claim)
            self.check_paths(claim)
            prepared.append(claim)
        for claim in prepared:
            atomic_write(self.claims_dir / f"{claim['id']}.json",
                         json.dumps(claim, ensure_ascii=False, indent=2) + "\n")
        return [c["id"] for c in prepared]

    def retract(self, cid: str, expected_hash: str, reason: str, by: str) -> dict:
        """软删除主张：保留文件与历史，记录 retracted 时间、理由与署名。"""
        if not (reason or "").strip():
            raise EvidenceError("retract 需要 --reason")
        if not (by or "").strip():
            raise EvidenceError("retract 需要 --by")
        with self.locked():
            claim = self.claim(cid)
            if claim.get("retracted"):
                raise EvidenceError(f"{cid} 已撤回")
            cur = content_hash(claim)
            if expected_hash != cur:
                raise EvidenceError(f"{cid} 的哈希不符（当前 {cur[:12]}，提供 {str(expected_hash)[:12]}）：请先重新读取主张")
            at = now()
            claim["retracted"] = {"at": at, "reason": reason.strip(), "by": by.strip()}
            claim["updated"] = {"by": by.strip(), "at": at}
            atomic_write(self.claims_dir / f"{cid}.json",
                         json.dumps(claim, ensure_ascii=False, indent=2) + "\n")
            return claim

    def append(self, records: list[dict]) -> list[dict]:
        """校验后追加核实记录（整批校验，任何一条不合法则不写）。hash 必须等于主张的当前哈希。"""
        from .bindings import Bindings, data_items
        from .xref import XrefChecker, xref_items

        with self.locked():
            current: dict[str, str] = {}
            english: dict[str, str] = {}
            bindings = {}
            xrefs = XrefChecker(self)
            checks = {}
            ready = []
            for rec in records:
                rec = {k: v for k, v in rec.items() if v not in (None, "")}
                cid = rec.get("claim", "")
                if cid not in current:
                    claim = self.claim(cid)
                    if claim.get("retracted"):
                        raise EvidenceError(f"{cid} 已撤回，不能追加核实记录")
                    current[cid] = content_hash(claim)
                    english[cid] = en_hash(claim)
                    if data_items(claim):
                        doc = claim.get("doc", "main")
                        if doc not in bindings:
                            bindings[doc] = Bindings(self, self.read_rows(doc) if self.read_rows else None, doc)
                        checks[cid] = bindings[doc].check(claim)
                    if xref_items(claim) and self.read_doc:
                        xcheck = xrefs.check(claim)
                        if not xcheck["ok"]:
                            checks[cid] = xcheck
                kind = rec.get("kind")
                if kind not in VERDICTS:
                    raise EvidenceError(f"kind 只能是 ai / tool / author：{kind}")
                if rec.get("verdict") not in VERDICTS[kind]:
                    raise EvidenceError(f"{kind} 的结论只能是 {' / '.join(VERDICTS[kind])}：{rec.get('verdict')}")
                if rec.get("hash") != current[cid]:  # 新记录一律按当前版本（v3）
                    raise EvidenceError(f"{cid} 的哈希不是当前内容（当前 {current[cid][:12]}，记录 "
                                        f"{str(rec.get('hash'))[:12]}）：请先重新读取主张")
                if kind == "ai" and not rec.get("model"):
                    raise EvidenceError(f"{cid}：AI 签名必须写 model")
                if kind == "ai" and not rec.get("reason"):
                    raise EvidenceError(f"{cid}：AI 签名必须写 reason")
                if kind == "tool" and not rec.get("tool"):
                    raise EvidenceError(f"{cid}：机械检查必须写 tool")
                if cid in checks:
                    check = checks[cid]
                    if not check["ok"] and rec["verdict"] in ("support", "confirm", "pass"):
                        raise EvidenceError(check["reason"])
                rec.setdefault("at", now())
                rec["hash_v"] = HASH_VERSION
                rec["en_hash"] = english[cid]  # 签名时的英文引文；之后英文变了只提示，不失效
                ready.append(rec)
            with open(self.log, "a", encoding="utf-8") as fh:
                for rec in ready:
                    fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            return ready

    def migrate(self, write: bool = False) -> list[dict]:
        """v2 → v3 哈希迁移：算出应追加的 migration 记录；write=True 时在锁内重算并只追加这些记录。"""
        with self.locked() if write else contextlib.nullcontext():
            plan = migration_plan(self.claims()[0], self.attestations())
            if write and plan:
                with open(self.log, "a", encoding="utf-8") as fh:
                    for rec in plan:
                        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            return plan

    # -- 文件 ----------------------------------------------------------------
    def media_path(self, rel: str) -> Path:
        path = (self.media / rel).resolve()
        if not path.is_relative_to(self.media.resolve()):
            raise EvidenceError(f"图片必须在 paper-session/evidence/ 内：{rel}")
        return path

    def pdf_path(self, rel: str) -> Path:
        path = (self.pdf_base / rel).resolve()
        if not path.is_relative_to(self.pdf_base) or path.suffix.lower() != ".pdf":
            raise EvidenceError(f"PDF 必须在论文目录内：{rel}")
        return path

    def check_paths(self, claim: dict) -> None:
        for item in claim.get("evidence") or []:
            if item.get("file") and item.get("kind") == "image":
                self.media_path(item["file"])
            pdf = (item.get("source") or {}).get("pdf")
            if pdf:
                self.pdf_path(pdf)


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def validate_claim(claim: dict) -> None:
    if not isinstance(claim, dict):
        raise EvidenceError("主张必须是 JSON 对象")
    if claim.get("schema", SCHEMA) != SCHEMA:
        raise EvidenceError(f"schema 必须是 {SCHEMA}")
    if claim.get("id") and not CLAIM_ID.match(claim["id"]):
        raise EvidenceError(f"id 形如 c0001：{claim['id']}")
    if claim.get("type") not in TYPES:
        raise EvidenceError(f"type 只能是 {' / '.join(TYPES)}")
    anchor = claim.get("anchor")
    if not isinstance(anchor, dict) or not anchor.get("para"):
        raise EvidenceError("anchor.para 必填")
    quote = anchor.get("quote") or {}
    if not isinstance(quote, dict) or not any(isinstance(v, str) and v for v in quote.values()):
        raise EvidenceError("anchor.quote 至少要有一种语言的引文（键为论文声明的语言代码，如 zh、en）")
    if not isinstance(anchor.get("cite", []), list):
        raise EvidenceError("anchor.cite 必须是列表")
    if claim.get("retracted") is not None:
        ret = claim["retracted"]
        if not isinstance(ret, dict) or not all(isinstance(ret.get(k), str) and ret[k].strip() for k in ("at", "reason", "by")):
            raise EvidenceError("retracted 必须包含非空的 at、reason、by")
    evidence = claim.get("evidence", [])
    if not isinstance(evidence, list):
        raise EvidenceError("evidence 必须是列表")
    for n, item in enumerate(evidence, 1):
        if not isinstance(item, dict) or item.get("kind") not in EVIDENCE_KINDS:
            raise EvidenceError(f"evidence[{n}].kind 只能是 {' / '.join(EVIDENCE_KINDS)}")
        if item["kind"] == "data" and "ref" in item:
            if not (isinstance(item["ref"], str) and item["ref"] and item.get("rev") and
                    isinstance(item.get("uses"), list) and item["uses"] and
                    all(isinstance(u, dict) and all(u.get(k) for k in ("id", "display", "lang", "unit", "scale"))
                        for u in item["uses"])):
                raise EvidenceError(f"证据 {n} 需要 ref、rev 和已绑定的 uses")
        if item["kind"] == "image" and not (item.get("file") and item.get("sha256")):
            raise EvidenceError(f"evidence[{n}]：图片必须有 file 与 sha256")
        if item["kind"] == "xref":
            doc = item.get("doc")
            if not (isinstance(doc, str) and doc.strip()):
                raise EvidenceError(f"evidence[{n}]：xref 必须有 doc")
            label, para = item.get("label"), item.get("para")
            has_label = isinstance(label, str) and bool(label.strip())
            has_para = isinstance(para, str) and bool(para.strip())
            if not (has_label or has_para):
                raise EvidenceError(f"evidence[{n}]：xref 必须有 label 或 para")
            if label is not None and not has_label:
                raise EvidenceError(f"evidence[{n}]：xref.label 必须是非空字符串")
            if para is not None and not has_para:
                raise EvidenceError(f"evidence[{n}]：xref.para 必须是非空字符串")
            if item.get("note") is not None and not isinstance(item["note"], str):
                raise EvidenceError(f"evidence[{n}]：xref.note 必须是字符串")


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------


def summarize(claim: dict, records: list[dict], texts: dict[str, dict[str, str]] | None = None) -> dict:
    """主张的当前哈希、各类有效记录与状态。texts（段落 → 语言 → 文字）给出时检查引文是否仍在段中。"""
    current = content_hash(claim)
    mine = [r for r in records if r.get("claim") == claim["id"]]
    accepted = accepted_hashes(claim, mine)
    valid = [r for r in mine if record_current(r, accepted) and r.get("kind") != "migration"]
    stale = [r for r in mine if not record_current(r, accepted) and r.get("kind") == "ai"]
    ai = [r for r in valid if r.get("kind") == "ai"]
    tool = [r for r in valid if r.get("kind") == "tool"]
    latest_by_model: dict[str, dict] = {}
    for rec in sorted(ai, key=lambda r: r.get("at", "")):
        latest_by_model[rec["model"]] = rec
    author_recs = sorted((r for r in valid if r.get("kind") == "author"), key=lambda r: r.get("at", ""))
    author = author_recs[-1] if author_recs and author_recs[-1].get("verdict") != "revoke" else None
    verdicts = {r["verdict"] for r in latest_by_model.values()}
    if claim.get("retracted"):
        status = "retracted"
    elif author and author["verdict"] == "reject":
        status = "author-rejected"
    elif not latest_by_model:
        status = "stale" if stale else "unverified"
    elif verdicts != {"support"}:
        status = "disputed"
    elif author and author["verdict"] == "confirm":
        status = "verified"
    else:
        status = "awaiting-author"
    anchors = {}
    anchor = claim.get("anchor") or {}
    if texts is not None:
        para = texts.get(anchor.get("para"), {})
        for lang, quote in (anchor.get("quote") or {}).items():
            if quote:
                anchors[lang] = find_quote(para.get(lang, ""), quote)
    primary = next(iter(primary_quote(claim)), "zh")
    # 英文只作提示：签名后英文引文改过 → 已变；英文引文不在英文段中 → 未同步。都不影响状态与签名。
    signed_en = {r.get("en_hash") for r in valid if r.get("kind") in ("ai", "author") and "en_hash" in r}
    en_changed = bool(signed_en - {en_hash(claim)}) if primary == "zh" else False
    en_unsynced = primary == "zh" and anchors.get("en") is False
    en_hint = "英文引文已变" if en_changed else ("英文未同步" if en_unsynced else "")
    return {
        "hash": current,
        "hash_v": HASH_VERSION,
        "accepted": sorted(accepted[2] | accepted[3]),  # 历史记录按这些哈希仍算当前内容（v2 与迁移登记的旧哈希）
        "status": status,
        "status_name": STATUS_NAMES[status],
        "unanchored": anchors.get(primary) is False,
        "anchors": anchors,
        "en_changed": en_changed,
        "en_unsynced": en_unsynced,
        "en_hint": en_hint,
        "ai": sorted(ai, key=lambda r: r.get("at", "")),
        "ai_latest": latest_by_model,
        "tool": tool,
        "author": author,
        "author_history": [r for r in mine if r.get("kind") == "author"],
        "stale": stale,
    }


def select_claims(data, store, *, status=None, claim=None, para=None, unsigned_by=None):
    """对 payload 筛选，供列表投影和独立核验共用。"""
    items = data["claims"]
    if status == "unanchored":
        items = [c for c in items if c["check"]["unanchored"]]
    elif status:
        items = [c for c in items if c["check"]["status"] == status]
    if claim:
        ids = set(claim.split(","))
        items = [c for c in items if c["id"] in ids]
    if para:
        paras = set(para.split(","))
        items = [c for c in items if c["anchor"]["para"] in paras]
    if unsigned_by:
        records = store.attestations()
        items = [c for c in items if not any(r.get("claim") == c["id"] and r.get("kind") == "ai" and
                                             r.get("model") == unsigned_by and r.get("hash") in c["check"]["accepted"]
                                             for r in records)]
    return items


def payload(store: EvidenceStore, rows: list[dict] | None, doc: str | None = None, blind: bool = False,
            include_retracted: bool = False) -> dict:
    from .bindings import Bindings, data_items
    from .xref import XrefChecker, xref_items

    claims, errors = store.claims()
    doc_id = doc or "main"
    bindings = Bindings(store, rows, doc_id)
    seed = {doc_id: {"document": {"id": doc_id}, "rows": rows}} if rows is not None and store.read_doc is None else None
    xrefs = XrefChecker(store, docs=seed)
    records = store.attestations()
    texts = para_texts(rows) if rows is not None else None
    out = []
    counts: dict[str, int] = {}
    for claim in claims:
        if doc and claim.get("doc", "main") != doc:
            continue
        retracted = bool(claim.get("retracted"))
        if retracted and not include_retracted:
            continue
        info = summarize(claim, records, texts)
        if not retracted:
            if data_items(claim):
                check = bindings.check(claim)
                info["data"] = check
                if not check["ok"] or info["unanchored"]:
                    info.update(status="stale", status_name="无法校验" if check.get("unavailable") else "已失效",
                                accepted=[], unanchored=info["unanchored"] or check.get("unanchored", False))
            if xref_items(claim):
                xcheck = xrefs.check(claim)
                info["xref"] = xcheck
                if not xcheck["ok"]:
                    info.update(status="stale", status_name="引用目标不存在", accepted=[])
        if blind:
            info.update(ai=[], ai_latest={}, stale=[], tool=[], author=None, author_history=[],
                        status="retracted" if retracted else "blind",
                        status_name="已撤回" if retracted else "盲审隐藏",
                        en_changed=False, en_hint="英文未同步" if info["en_unsynced"] else "")
        else:
            counts[info["status"]] = counts.get(info["status"], 0) + 1
        if info["unanchored"] and not retracted:
            counts["unanchored"] = counts.get("unanchored", 0) + 1
        out.append({**claim, "doc": claim.get("doc", "main"), "type_name": TYPE_NAMES[claim["type"]], "check": info})
    return {"claims": out, "counts": counts, "errors": errors, "statuses": STATUS_NAMES,
            "layout_rules": layout_rules_json()}


# ---------------------------------------------------------------------------
# 机械检查
# ---------------------------------------------------------------------------


def pdf_text(path: Path, page: int | None = None) -> str:
    from ... import tools

    cmd = ["pdftotext"]  # 不用 -layout：双栏版面下按阅读顺序输出
    if page:
        cmd += ["-f", str(page), "-l", str(page)]
    cmd += [str(path), "-"]
    result = tools.run("evidence", cmd, timeout=120)
    return result.stdout


def _loose(text: str) -> str:
    """比较摘录与 PDF 文本：去连字符断行、合并空白、统一引号与连字。"""
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff").replace("ﬃ", "ffi")
    text = re.sub(r"[-‐‑‒–]", "", text)  # 连字符与断行连字符一律去掉
    text = re.sub(r"[‘’]", "'", text)
    text = re.sub(r"[“”]", '"', text)
    return re.sub(r"\s+", "", text).lower()


def mechanical_checks(store: EvidenceStore, claim: dict, texts: dict | None = None, *, xrefs=None) -> tuple[bool, list[str]]:
    """摘录是否逐字出现在登记的 PDF（给了页码只查该页）；图片 sha256 是否一致；内部引用目标是否存在；引文是否在段中。"""
    from .xref import XrefChecker, xref_items

    notes: list[str] = []
    ok = True
    checker = xrefs or (XrefChecker(store) if xref_items(claim) else None)
    for n, item in enumerate(claim.get("evidence") or [], 1):
        src = item.get("source") or {}
        if item["kind"] == "xref":
            res = checker.resolve(item, claim.get("doc", "main"))
            if res["ok"]:
                notes.append(f"证据 {n}：内部引用 → {res['display']}")
            else:
                ok = False
                notes.append(f"证据 {n}：{res['reason']}")
            continue
        if item["kind"] == "excerpt" and src.get("pdf") and item.get("original"):
            try:
                path = store.pdf_path(src["pdf"])
            except EvidenceError as exc:
                ok = False
                notes.append(f"证据 {n}：{exc}")
                continue
            if not path.is_file():
                ok = False
                notes.append(f"证据 {n}：本地没有 PDF {src['pdf']}")
                continue
            hay = _loose(pdf_text(path, src.get("page")))
            hit = _loose(item["original"]) in hay
            ok &= hit
            notes.append(f"证据 {n}：摘录{'逐字命中' if hit else '未在'} PDF" + (f" 第 {src['page']} 页" if src.get("page") else "")
                         + ("" if hit else " 中找到"))
        if item["kind"] == "image":
            try:
                path = store.media_path(item["file"])
            except EvidenceError as exc:
                ok = False
                notes.append(f"证据 {n}：{exc}")
                continue
            if not path.is_file():
                ok = False
                notes.append(f"证据 {n}：缺少图片 {item['file']}（可用 evidence crop 重新生成）")
            elif file_sha256(path) != item["sha256"]:
                ok = False
                notes.append(f"证据 {n}：图片 sha256 与记录不一致")
    if texts is not None:
        para_id = claim["anchor"]["para"]
        if para_id not in texts:
            ok = False
            notes.append(f"段落 {para_id} 不在文档 {claim.get('doc', 'main')} 中")
        else:
            info = summarize(claim, [], texts)
            primary = next(iter(primary_quote(claim)), "zh")
            quotes = (claim.get("anchor") or {}).get("quote") or {}
            for lang, hit in info["anchors"].items():
                if hit:
                    continue
                msg = (f"{lang} 引文似为 TeX 源码，请按 `evidence para` 显示的文字写"
                       if has_tex_backslash(quotes.get(lang) or "")
                       else f"{lang} 引文不在段落 {para_id} 中")
                if lang == primary:
                    ok = False
                    notes.append(msg)
                else:  # 英文只作提示，不判不通过
                    notes.append(f"提示：{msg}（英文未同步，不影响结论）")
    return ok, notes


def crop(store: EvidenceStore, pdf_rel: str, page: int, bbox: list[float] | None, dpi: int, out_rel: str) -> dict:
    """用 pdftoppm 把 PDF 某页（可选 bbox，单位为 PDF 点，[x, y, w, h]，原点左上）裁成 PNG，返回图片证据项。"""
    from ... import tools

    pdf = store.pdf_path(pdf_rel)
    out = store.media_path(out_rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["pdftoppm", "-png", "-singlefile", "-r", str(dpi), "-f", str(page), "-l", str(page)]
    if bbox:
        scale = dpi / 72.0
        x, y, w, h = (round(v * scale) for v in bbox)
        cmd += ["-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h)]
    stem = out.with_suffix("")
    tools.run("evidence", cmd + [str(pdf), str(stem)], check=True, timeout=120, text=False)
    return {"kind": "image", "file": out_rel, "sha256": file_sha256(out),
            "crop": {"pdf": pdf_rel, "page": page, "bbox": bbox, "dpi": dpi}}

