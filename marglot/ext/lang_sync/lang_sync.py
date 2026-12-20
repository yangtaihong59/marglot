#!/usr/bin/env python3
"""论文逐段 N 方对等同步门禁；仅依赖 Python 3.10+ 标准库，可单文件分发。

不规定源语言：状态文件 SYNC.json（schema paper.lang_sync.v2）为每段记一份“对齐记录”，
即上次确认各语言说的是同一件事时各语言的指纹；当前指纹与之比较，得出谁动过。

子命令：status / tasks / align / check / mark / import-v1。
退出码：0 通过，1 有告警（或存在未同步段），2 参数、文件或 Git 操作错误。
指纹与解析规则沿用 zh_en_sync.py：去 TeX 注释、折叠空白、去首尾空白、UTF-8、sha1 前 8 位；
编号行上的 zh= 等元数据不计入指纹（指纹只算编号行之后的正文）。
"""

from __future__ import annotations

import argparse
import csv
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

SCHEMA = "paper.lang_sync.v2"
V1_SCHEMA = "paper.zh_en_sync.v1"
STATE_NAME = "SYNC.json"
TAG_PREFIX = "lang-sync/"
MARKER = re.compile(r"^\s*%%¶\s+(\S+)(.*?)\s*$")
INPUT = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
REF = re.compile(r"\\(ref|eqref|label|cite(?:p|t|alp|author|year)?)(?:\*)?\s*(?:\[[^\]]*\]\s*)*\{([^{}]+)\}")
LANG_CODE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")

# 各语言的最小规则表；--lang-rules <json> 按语言逐键覆盖。
#   decimal   小数点；"," 时先把千分位去掉再把 3,5 改成 3.5，再交给统一的数字提取
#   thousands 千分位写法（仅 decimal 为 "," 的语言使用；"." 小数点语言沿用 zh_en_sync 的逗号/空格千分位）
#   term_match 术语匹配方式：substring（逐字子串，适合汉字）/ english（英文词形变化）/ word（词边界+复数 s/es）
#   units     额外的单位词 -> 换算到基本单位的系数（字符串）
DEFAULT_RULES: dict[str, dict] = {
    "zh": {"decimal": ".", "thousands": [","], "term_match": "substring", "units": {}},
    "en": {"decimal": ".", "thousands": [","], "term_match": "english", "units": {}},
    "es": {
        "decimal": ",",
        "thousands": [".", " "],
        "term_match": "word",
        "units": {"segundos": "1", "segundo": "1", "minutos": "60", "minuto": "60", "horas": "3600", "hora": "3600", "metros": "1", "metro": "1"},
    },
}
FALLBACK_RULE = {"decimal": ".", "thousands": [","], "term_match": "word", "units": {}}


# ---------------------------------------------------------------- 指纹与解析（复制自 zh_en_sync.py）
def uncomment(text: str) -> str:
    """移除非转义的 TeX 注释，保留换行与 \\%。"""
    lines = []
    for line in text.splitlines():
        for match in re.finditer("%", line):
            prefix = line[: match.start()]
            if (len(prefix) - len(prefix.rstrip("\\"))) % 2 == 0:
                line = prefix
                break
        lines.append(line)
    return "\n".join(lines)


def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", uncomment(text)).strip()


def fingerprint(text: str) -> str:
    return hashlib.sha1(normalized(text).encode("utf-8")).hexdigest()[:8]


@dataclass
class Paragraph:
    id: str
    file: str
    line: int
    body: str
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def sha(self) -> str:
        return fingerprint(self.body)


def warning(code: str, id: str = "", **details: object) -> dict:
    return {"code": code, "id": id, **details}


def parse_file(path: str, text: str) -> tuple[list[Paragraph], list[dict]]:
    """编号块从编号行后起，到下一个编号行（或文件末尾）之前。"""
    lines = text.splitlines(keepends=True)
    starts = [(i, m) for i, line in enumerate(lines) if (m := MARKER.match(line))]
    paragraphs = []
    warnings = []
    for pos, (i, marker) in enumerate(starts):
        end = starts[pos + 1][0] if pos + 1 < len(starts) else len(lines)
        metadata = {}
        for token in marker[2].split():
            if "=" not in token:
                warnings.append(warning("invalid_marker", marker[1], file=path, line=i + 1))
                continue
            key, value = token.split("=", 1)
            metadata[key] = value
        body = "".join(lines[i + 1 : end])
        p = Paragraph(marker[1], path, i + 1, body, metadata)
        paragraphs.append(p)
        if not normalized(body):
            warnings.append(warning("empty_paragraph", p.id, file=path, line=i + 1))
    active = path not in ("main.tex", "supplementary.tex")
    marked = False
    new_block = True
    consumed = False
    math_depth = 0
    for i, raw in enumerate(lines):
        line = uncomment(raw).strip()
        if "\\begin{document}" in line:
            active = True
        if not active:
            continue
        if MARKER.match(raw):
            marked, consumed, new_block = True, False, True
            continue
        math_depth += len(re.findall(r"\\begin\{(?:equation\*?|align\*?|gather\*?|multline\*?|tabular\*?)\}", line))
        if line and math_depth == 0:
            # 漏标检查：汉字、拉丁字母（含西语重音字母）开头的正文行
            prose = bool(re.match(r"[A-Za-z\u00c0-\u024f\u3400-\u9fff]|\\(?:emph|textbf|textit|caption|footnote)\b", line))
            if prose and new_block:
                if not marked or consumed:
                    warnings.append(warning("missing_marker", file=path, line=i + 1))
                consumed, new_block = True, False
        math_depth -= len(re.findall(r"\\end\{(?:equation\*?|align\*?|gather\*?|multline\*?|tabular\*?)\}", line))
        if not line:
            new_block = True
    return paragraphs, warnings


@dataclass
class Document:
    paragraphs: list[Paragraph]
    warnings: list[dict]
    files: list[str]

    @property
    def by_id(self) -> dict[str, Paragraph]:
        return {p.id: p for p in self.paragraphs}


def load_document(files: dict[str, str]) -> Document:
    parsed = {}
    warnings = []
    seen = set()
    for path, text in sorted(files.items()):
        parsed[path], found = parse_file(path, text)
        warnings.extend(found)
        for p in parsed[path]:
            if p.id in seen:
                warnings.append(warning("duplicate_id", p.id, file=path, line=p.line))
            seen.add(p.id)
    ordered = []
    visited = set()

    def visit(path: str) -> None:
        if path in visited:
            return
        visited.add(path)
        paragraphs = {p.line: p for p in parsed[path]}
        for i, line in enumerate(files[path].splitlines(), 1):
            if i in paragraphs:
                ordered.append(paragraphs[i])
            for match in INPUT.finditer(uncomment(line)):
                target = match[1].removeprefix("./")
                target = target if target.endswith(".tex") else target + ".tex"
                if target in parsed:
                    visit(target)

    if "main.tex" in files:
        visit("main.tex")
    else:
        warnings.append(warning("missing_main", file="main.tex"))
    for path in sorted(files):
        visit(path)
    if not ordered:
        warnings.append(warning("no_paragraphs"))
    return Document(ordered, warnings, sorted(files))


