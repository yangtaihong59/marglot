"""结构化证据与双重核实（AI 签名 + 作者确认）。

存储（<论文>/evidence/，进 git，便于审查）：
- ``claims/<id>.json``：一条主张一个文件（schema ``paper_review.claim.v1``），含锚点（段落、中英引文、引用键）
  与证据项（原文摘录与翻译、原图、数据来源、图表数据）；
- ``attestations.jsonl``：只追加的核实记录：AI 签名（kind=ai）、机械检查（kind=tool）、作者确认（kind=author）。
  每条记录带被核实内容的哈希（hash_v=2：不含英文引文）；主张或证据一变，哈希不同，旧记录自动失效。
  英文引文变化只作提示（记录里另存 en_hash），不让签名失效。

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

SCHEMA = "paper_review.claim.v1"
TYPES = ("literature", "data", "figure", "other")
TYPE_NAMES = {"literature": "文献主张", "data": "数据", "figure": "图表", "other": "其他"}
EVIDENCE_KINDS = ("excerpt", "image", "data", "figure-data", "note")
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


HASH_VERSION = 2  # v2：英文引文移出哈希（v1 含中英引文）。记录里的 hash_v 标明按哪一版计算。


def primary_quote(claim: dict) -> dict:
    """进哈希的引文：以中文为准；没有中文时才用英文。"""
    quote = (claim.get("anchor") or {}).get("quote") or {}
    if quote.get("zh"):
        return {"zh": quote["zh"]}
    return {"en": quote["en"]} if quote.get("en") else {}


def hash_payload(claim: dict) -> dict:
    """进哈希的内容：哈希版本、类型、复述、中文引文与引用键、全部证据项（去掉备注；图片以 sha256 计）。

    英文引文与段落编号不进哈希：主张核实的是“被引文献说了什么”，以中文锚点和证据为准；英文段落变化只作提示
    （见 en_hash 与 summarize 的 en_hint），不让签名失效。
    """
    anchor = claim.get("anchor") or {}
    return {
        "hash_v": HASH_VERSION,
        "type": claim.get("type"),
        "statement": claim.get("statement") or "",
        "quote": primary_quote(claim),
        "cite": sorted(anchor.get("cite") or []),
        "evidence": [{k: v for k, v in item.items() if k not in ITEM_EXCLUDE} for item in claim.get("evidence") or []],
    }


def content_hash(claim: dict) -> str:
    text = json.dumps(hash_payload(claim), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def _norm(text: str, drop: bool) -> str:
    return re.sub(r"\s+", "" if drop else " ", text).strip()


def find_quote(text: str, quote: str) -> bool:
    if not quote or not quote.strip():
        return False
    return any(_norm(quote, drop) in _norm(text, drop) for drop in (False, True))


def para_texts(rows: list[dict]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.get("type") != "block" or row.get("deleted"):
            continue
        for lang in ("zh", "en"):
            payload = row.get(lang)
            if payload:
                out.setdefault(row["id"], {})[lang] = flatten_html(payload.get("html", ""))[0]
    return out


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------


class EvidenceStore:
    """一篇论文的证据库。root = <论文>/evidence；media = <论文>/paper-session/evidence；pdf_base = 论文目录（只读）。"""

    def __init__(self, paper_dir: Path, pdf_base: Path | None = None):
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

    def save_claims(self, claims: list[dict], by: str = "") -> list[str]:
        """新增（无 id）或覆盖（有 id）主张；先全部校验再写。返回 id 列表。"""
        with self.locked():
            self.claims_dir.mkdir(parents=True, exist_ok=True)
            existing = [int(p.stem[1:]) for p in self.claims_dir.glob("c*.json") if CLAIM_ID.match(p.stem)]
            next_no = max(existing, default=0) + 1
            prepared = []
            for claim in claims:
                claim = dict(claim)
                claim.setdefault("schema", SCHEMA)
                if not claim.get("id"):
                    claim["id"] = f"c{next_no:04d}"
                    next_no += 1
                    claim.setdefault("created", {"by": by, "at": now()})
                else:
                    claim["updated"] = {"by": by, "at": now()}
                validate_claim(claim)
                self.check_paths(claim)
                prepared.append(claim)
            for claim in prepared:
                atomic_write(self.claims_dir / f"{claim['id']}.json",
                             json.dumps(claim, ensure_ascii=False, indent=2) + "\n")
            return [c["id"] for c in prepared]

    def append(self, records: list[dict]) -> list[dict]:
        """校验后追加核实记录（整批校验，任何一条不合法则不写）。hash 必须等于主张的当前哈希。"""
        with self.locked():
            current: dict[str, str] = {}
            english: dict[str, str] = {}
            ready = []
            for rec in records:
                rec = {k: v for k, v in rec.items() if v not in (None, "")}
                cid = rec.get("claim", "")
                if cid not in current:
                    claim = self.claim(cid)
                    current[cid] = content_hash(claim)
                    english[cid] = en_hash(claim)
                kind = rec.get("kind")
                if kind not in VERDICTS:
                    raise EvidenceError(f"kind 只能是 ai / tool / author：{kind}")
                if rec.get("verdict") not in VERDICTS[kind]:
                    raise EvidenceError(f"{kind} 的结论只能是 {' / '.join(VERDICTS[kind])}：{rec.get('verdict')}")
                if rec.get("hash") != current[cid]:
                    raise EvidenceError(f"{cid} 的哈希不是当前内容（当前 {current[cid][:12]}，记录 "
                                        f"{str(rec.get('hash'))[:12]}）：请先重新读取主张")
                if kind == "ai" and not rec.get("model"):
                    raise EvidenceError(f"{cid}：AI 签名必须写 model")
                if kind == "ai" and not rec.get("reason"):
                    raise EvidenceError(f"{cid}：AI 签名必须写 reason")
                if kind == "tool" and not rec.get("tool"):
                    raise EvidenceError(f"{cid}：机械检查必须写 tool")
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
    if not isinstance(quote, dict) or not any((quote.get("zh"), quote.get("en"))):
        raise EvidenceError("anchor.quote 至少要有 zh 或 en 之一")
    if not isinstance(anchor.get("cite", []), list):
        raise EvidenceError("anchor.cite 必须是列表")
    evidence = claim.get("evidence", [])
    if not isinstance(evidence, list):
        raise EvidenceError("evidence 必须是列表")
    for n, item in enumerate(evidence, 1):
        if not isinstance(item, dict) or item.get("kind") not in EVIDENCE_KINDS:
            raise EvidenceError(f"evidence[{n}].kind 只能是 {' / '.join(EVIDENCE_KINDS)}")
        if item["kind"] == "image" and not (item.get("file") and item.get("sha256")):
            raise EvidenceError(f"evidence[{n}]：图片必须有 file 与 sha256")


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------


def summarize(claim: dict, records: list[dict], texts: dict[str, dict[str, str]] | None = None) -> dict:
    """主张的当前哈希、各类有效记录与状态。texts（段落 → 语言 → 文字）给出时检查引文是否仍在段中。"""
    current = content_hash(claim)
    mine = [r for r in records if r.get("claim") == claim["id"]]
    valid = [r for r in mine if r.get("hash") == current]
    stale = [r for r in mine if r.get("hash") != current and r.get("kind") == "ai"]
    ai = [r for r in valid if r.get("kind") == "ai"]
    tool = [r for r in valid if r.get("kind") == "tool"]
    latest_by_model: dict[str, dict] = {}
    for rec in sorted(ai, key=lambda r: r.get("at", "")):
        latest_by_model[rec["model"]] = rec
    author_recs = sorted((r for r in valid if r.get("kind") == "author"), key=lambda r: r.get("at", ""))
    author = author_recs[-1] if author_recs and author_recs[-1].get("verdict") != "revoke" else None
    verdicts = {r["verdict"] for r in latest_by_model.values()}
    if author and author["verdict"] == "reject":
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


def payload(store: EvidenceStore, rows: list[dict] | None, doc: str | None = None, blind: bool = False) -> dict:
    claims, errors = store.claims()
    records = store.attestations()
    texts = para_texts(rows) if rows is not None else None
    out = []
    counts: dict[str, int] = {}
    for claim in claims:
        if doc and claim.get("doc", "main") != doc:
            continue
        info = summarize(claim, records, texts)
        if blind:
            info.update(ai=[], ai_latest={}, stale=[], tool=[], author=None, author_history=[],
                        status="blind", status_name="盲审隐藏", en_changed=False,
                        en_hint="英文未同步" if info["en_unsynced"] else "")
        else:
            counts[info["status"]] = counts.get(info["status"], 0) + 1
        if info["unanchored"]:
            counts["unanchored"] = counts.get("unanchored", 0) + 1
        out.append({**claim, "doc": claim.get("doc", "main"), "type_name": TYPE_NAMES[claim["type"]], "check": info})
    return {"claims": out, "counts": counts, "errors": errors, "statuses": STATUS_NAMES}


# ---------------------------------------------------------------------------
# 机械检查
# ---------------------------------------------------------------------------


def pdf_text(path: Path, page: int | None = None) -> str:
    import subprocess

    cmd = ["pdftotext"]  # 不用 -layout：双栏版面下按阅读顺序输出
    if page:
        cmd += ["-f", str(page), "-l", str(page)]
    cmd += [str(path), "-"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    return result.stdout


def _loose(text: str) -> str:
    """比较摘录与 PDF 文本：去连字符断行、合并空白、统一引号与连字。"""
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff").replace("ﬃ", "ffi")
    text = re.sub(r"[-‐‑‒–]", "", text)  # 连字符与断行连字符一律去掉
    text = re.sub(r"[‘’]", "'", text)
    text = re.sub(r"[“”]", '"', text)
    return re.sub(r"\s+", "", text).lower()


def mechanical_checks(store: EvidenceStore, claim: dict, texts: dict | None = None) -> tuple[bool, list[str]]:
    """摘录是否逐字出现在登记的 PDF（给了页码只查该页）；图片 sha256 是否一致；引文是否在段中。"""
    notes: list[str] = []
    ok = True
    for n, item in enumerate(claim.get("evidence") or [], 1):
        src = item.get("source") or {}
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
        info = summarize(claim, [], texts)
        primary = next(iter(primary_quote(claim)), "zh")
        for lang, hit in info["anchors"].items():
            if hit:
                continue
            if lang == primary:
                ok = False
                notes.append(f"{lang} 引文不在段落 {claim['anchor']['para']} 中")
            else:  # 英文只作提示，不判不通过
                notes.append(f"提示：{lang} 引文不在段落 {claim['anchor']['para']} 中（英文未同步，不影响结论）")
    return ok, notes


def crop(store: EvidenceStore, pdf_rel: str, page: int, bbox: list[float] | None, dpi: int, out_rel: str) -> dict:
    """用 pdftoppm 把 PDF 某页（可选 bbox，单位为 PDF 点，[x, y, w, h]，原点左上）裁成 PNG，返回图片证据项。"""
    import subprocess

    pdf = store.pdf_path(pdf_rel)
    out = store.media_path(out_rel)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["pdftoppm", "-png", "-singlefile", "-r", str(dpi), "-f", str(page), "-l", str(page)]
    if bbox:
        scale = dpi / 72.0
        x, y, w, h = (round(v * scale) for v in bbox)
        cmd += ["-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h)]
    stem = out.with_suffix("")
    subprocess.run(cmd + [str(pdf), str(stem)], check=True, capture_output=True, timeout=120)
    return {"kind": "image", "file": out_rel, "sha256": file_sha256(out),
            "crop": {"pdf": pdf_rel, "page": page, "bbox": bbox, "dpi": dpi}}