def lang_files(base: Path, include_supp: bool) -> dict[str, str]:
    paths = [base / "main.tex", *sorted((base / "sections").glob("*.tex"))]
    if include_supp:
        paths += [base / "supplementary.tex", *sorted((base / "supp").glob("*.tex"))]
    return {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8") for p in paths if p.is_file()}


# ---------------------------------------------------------------- 项目布局
@dataclass
class Layout:
    root: Path
    dirs: dict[str, Path]  # 语言 -> 目录（保持顺序）
    state: Path
    glossary: Path
    rules: dict[str, dict]

    @property
    def langs(self) -> list[str]:
        return list(self.dirs)

    @property
    def include_supp(self) -> bool:
        return any((d / "supplementary.tex").is_file() for d in self.dirs.values())

    def rule(self, lang: str) -> dict:
        return {**FALLBACK_RULE, **self.rules.get(lang, {})}

    def documents(self) -> dict[str, Document]:
        supp = self.include_supp
        return {lang: load_document(lang_files(d, supp)) for lang, d in self.dirs.items()}


def build_layout(args: argparse.Namespace) -> Layout:
    root = Path(args.root).resolve()
    dirs: dict[str, Path] = {}
    for item in getattr(args, "lang_dir", None) or []:
        lang, sep, path = item.partition("=")
        if not sep or not lang.strip() or not path.strip():
            raise ValueError(f"--lang-dir 需要 语言=路径：{item}")
        p = Path(path)
        dirs[lang.strip()] = (p if p.is_absolute() else root / p).resolve()
    if not dirs:
        base = root / "langs"
        if base.is_dir():
            dirs = {d.name: d.resolve() for d in sorted(base.iterdir()) if (d / "main.tex").is_file()}
    if getattr(args, "langs", None):
        wanted = [s.strip() for s in args.langs.split(",") if s.strip()]
        missing = [s for s in wanted if s not in dirs]
        if missing:
            raise ValueError(f"--langs 中的语言没有目录：{missing}")
        dirs = {s: dirs[s] for s in wanted}
    if len(dirs) < 2:
        raise ValueError("至少需要两种语言目录（<root>/langs/<lang>/ 或 --lang-dir 语言=路径）")
    for lang, d in dirs.items():
        if not d.is_dir():
            raise ValueError(f"语言目录不存在：{lang}={d}")
    rules = {k: dict(v) for k, v in DEFAULT_RULES.items()}
    if getattr(args, "lang_rules", None):
        extra = json.loads(Path(args.lang_rules).read_text(encoding="utf-8"))
        if not isinstance(extra, dict):
            raise ValueError("--lang-rules 必须是 {语言: {规则}} 的 JSON 对象")
        for lang, rule in extra.items():
            rules[lang] = {**rules.get(lang, {}), **rule}
    state = Path(args.state).resolve() if getattr(args, "state", None) else root / STATE_NAME
    glossary = Path(args.glossary).resolve() if getattr(args, "glossary", None) else root / "glossary.tsv"
    return Layout(root, dirs, state, glossary, rules)


# ---------------------------------------------------------------- git
def git(root: Path, *args: str, env: dict[str, str] | None = None, input: str | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], input=input, text=True, capture_output=True, env=env, check=False
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"Git 失败：{' '.join(args)}")
    return result.stdout.strip()


def repo_of(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel"))


def historical_lang_files(layout: Layout, lang: str, revision: str) -> dict[str, str]:
    base = layout.dirs[lang]
    repo = repo_of(layout.root)
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
    rel = base.resolve().relative_to(repo.resolve()).as_posix()
    prefix = "" if rel == "." else rel + "/"
    paths = git(repo, "ls-tree", "-r", "--name-only", commit, "--", prefix or ".").splitlines()
    supp = layout.include_supp
    files = {}
    for path in paths:
        if not path.startswith(prefix):
            continue
        local = path[len(prefix) :]
        is_main = local == "main.tex" or (local.startswith("sections/") and local.count("/") == 1 and local.endswith(".tex"))
        is_supp = local == "supplementary.tex" or (local.startswith("supp/") and local.count("/") == 1 and local.endswith(".tex"))
        if is_main or (supp and is_supp):
            files[local] = git(repo, "show", f"{commit}:{path}")
    return files


# ---------------------------------------------------------------- 共享内容展开（复制自 zh_en_sync.py）
def table_data(root: Path) -> dict[tuple[str, str], str]:
    rows = {}
    for path in sorted((root / "shared" / "tables").glob("*.tex")):
        text = uncomment(path.read_text(encoding="utf-8"))
        for match in re.finditer(r"\\TDdef\s*\{([^{}]+)\}\s*\{([^{}]+)\}\s*\{", text):
            start, end, depth = match.end(), match.end(), 1
            while end < len(text) and depth:
                if text[end] in "{}" and (end == 0 or text[end - 1] != "\\"):
                    depth += 1 if text[end] == "{" else -1
                end += 1
            if depth:
                raise ValueError(f"TDdef 花括号不完整：{path}")
            key = (match[1], match[2])
            if key in rows:
                raise ValueError(f"TDdef 重复定义：{key}")
            rows[key] = text[start : end - 1]
    return rows


def expand_shared(
    text: str, root: Path, stack: tuple[str, ...] = (), tables: dict[tuple[str, str], str] | None = None
) -> str:
    """只展开 shared/，不递归展开正文/宏定义；不执行 TeX。"""

    def replace(match: re.Match) -> str:
        name = match[1].removeprefix("../").removeprefix("./")
        if not name.startswith("shared/"):
            return ""
        name = name if name.endswith(".tex") else name + ".tex"
        path = (root / name).resolve()
        if not path.is_relative_to((root / "shared").resolve()):
            raise ValueError(f"shared 引用越界：{name}")
        if name in stack:
            raise ValueError(f"shared 循环引用：{name}")
        return expand_shared(path.read_text(encoding="utf-8"), root, (*stack, name), tables)

    expanded = INPUT.sub(replace, uncomment(text))
    calls = re.compile(r"\\TD\s*\{([^{}]+)\}\s*\{([^{}]+)\}")
    if calls.search(expanded):
        tables = table_data(root) if tables is None else tables

        def cells(match: re.Match) -> str:
            key = (match[1], match[2])
            if key not in tables:
                raise ValueError(f"未定义共享表格行：{key}")
            return tables[key]

        expanded = calls.sub(cells, expanded)
    expanded = re.sub(r"\\(?:mref|meq)\s*\{([^{}]+)\}", r"\\ref{M-\1}", expanded)
    expanded = re.sub(r"(\\placeholderfigure(?:wide)?\s*)\{([^{}]+)\}", r"\1{\\label{\2}}", expanded)
    return expanded


def references(text: str) -> dict[str, list[str]]:
    found: dict[str, set[str]] = {key: set() for key in ("ref", "cite", "label", "eqref")}
    for match in REF.finditer(uncomment(text)):
        key = "cite" if match[1].startswith("cite") else match[1]
        found[key].update(s.strip() for s in match[2].split(",") if s.strip())
    return {key: sorted(value) for key, value in found.items()}


BASE_FACTORS = {
    "km": "1000", "cm": "0.01", "mm": "0.001", "m": "1", "ms": "0.001", "us": "0.000001", "µs": "0.000001",
    "s": "1", "min": "60", "h": "3600", "Hz": "1", "kHz": "1000", "MHz": "1000000",
    "千米": "1000", "公里": "1000", "米": "1", "秒": "1", "分钟": "60", "%": "0.01",
}  # fmt: skip


def localize_numbers(text: str, rule: dict) -> str:
    """小数逗号语言：去千分位，再把 3,5 / 3{,}5 改成 3.5，使各语言落到同一数值表示。"""
    if rule.get("decimal", ".") != ",":
        return text
    text = text.replace("{,}", ",")
    seps = [re.escape(s) for s in rule.get("thousands", []) if s != ","] + ["\u00a0", "~"]
    text = re.sub(r"(?<![\d.,])(\d{1,3}(?:(?:" + "|".join(seps) + r")\d{3})+)(?![\d])", lambda m: re.sub(r"\D", "", m[1]), text)
    return re.sub(r"(?<=\d),(?=\d)", ".", text)


def numbers(text: str, rule: dict | None = None) -> list[str]:
    """提取数值集合（沿用 zh_en_sync.numbers），按语言规则先规范化小数/千分位。"""
    rule = rule or FALLBACK_RULE
    factors = {**BASE_FACTORS, **rule.get("units", {})}
    text = unicodedata.normalize("NFKC", uncomment(text)).replace("−", "-")
    text = re.sub(r"(?<![\w$])[23]-D(?![\w$])", " ", text, flags=re.I)
    text = REF.sub("", text)
    text = re.sub(r"\\(?:includegraphics|input|include)(?:\[[^\]]*\])?\{[^{}]*\}", "", text)
    text = localize_numbers(text, rule)
    text = re.sub(r"\\(?:,|;|:|!|quad\b|qquad\b|thinspace\b)", " ", text)
    text = re.sub(r"\\(?:mathrm|textrm|text|operatorname)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:mathrm|textrm)\s+([A-Za-z]+)", r"\1", text)
    text = re.sub(r"\\SI\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1 \2", text)
    text = re.sub(r"(?<=\d)[,，](?=\d{3}(?:\D|$))", "", text)
    text = re.sub(r"(?<=\d)[ ~\u00a0]+(?=\d{3}(?:\D|$))", "", text)
    text = re.sub(r"--+|[–—](?=\d)", " to ", text)
    sci = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:\\times|\\cdot|[×·])\s*10\s*\^\s*\{?\s*([+-]?\d+)\s*\}?")
    text = sci.sub(lambda m: f"{m[1]}e{m[2]}", text)
    text = re.sub(r"\\[A-Za-z]+", " ", text)
    token = re.compile(r"(?<![A-Za-z_\d.])([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?!\d)")
    units = "|".join(sorted(map(re.escape, factors), key=len, reverse=True))
    result = set()
    for match in token.finditer(text):
        tail = text[match.end() :]
        unit = re.match(r"[\s~$-]*(?:\\)?(" + units + r")(?![A-Za-z])", tail)
        if re.match(r"[A-Za-z_]", tail) and not unit and not re.match(r"(?:st|nd|rd|th)\b", tail):
            continue
        try:
            with localcontext() as ctx:
                ctx.prec = 50
                value = Decimal(match[1]) * Decimal(factors[unit[1]] if unit else "1")
                if unit:
                    denominator = re.match(r"\s*/\s*(" + units + r")(?![A-Za-z])", tail[unit.end() :])
                    if denominator:
                        value /= Decimal(factors[denominator[1]])
                result.add(str(value.normalize()) if value else "0")
        except InvalidOperation as exc:
            raise ValueError(f"无法解析数字：{match[1]}") from exc
    return sorted(result)


GREEK = {
    "lambda": "λ", "sigma": "σ", "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "theta": "θ", "mu": "μ", "rho": "ρ", "phi": "φ", "pi": "π", "xi": "ξ", "tau": "τ", "eta": "η", "omega": "ω",
}  # fmt: skip


def shared_symbols(root: Path) -> dict[str, str]:
    path = root / "shared" / "macros.tex"
    if not path.is_file():
        return {}
    symbols = {}
    text = uncomment(path.read_text(encoding="utf-8"))
    for match in re.finditer(r"\\newcommand\s*\{\\([A-Za-z]+)\}\s*\{", text):
        pos, end, depth = match.end(), match.end(), 1
        while end < len(text) and depth:
            if text[end] in "{}" and (end == 0 or text[end - 1] != "\\"):
                depth += 1 if text[end] == "{" else -1
            end += 1
        if depth:
            raise ValueError(f"共享符号宏花括号不完整：{match[1]}")
        greek = re.findall(r"\\(" + "|".join(GREEK) + r")(?![A-Za-z])", text[pos : end - 1])
        if greek:
            symbols[match[1]] = " ".join(GREEK[name] for name in greek)
    return symbols


def visible(text: str, symbols: dict[str, str] | None = None) -> str:
    text = REF.sub("", uncomment(text))
    for name, glyph in {**GREEK, **(symbols or {})}.items():
        text = re.sub(r"\\" + name + r"(?![A-Za-z])", glyph, text)
    text = re.sub(r"\\[A-Za-z]+\*?", "", text)
    text = text.replace("{", " ").replace("}", " ").replace("~", " ")
    text = text.replace("_", " ").replace("^", " ")
    text = text.replace("---", "—").replace("--", "–")
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).casefold()


FUNCTION_WORDS = {"a", "an", "the", "in", "on", "of", "by", "to", "as", "and", "or", "with", "across", "from", "under", "per"}


def term_pattern(phrase: str, mode: str = "english") -> re.Pattern[str]:
    """english：附录 E 的英文词形变化；word：词边界加可选复数 s/es。"""

    def inflections(word: str) -> str:
        variants = {word}
        if len(word) > 2 and word not in FUNCTION_WORDS:
            variants.add(word + "s")
            if word.endswith(("s", "x", "z", "ch", "sh")):
                variants.add(word + "es")
            if word.endswith("y") and word[-2] not in "aeiou":
                variants.update((word[:-1] + "ies", word[:-1] + "ied", word + "ing"))
            elif word.endswith("e"):
                variants.update((word + "d", word[:-1] + "ing"))
                if word.endswith("ie"):
                    variants.add(word[:-2] + "ying")
            else:
                variants.update((word + "ed", word + "ing"))
                if re.search(r"[^aeiou][aeiou][b-df-hj-np-tv-z]$", word):
                    variants.update((word + word[-1] + "ed", word + word[-1] + "ing"))
        return "(?:" + "|".join(sorted(variants, key=lambda v: (-len(v), v))) + ")"

    text = visible(phrase)
    if mode == "word":
        pattern = re.escape(text).replace(r"\ ", r"\s+") + r"(?:e?s)?"
        return re.compile(r"(?<!\w)" + pattern + r"(?!\w)")
    parts = []
    position = 0
    for match in re.finditer(r"[a-z]+", text):
        parts.extend((re.escape(text[position : match.start()]), inflections(match[0])))
        position = match.end()
    parts.append(re.escape(text[position:]))
    pattern = "".join(parts).replace(r"\ ", r"\s+")
    return re.compile(r"(?<!\w)" + pattern + r"(?!\w)")


# ---------------------------------------------------------------- 术语表
LEGACY_HEADERS = {"中文": "zh", "chinese": "zh", "英文": "en", "english": "en", "备注": "note", "note": "note"}


def read_glossary(path: Path) -> tuple[list[str], list[dict]]:
    """多列术语表；表头为语言代码。兼容旧三列表头“中文/英文/备注”（映射为 zh、en、note）。

    返回 (语言列, 条目)；条目 {"cells": {lang: [写法…]}, "note": str}。
    """
    if not path.is_file():
        raise ValueError(f"缺少术语表：{path}")
    header: list[str] | None = None
    entries = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for i, row in enumerate(csv.reader(handle, delimiter="\t"), 1):
            if not row or row[0].startswith("#") or not any(c.strip() for c in row):
                continue
            if header is None:
                names = [LEGACY_HEADERS.get(c.strip().lower(), c.strip()) for c in row]
                if len(row) >= 2 and all(n == "note" or LANG_CODE.match(n) for n in names):
                    header = names
                    continue
                header = ["zh", "en", "note"]  # 无表头的旧三列文件
            if len(row) > len(header):
                raise ValueError(f"glossary.tsv:{i} 列数 {len(row)} 超过表头 {len(header)}")
            row = row + [""] * (len(header) - len(row))
            cells, note = {}, ""
            for name, cell in zip(header, row, strict=True):
                if name == "note":
                    note = cell.strip()
                    continue
                alts = [a.strip() for a in re.split(r"\s*\|\s*", cell.strip())] if cell.strip() else []
                if any(not a for a in alts):
                    raise ValueError(f"glossary.tsv:{i} 可接受写法不能为空")
                if alts:
                    cells[name] = alts
            entries.append({"cells": cells, "note": note, "line": i})
    langs = [h for h in (header or []) if h != "note"]
    return langs, entries


# ---------------------------------------------------------------- 状态文件
def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_state(path: Path) -> dict:
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema") == V1_SCHEMA:
        raise ValueError(f"{path} 是旧版 {V1_SCHEMA}，请先运行 import-v1 生成 v2 状态")
    if state.get("schema") != SCHEMA:
        raise ValueError(f"{path} 的 schema 不支持：{state.get('schema')}")
    return state


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_state(path: Path, state: dict) -> None:
    write_text(path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------- 状态判定（设计稿 §7.1）
SEVERITY = ["synced", "behind", "ahead", "unaligned", "diverged", "missing", "deleted_in", "retired"]


def paragraph_status(
    id: str, cur: dict[str, Paragraph], record: dict | None, langs: list[str]
) -> dict:
    """返回 {"status": 总状态, "langs": {语言: 状态}}。

    语言状态：synced / ahead / behind / diverged / missing / deleted_in / unaligned。
    unaligned 是设计稿 §7.1 表格没有覆盖的情形：各语言都有这一段，但没有对齐记录
    （或记录里缺该语言）——尚未首次对齐；退出码上与未同步等同。
    """
    agreed = (record or {}).get("agreed", {})
    present = {l for l in langs if l in cur}
    if not present:
        return {"status": "retired", "langs": {}}
    per: dict[str, str] = {}
    changed = []
    for lang in langs:
        if lang not in cur:
            per[lang] = "deleted_in" if lang in agreed else "missing"
        elif lang not in agreed:
            per[lang] = "unaligned"
        elif cur[lang].sha != agreed[lang]:
            changed.append(lang)
    aligned_present = [l for l in present if l in agreed]
    if len(changed) == 1:
        per[changed[0]] = "ahead"
    elif len(changed) >= 2:
        for lang in changed:
            per[lang] = "diverged"
    for lang in aligned_present:
        if lang not in per:
            per[lang] = "behind" if changed else "synced"
    status = max(per.values(), key=SEVERITY.index)
    # 有一种语言 ahead，另一些缺段/已删时，总状态仍以最严重者为准
    return {"status": status, "langs": per}


def compute_status(layout: Layout, docs: dict[str, Document], state: dict) -> dict:
    langs = layout.langs
    ids: list[str] = []
    for lang in langs:
        for p in docs[lang].paragraphs:
            if p.id not in ids:
                ids.append(p.id)
    records = state.get("paragraphs", {})
    rows = []
    for id in ids:
        cur = {l: docs[l].by_id[id] for l in langs if id in docs[l].by_id}
        info = paragraph_status(id, cur, records.get(id), langs)
        rows.append(
            {
                "id": id,
                "status": info["status"],
                "langs": {
                    l: {"status": s, "sha": cur[l].sha if l in cur else None, "agreed": records.get(id, {}).get("agreed", {}).get(l)}
                    for l, s in info["langs"].items()
                },
                "files": {l: cur[l].file for l in cur},
            }
        )
    # 对齐记录里有、但各语言都已删的段 -> retired（mark 时进入 retired_ids）
    retired_pending = sorted(set(records) - set(ids))
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "schema": "paper.lang_status.v2",
        "langs": langs,
        "baseline": state.get("tag"),
        "counts": counts,
        "paragraphs": rows,
        "retired_pending": retired_pending,
        "unsynced": sum(n for s, n in counts.items() if s != "synced"),
    }


# ---------------------------------------------------------------- check
def majority(values: dict[str, object]) -> tuple[object | None, list[str]]:
    groups: dict[str, list[str]] = {}
    for lang, v in values.items():
        groups.setdefault(json.dumps(v, sort_keys=True, ensure_ascii=False), []).append(lang)
    ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    if len(ordered[0][1]) >= 2 and (len(ordered) == 1 or len(ordered[1][1]) < len(ordered[0][1])):
        top = ordered[0][1]
        return values[top[0]], sorted(l for l in values if l not in top)
    return None, []


def check(layout: Layout) -> dict:
    langs = layout.langs
    docs = layout.documents()
    warnings = [{"language": l, **w} for l in langs for w in docs[l].warnings]
    files = {l: set(docs[l].files) for l in langs}
    for file in sorted(set().union(*files.values()) - set.intersection(*files.values())):
        warnings.append(
            warning("file_mismatch", file=file, present_in=[l for l in langs if file in files[l]], missing_in=[l for l in langs if file not in files[l]])
        )
    idset = {l: set(docs[l].by_id) for l in langs}
    allids = set().union(*idset.values())
    for id in sorted(allids - set.intersection(*idset.values())):
        warnings.append(
            warning("missing_id", id, present_in=[l for l in langs if id in idset[l]], missing_in=[l for l in langs if id not in idset[l]])
        )
    orders = {l: [p.id for p in docs[l].paragraphs] for l in langs}
    if all(idset[l] == idset[langs[0]] for l in langs) and any(orders[l] != orders[langs[0]] for l in langs):
        warnings.append(warning("order_mismatch", orders=orders))
    state = read_state(layout.state)
    for id in sorted(set(state.get("retired_ids", [])) & allids):
        warnings.append(warning("retired_id_reused", id))
    root = layout.root
    tables = table_data(root)
    symbols = shared_symbols(root)
    hints = []
    entries = []
    if layout.glossary.is_file():
        _, entries = read_glossary(layout.glossary)
    else:
        warnings.append(warning("missing_glossary", file=str(layout.glossary)))
    prepared = []
    for e in entries:
        pats = {}
        for lang, alts in e["cells"].items():
            if lang not in langs:
                continue
            mode = layout.rule(lang).get("term_match", "word")
            if mode == "substring":
                pats[lang] = [("sub", visible(a)) for a in alts]
            else:
                pats[lang] = [("re", term_pattern(a, mode)) for a in alts]
        if len(pats) >= 2:
            prepared.append((e, pats))

    def found(lang: str, prepared_alts, text: str) -> bool:
        return any((a in text) if kind == "sub" else a.search(text) for kind, a in prepared_alts)

    for id in sorted(allids, key=lambda i: next((orders[l].index(i) for l in langs if i in idset[l]), 0)):
        have = [l for l in langs if id in idset[l]]
        if len(have) < 2:
            continue
        paras = {l: docs[l].by_id[id] for l in have}
        files_of = {l: p.file for l, p in paras.items()}
        if len(set(files_of.values())) > 1:
            warnings.append(warning("paragraph_file_mismatch", id, files=files_of))
        texts = {l: expand_shared(p.body, root, tables=tables) for l, p in paras.items()}
        nums = {l: numbers(texts[l], layout.rule(l)) for l in have}
        if any(nums[l] != nums[have[0]] for l in have):
            maj, dev = majority(nums)
            warnings.append(warning("number_mismatch", id, values=nums, majority=maj, deviating=dev))
        refs = {l: references(texts[l]) for l in have}
        if any(refs[l] != refs[have[0]] for l in have):
            maj, dev = majority(refs)
            warnings.append(warning("reference_mismatch", id, values=refs, majority=maj, deviating=dev))
        vis = {l: visible(texts[l], symbols) for l in have}
        for entry, pats in prepared:
            relevant = [l for l in have if l in pats]
            if len(relevant) < 2:
                continue
            # 只有每格第一个写法（规范写法）触发；其余写法只用来判断“已出现”
            canonical = [l for l in relevant if found(l, pats[l][:1], vis[l])]
            absent = [l for l in relevant if not found(l, pats[l], vis[l])]
            if canonical and absent:
                present = canonical
                item = dict(
                    present_in=present,
                    missing_in=absent,
                    concept={l: entry["cells"][l] for l in entry["cells"]},
                    required={l: entry["cells"][l] for l in absent},
                )
                # 默认只给提示；备注以 [必需] 开头的条目才算告警（挡 mark）；[泛词] 永远只给提示
                if entry["note"].startswith("[必需]"):
                    warnings.append(warning("terminology", id, **item))
                else:
                    hints.append(warning("terminology_hint", id, **item))
    return {
        "schema": "paper.lang_check.v2",
        "langs": langs,
        "paragraphs": {l: len(docs[l].paragraphs) for l in langs},
        "baseline": state.get("tag"),
        "warnings": warnings,
        "terminology_hints": hints,
    }


# ---------------------------------------------------------------- align
def default_actor() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return "unknown"


def align(layout: Layout, ids: list[str], *, only: str | None, note: str, by: str, langs_scope: list[str] | None, all_: bool) -> dict:
    docs = layout.documents()
    langs = layout.langs
    state = read_state(layout.state) or {"schema": SCHEMA, "langs": langs, "paragraphs": {}, "retired_ids": []}
    if only and not note.strip():
        raise ValueError("--only 必须同时给出 --note（写明为什么这次改动不要求其余语言跟进）")
    if only and only not in langs:
        raise ValueError(f"--only 的语言不在 {langs} 中：{only}")
    if only and langs_scope:
        raise ValueError("--only 与 --langs 不能同时使用")
    if all_:
        ids = [p.id for p in docs[langs[0]].paragraphs if all(p.id in docs[l].by_id for l in langs)]
    if not ids:
        raise ValueError("没有要对齐的段落编号")
    scope = [only] if only else (langs_scope or langs)
    bad = [l for l in scope if l not in langs]
    if bad:
        raise ValueError(f"语言不在稿件语言中：{bad}")
    stamp = now_utc()
    done, retired = [], []
    for id in ids:
        cur = {l: docs[l].by_id[id] for l in langs if id in docs[l].by_id}
        if not cur:
            if id not in state["paragraphs"]:
                raise ValueError(f"编号 {id} 在任何语言中都不存在，也没有对齐记录")
            del state["paragraphs"][id]  # 各语言都已删：编号退役
            state["retired_ids"] = sorted(set(state.get("retired_ids", [])) | {id})
            retired.append(id)
            continue
        absent = [l for l in scope if l not in cur]
        if absent:
            raise ValueError(f"{id} 在 {absent} 中缺失：先补段（或各语言都删除）再对齐")
        record = state["paragraphs"].get(id, {"agreed": {}})
        agreed = dict(record.get("agreed", {}))
        for l in scope:
            agreed[l] = cur[l].sha
        entry = {"agreed": agreed, "at": stamp, "by": by, "note": note}
        if only:
            entry["only"] = only
        state["paragraphs"][id] = entry
        done.append(id)
    state["langs"] = sorted(set(state.get("langs", [])) | set(langs), key=lambda l: langs.index(l) if l in langs else 99)
    write_state(layout.state, state)
    return {"schema": "paper.lang_align.v2", "aligned": done, "retired": retired, "only": only, "state": str(layout.state)}


# ---------------------------------------------------------------- tasks
def tasks(layout: Layout, since: str, to: str | None) -> dict:
    langs = layout.langs
    if to and to not in langs:
        raise ValueError(f"--to 的语言不在 {langs} 中：{to}")
    now = layout.documents()
    old = {l: load_document(historical_lang_files(layout, l, since)) for l in langs}
    state = read_state(layout.state)
    status = {r["id"]: r for r in compute_status(layout, now, state)["paragraphs"]}
    changes: dict[str, dict[str, list[str]]] = {}
    for lang in langs:
        before, after = old[lang], now[lang]
        bc = [p.id for p in before.paragraphs if p.id in after.by_id]
        ac = [p.id for p in after.paragraphs if p.id in before.by_id]
        bpos = {id: i for i, id in enumerate(bc)}
        apos = {id: i for i, id in enumerate(ac)}
        for p in after.paragraphs:
            kinds = []
            o = before.by_id.get(p.id)
            if o is None:
                kinds.append("added")
            else:
                if o.sha != p.sha:
                    kinds.append("modified")
                if bpos[p.id] != apos[p.id] or o.file != p.file:
                    kinds.append("reordered")
            if kinds:
                changes.setdefault(p.id, {})[lang] = kinds
        for p in before.paragraphs:
            if p.id not in after.by_id:
                changes.setdefault(p.id, {})[lang] = ["deleted"]
    targets = [to] if to else langs
    result_tasks = []
    for target in targets:
        items = []
        for id, per in changes.items():
            others = {l: k for l, k in per.items() if l != target}
            if not others:
                continue
            row = status.get(id)
            tstatus = row["langs"].get(target, {}).get("status") if row else None
            items.append(
                {
                    "id": id,
                    "changed": per,
                    "from_langs": sorted(others),
                    "target_changed": target in per,
                    "target_status": tstatus,
                    "before": {l: old[l].by_id[id].body for l in others if id in old[l].by_id},
                    "after": {l: now[l].by_id[id].body for l in others if id in now[l].by_id},
                    "target_now": now[target].by_id[id].body if id in now[target].by_id else None,
                    "target_file": now[target].by_id[id].file if id in now[target].by_id else None,
                }
            )
        result_tasks.append({"to": target, "items": items})
    repo = repo_of(layout.root)
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", since + "^{commit}")
    shared = []
    root_rel = layout.root.resolve().relative_to(repo.resolve()).as_posix()
    prefix = "" if root_rel == "." else root_rel + "/"
    watch = [prefix + "shared", prefix + "glossary.tsv"]
    shared += git(repo, "diff", "--name-only", commit, "--", *watch).splitlines()
    shared += git(repo, "ls-files", "--others", "--exclude-standard", "--", *watch).splitlines()
    return {
        "schema": "paper.lang_tasks.v2",
        "since": since,
        "langs": langs,
        "tasks": result_tasks,
        "shared_or_glossary_changes": sorted(set(shared)),
        "warnings": [
            {"version": v, "language": l, **w}
            for v, docs in (("before", old), ("after", now))
            for l in langs
            for w in docs[l].warnings
        ],
    }


def tasks_markdown(result: dict) -> str:
    lines = ["# 多语言同步待办", "", f"同步点：{result['since']}", ""]
    for group in result["tasks"]:
        lines += [f"# 目标语言：{group['to']}（{len(group['items'])} 段）", ""]
        for t in group["items"]:
            flags = "；".join(f"{l}: {'/'.join(k)}" for l, k in t["changed"].items())
            note = "（目标语言本身也改过）" if t["target_changed"] else ""
            lines += [f"## {t['id']} — {flags}{note}", ""]
            if t["target_file"]:
                lines += [f"文件：`{t['target_file']}`；当前状态：{t['target_status']}", ""]
            for l in t["from_langs"]:
                for label, key in (("改前", "before"), ("改后", "after")):
                    if l in t[key]:
                        lines += [f"{l} {label}：", "", "```tex", t[key][l].rstrip(), "```", ""]
            if t["target_now"] is not None:
                lines += [f"{group['to']} 现文：", "", "```tex", t["target_now"].rstrip(), "```", ""]
            else:
                lines += [f"{group['to']} 现文：（缺此段）", ""]
    if result["shared_or_glossary_changes"]:
        lines += ["## 共用内容/术语表变化（检查所有受影响段落）", "", *[f"- `{p}`" for p in result["shared_or_glossary_changes"]], ""]
    if result["warnings"]:
        lines += ["## 告警", "", *[f"- {json.dumps(w, ensure_ascii=False)}" for w in result["warnings"]], ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- mark
def pdf_pages(path: Path) -> int:
    """读取 TeX 常用 PDF 的页树；不能可靠解析时失败关闭（复制自 zh_en_sync.py）。"""
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or b"/Encrypt" in data:
        raise ValueError(f"PDF 无效或已加密：{path}")
    objects = []
    for match in re.finditer(rb"\b\d+\s+\d+\s+obj\b(.*?)\bendobj\b", data, re.S):
        obj = match[1]
        head = obj.split(b"stream", 1)[0]
        objects.append(head)
        if b"/ObjStm" in head:
            stream = re.search(rb"stream\r?\n(.*?)endstream", obj, re.S)
            if stream is None or b"/FlateDecode" not in head:
                raise ValueError(f"不支持的 PDF 对象流：{path}")
            try:
                objects.append(zlib.decompress(stream[1]))
            except zlib.error as exc:
                raise ValueError(f"PDF 对象流损坏：{path}") from exc
    combined = b"\n".join(objects)
    pages = len(re.findall(rb"/Type\s*/Page\b", combined))
    counts = []
    for body in re.findall(rb"<<[^<>]*?/Type\s*/Pages\b[^<>]*?>>", combined, re.S):
        m = re.search(rb"/Count\s+(\d+)\b", body)
        if m:
            counts.append(int(m[1]))
    if not pages or not counts or max(counts) != pages:
        raise ValueError(f"无法可靠读取 PDF 页树（不支持/损坏/增量更新）：{path}")
    return pages


def recorded_tags(repo: Path, layout: Layout) -> list[str]:
    """同仓各稿件 SYNC.json/SYNC.md 记录过的 lang-sync 标签：编号全仓共享，未落成 git 标签的也不能再分配。"""
    found: set[str] = set()
    states = {*repo.glob("*/manuscript-ieee/" + STATE_NAME), layout.state}
    histories = {*repo.glob("*/manuscript-ieee/SYNC.md"), layout.root / "SYNC.md"}
    for path in sorted(p for p in states if p.is_file()):
        try:
            tag = json.loads(path.read_text(encoding="utf-8")).get("tag")
        except (OSError, ValueError):
            continue
        if isinstance(tag, str):
            found.add(tag)
    for path in sorted(p for p in histories if p.is_file()):
        found.update(re.findall(r"^##\s+(" + re.escape(TAG_PREFIX) + r"\d+)\s*$", path.read_text(encoding="utf-8"), re.M))
    return sorted(t for t in found if re.fullmatch(re.escape(TAG_PREFIX) + r"\d+", t))


def mark(layout: Layout, pdfs: dict[str, str]) -> dict:
    result = check(layout)
    docs = layout.documents()
    state = read_state(layout.state) or {"schema": SCHEMA, "paragraphs": {}, "retired_ids": []}
    st = compute_status(layout, docs, state)
    result["status"] = {k: st[k] for k in ("counts", "unsynced")}
    pdf_info, pdf_warnings = {}, []
    for lang, name in pdfs.items():
        path = Path(name)
        path = path if path.is_absolute() else layout.root / path
        try:
            pdf_info[lang] = {"path": str(path), "pages": pdf_pages(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        except (OSError, ValueError) as exc:
            pdf_info[lang] = {"path": str(path), "pages": None}
            pdf_warnings.append(warning("pdf_unavailable", language=lang, detail=str(exc)))
    result["warnings"] += pdf_warnings
    for row in st["paragraphs"]:
        if row["status"] != "synced":
            result["warnings"].append(warning("not_synced", row["id"], status=row["status"], langs={l: v["status"] for l, v in row["langs"].items()}))
    if result["warnings"]:
        return result
    repo = repo_of(layout.root)
    base = git(repo, "rev-parse", "HEAD")
    tags = git(repo, "tag", "--list", TAG_PREFIX + "*").splitlines() + recorded_tags(repo, layout)
    sequence = max([int(t.rsplit("/", 1)[1]) for t in tags if re.fullmatch(re.escape(TAG_PREFIX) + r"\d+", t)] or [0]) + 1
    tag = f"{TAG_PREFIX}{sequence}"
    stamp = now_utc()
    new_state = dict(state)
    new_state.update(
        {
            "schema": SCHEMA,
            "tag": tag,
            "utc": stamp,
            "base_commit": base,
            "fingerprint_rule": "sha1-8: uncomment; collapse whitespace; strip; UTF-8",
            "langs": layout.langs,
            "pdfs": pdf_info,
        }
    )
    new_state["retired_ids"] = sorted(set(state.get("retired_ids", [])) | set(st["retired_pending"]))
    new_state["paragraphs"] = {k: v for k, v in state.get("paragraphs", {}).items() if k not in st["retired_pending"]}
    write_state(layout.state, new_state)
    history_path = layout.root / "SYNC.md"
    history = history_path.read_text(encoding="utf-8") if history_path.exists() else "# 多语言同步历史\n"
    pages = "；".join(f"{l} {v['pages']} 页" for l, v in pdf_info.items()) or "未记录"
    n_para = len({p.id for d in docs.values() for p in d.paragraphs})
    history += (
        f"\n## {tag}\n\n- UTC：{stamp}\n- 基础提交：`{base}`\n- 语言：{', '.join(layout.langs)}\n- 段落：{n_para}\n"
        f"- PDF 页数：{pages}\n- 门禁：零告警，全部 synced\n"
    )
    write_text(history_path, history)
    # 私有临时 index：不改变用户暂存区与分支，不把 PDF、build 或报告加入 Git。
    with tempfile.TemporaryDirectory(prefix="lang-sync-index-") as temporary:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(temporary) / "index")}
        git(repo, "read-tree", base, env=env)
        repo_r = repo.resolve()
        paths: set[Path] = set()
        for lang, d in layout.dirs.items():
            paths |= {p for p in lang_files_paths(d, layout.include_supp)}
            for pattern in ("*.tex", "*.bib", "latexmkrc"):
                paths |= {p for p in d.glob(pattern) if p.is_file()}
        for pattern in ("*.tex", "*.bib", "latexmkrc"):
            paths |= {p for p in layout.root.glob(pattern) if p.is_file()}
        paths |= {p for p in (layout.root / "shared").rglob("*") if p.is_file()}
        paths |= {p for p in (layout.glossary, layout.state, history_path, layout.root / "sync-config.json") if p.is_file()}
        rels = sorted({p.resolve().relative_to(repo_r).as_posix() for p in paths if p.resolve().is_relative_to(repo_r)})
        git(repo, "add", "--", *rels, env=env)
        tree = git(repo, "write-tree", env=env)
        snapshot = git(repo, "commit-tree", tree, "-p", base, input=f"docs📝(paper): {tag} 稿件同步快照\n")
    git(repo, "tag", "-a", tag, snapshot, "-m", f"多语言同步 {stamp}；{', '.join(layout.langs)}；零告警")
    return {**result, "tag": tag, "snapshot_commit": snapshot, "pdfs": pdf_info}


def lang_files_paths(base: Path, include_supp: bool) -> list[Path]:
    paths = [base / "main.tex", *sorted((base / "sections").glob("*.tex"))]
    if include_supp:
        paths += [base / "supplementary.tex", *sorted((base / "supp").glob("*.tex"))]
    return [p for p in paths if p.is_file()]


# ---------------------------------------------------------------- import-v1
def import_v1(root: Path, output: Path) -> dict:
    """旧布局（英文在 root、中文在 root/zh）+ 旧 SYNC.json（v1）-> v2 状态，只写 output。

    规则：agreed.zh = 英文编号行上的 zh= 值；agreed.en 在旧记录的 zh 指纹等于该 zh= 值时取旧记录的 en，否则取英文现指纹。
    补充规则（对应旧工具的 en-only 豁免）：旧工具认可的有效 en-only 豁免（en-only= 等于英文现指纹、写了
    en-only-reason、旧记录 zh 等于中文现指纹且 zh= 与之相同）-> agreed.en = 英文现指纹，note 记理由。
    只在中英文两边都有的编号上生成记录；只在一边出现的编号保持缺段状态。
    """
    root = root.resolve()
    supp = (root / "zh" / "supplementary.tex").is_file()
    zh = load_document(lang_files(root / "zh", supp))
    en = load_document(lang_files(root, supp))
    old_path = root / STATE_NAME
    old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.is_file() else {}
    if old and old.get("schema") != V1_SCHEMA:
        raise ValueError(f"{old_path} 不是 {V1_SCHEMA}")
    old_par = old.get("paragraphs", {})
    stamp = now_utc()
    paragraphs, notes = {}, {"zh_marker_missing": [], "en_only": [], "kept_old_en": [], "used_current_en": []}
    for p in en.paragraphs:
        z = zh.by_id.get(p.id)
        if z is None:
            continue
        marked = p.metadata.get("zh")
        if not marked:
            notes["zh_marker_missing"].append(p.id)
            continue
        rec = old_par.get(p.id)
        if rec and rec["zh"] == marked:
            en_sha = rec["en"]
            notes["kept_old_en"].append(p.id)
        else:
            en_sha = p.sha
            notes["used_current_en"].append(p.id)
        entry = {"agreed": {"zh": marked, "en": en_sha}, "at": old.get("utc", stamp), "by": "import-v1", "note": ""}
        exempt = p.metadata.get("en-only")
        if exempt and exempt == p.sha and p.metadata.get("en-only-reason") and rec and rec["zh"] == z.sha and marked == z.sha:
            entry["agreed"]["en"] = p.sha
            entry["note"] = p.metadata["en-only-reason"]
            entry["only"] = "en"
            notes["en_only"].append(p.id)
        paragraphs[p.id] = entry
    state = {
        "schema": SCHEMA,
        "langs": ["zh", "en"],
        "tag": old.get("tag"),
        "utc": old.get("utc"),
        "base_commit": old.get("base_commit"),
        "fingerprint_rule": old.get("fingerprint_rule", "sha1-8: uncomment; collapse whitespace; strip; UTF-8"),
        "imported_from": {"schema": V1_SCHEMA, "root": str(root), "at": stamp},
        "paragraphs": paragraphs,
        "retired_ids": sorted(old.get("retired_ids", [])),
    }
    write_state(output, state)
    return {
        "schema": "paper.lang_import.v2",
        "output": str(output),
        "paragraphs": len(paragraphs),
        "zh_marker_missing": notes["zh_marker_missing"],
        "en_only": notes["en_only"],
        "kept_old_en": len(notes["kept_old_en"]),
        "used_current_en": len(notes["used_current_en"]),
        "retired_ids": len(state["retired_ids"]),
    }


# ---------------------------------------------------------------- CLI
def status_text(result: dict, lang: str | None) -> str:
    lines = [f"语言 {', '.join(result['langs'])}；基线 {result['baseline'] or '无'}；" + "，".join(f"{k} {v}" for k, v in sorted(result["counts"].items()))]
    for row in result["paragraphs"]:
        if row["status"] == "synced":
            continue
        if lang and row["langs"].get(lang, {}).get("status") in (None, "synced"):
            continue
        per = " ".join(f"{l}={v['status']}" for l, v in row["langs"].items())
        lines.append(f"{row['id']}\t{row['status']}\t{per}")
    if result["retired_pending"]:
        lines.append("待退役编号（各语言都已删）：" + ", ".join(result["retired_pending"]))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", type=Path, default=Path.cwd(), help="稿件根目录（默认当前目录）")
    common.add_argument("--lang-dir", action="append", metavar="LANG=PATH", help="显式给出语言目录，可重复；默认 <root>/langs/<lang>/")
    common.add_argument("--langs", help="参与的语言，逗号分隔（默认全部发现的语言）")
    common.add_argument("--state", type=Path, help="状态文件（默认 <root>/SYNC.json）")
    common.add_argument("--glossary", type=Path, help="术语表（默认 <root>/glossary.tsv）")
    common.add_argument("--lang-rules", type=Path, help="语言规则 JSON，覆盖内置的 zh/en/es 规则")
    common.add_argument("--json", action="store_true", help="标准输出 JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("status", parents=[common], help="逐段同步状态")
    s.add_argument("--lang", help="只看该语言有待处理的段")
    t = sub.add_parser("tasks", parents=[common], help="按目标语言列出待跟进的段")
    t.add_argument("--since", required=True, help="Git 标签或提交")
    t.add_argument("--to", help="只列该目标语言")
    t.add_argument("--output", type=Path, help="把 Markdown 写到该文件")
    a = sub.add_parser("align", parents=[common], help="把这些段当前的指纹记为对齐记录")
    a.add_argument("ids", nargs="*", help="段落编号")
    a.add_argument("--all", dest="all_", action="store_true", help="对齐所有各语言都有的段")
    a.add_argument("--only", help="只有该语言改了、意思没变：只更新它的指纹（必须带 --note）")
    a.add_argument("--note", default="", help="备注（--only 必填）")
    a.add_argument("--by", default=None, help="对齐人（默认当前用户）")
    c = sub.add_parser("check", parents=[common], help="结构、数字/引用、术语检查")
    m = sub.add_parser("mark", parents=[common], help="零告警且全部 synced 时打快照与标签")
    m.add_argument("--pdf", action="append", metavar="LANG=PATH", help="记录该语言 PDF 页数，可重复")
    i = sub.add_parser("import-v1", help="由旧版 zh-en 同步状态生成 v2 对齐记录")
    i.add_argument("--root", type=Path, required=True, help="旧稿件根（英文在根、中文在 zh/）")
    i.add_argument("--output", type=Path, required=True, help="新 SYNC.json 的写入路径")
    i.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "import-v1":
            result = import_v1(args.root, args.output)
            code = 0
            text = f"已生成 {result['output']}：{result['paragraphs']} 段对齐记录；en-only {len(result['en_only'])}；缺 zh= {len(result['zh_marker_missing'])}"
        else:
            layout = build_layout(args)
            if args.command == "status":
                result = compute_status(layout, layout.documents(), read_state(layout.state))
                code = int(bool(result["unsynced"]))
                text = status_text(result, args.lang)
            elif args.command == "check":
                result = check(layout)
                code = int(bool(result["warnings"]))
                text = f"{'，'.join(f'{l} {n} 段' for l, n in result['paragraphs'].items())}；告警 {len(result['warnings'])}\n" + "\n".join(
                    json.dumps(w, ensure_ascii=False) for w in result["warnings"]
                )
            elif args.command == "tasks":
                result = tasks(layout, args.since, args.to)
                md = tasks_markdown(result)
                if args.output:
                    write_text(args.output, md)
                code = int(bool(result["warnings"]))
                text = md
            elif args.command == "align":
                result = align(
                    layout, args.ids, only=args.only, note=args.note, by=args.by or default_actor(),
                    langs_scope=[s.strip() for s in args.langs.split(",")] if args.langs else None, all_=args.all_,
                )  # fmt: skip
                code = 0
                text = f"已对齐 {len(result['aligned'])} 段" + (f"，退役 {result['retired']}" if result["retired"] else "")
            else:  # mark
                pdfs = {}
                for item in args.pdf or []:
                    lang, sep, path = item.partition("=")
                    if not sep:
                        raise ValueError(f"--pdf 需要 语言=路径：{item}")
                    pdfs[lang] = path
                result = mark(layout, pdfs)
                code = int(bool(result["warnings"]))
                text = (f"已打标签 {result['tag']}（快照 {result['snapshot_commit'][:10]}）" if "tag" in result else f"未打标签：告警 {len(result['warnings'])}\n" + "\n".join(json.dumps(w, ensure_ascii=False) for w in result["warnings"]))
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else text)
        return code
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
