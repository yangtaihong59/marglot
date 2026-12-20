"""从中文主稿（或英文稿）按 ``%%¶ <id>`` 编号行切出节与段（只读源文件，不走渲染管线），以及中英切句与段指纹。

- 段：编号行之后起（编号行紧挨节标题时归入该节），到下一个编号行、节标题、``\\appendix`` / 参考文献 / ``\\end{document}`` 或文件末尾为止；
  以 figure / table 环境开头的块是图表块（``Para.is_float``），不是论证段落；
- 章节文件：主文件里的 ``\\input`` / ``\\include`` 按出现顺序展开，只展开含编号行或节标题的文件
  （宏、表格等其余文件原样留在段内，不影响段的范围）；
- 段指纹：去注释、合并空白、去首尾空白后 sha256 的前 8 位。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from posixpath import normpath

from ...providers import GitProvider

MARKER = re.compile(r"^\s*%%¶\s+(\S+)")
INPUT = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
DELETED = re.compile(r"^\s*%+.*?删除编号，不复用\]\s*([a-z]+-\d+)\s*([（(])")
MERGED_INTO = re.compile(r"并入\s*([a-z]+-\d+)")
HEADING = re.compile(r"^\s*\\((?:sub){0,2}section)\*?\s*\{")
LEVELS = ("section", "subsection", "subsubsection")  # Section.level 1、2、3
LABEL = re.compile(r"\\label\s*\{([^{}]*)\}")
FLOAT = re.compile(r"\\begin\s*\{(?:figure|table)\*?\}")
STOP = re.compile(r"^\s*\\(?:appendix\b|bibliography\b|printbibliography\b|end\{document\})")
FRONT = "front"  # 第一个节标题之前的段（摘要等）归入的伪节


@dataclass
class Para:
    id: str
    file: str
    line: int
    body: str
    lang: str = "zh"

    @property
    def sha(self) -> str:
        return fingerprint(self.body)

    def sentences(self) -> list[str]:
        return split_sentences(self.body, self.lang)

    @property
    def is_float(self) -> bool:
        """图表块：以 figure / table 环境开头。"""
        return bool(FLOAT.match(normalized(self.body)))


@dataclass
class Section:
    ref: str
    title: str
    level: int
    paras: list[Para] = field(default_factory=list)
    has_label: bool = False


# ---------------------------------------------------------------------------- 文本工具

def uncomment(text: str) -> str:
    """去掉非转义的 % 注释（整行注释变成空行），保留 \\%。"""
    out = []
    for line in text.splitlines():
        for m in re.finditer("%", line):
            prefix = line[: m.start()]
            if (len(prefix) - len(prefix.rstrip("\\"))) % 2 == 0:
                line = prefix
                break
        out.append(line)
    return "\n".join(out)


def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", uncomment(text)).strip()


def ref_keys(tex: str) -> list[str]:
    """原始 TeX 中显式的 ref / eqref 键，按首次出现顺序去重。"""
    return list(dict.fromkeys(re.findall(r"(?<!\\)(?:\\\\)*\\(?:ref|eqref)\s*\{([^{}]+)\}", uncomment(tex))))


def fingerprint(text: str) -> str:
    return hashlib.sha256(normalized(text).encode("utf-8")).hexdigest()[:8]


def braced(text: str, start: int, pair: str = "{}") -> tuple[str, int]:
    """返回括号内的内容与右括号之后的位置（未闭合时取到行尾）。"""
    depth = 0
    left, right = pair
    for i in range(start, len(text)):
        if text[i] == left and text[i - 1] != "\\":
            depth += 1
        elif text[i] == right and text[i - 1] != "\\":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
    return text[start + 1 :], len(text)


# ---------------------------------------------------------------------------- 纯文本（盲读包、zoom 原文、字数）

MATH_SPAN = re.compile(r"\$\$.*?\$\$|\$.*?\$|\\\(.*?\\\)|\\\[.*?\\\]"
                       r"|\\begin\{(equation|align|gather|multline|eqnarray)(\*?)\}.*?\\end\{\1\2\}", re.S)
TEXT_RULES = (  # 正文（非数学）部分的 LaTeX → 纯文本，按顺序套用
    (re.compile(r"\\cite\w*\*?(?:\[[^\]]*\])*\{[^{}]*\}"), "[文献]"),
    (re.compile(r"\\(?:eq|auto|page|c|C)?ref\*?\{[^{}]*\}"), "[编号]"),
    (re.compile(r"\\label\{[^{}]*\}"), ""),
    (re.compile(r"\\item\b\s*"), "· "),
    (re.compile(r"~|\\\\"), " "),
    (re.compile(r"\\([%&#_$])"), r"\1"),
    (re.compile(r"\\href\{[^{}]*\}"), ""),  # \href{网址}{文字}：留文字
    (re.compile(r"\\codeurl\b"), "〔代码链接〕"),  # 无参数的链接宏不能剥成空（读者会以为链接缺失）
    (re.compile(r"\\(?:url\{[^{}]*\}|[a-zA-Z]*url\b(?!\s*\{))"), "〔链接〕"),  # \url{…} 与 \resultsurl 等
    (re.compile(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?"), ""),  # 其余命令去掉，参数文字保留
    (re.compile(r"[{}]"), ""),
)


def _text(text: str) -> str:
    for rule, repl in TEXT_RULES:
        text = rule.sub(repl, text)
    return text


def plain(tex: str) -> str:
    """一句 LaTeX → 读者看的纯文本：引用写成 [文献] / [编号]，格式命令去掉只留文字，数学原样（去 \\label）。"""
    out, pos = [], 0
    for m in MATH_SPAN.finditer(tex):
        out += [_text(tex[pos : m.start()]), re.sub(r"\\label\{[^{}]*\}|\\nonumber", "", m[0])]
        pos = m.end()
    out.append(_text(tex[pos:]))
    return re.sub(r"\s+", " ", "".join(out)).strip()


# ---------------------------------------------------------------------------- 切句

ENDS = "。！？；"
EN_ENDS = ".!?;"
# 英文句末：.!?; 后接空白或段末，常见缩写除外（与网页按句定位 static/shell/sentence.js 的规则一致，ui goto --sentence --lang en 同号）
EN_ABBREV = re.compile(r"\b(?:e\.g|i\.e|et al|Fig|Figs|Eq|Eqs|Sec|Ref|Refs|vs|cf|No|Sr|Sra|Dr|Dra|pág|págs|etc|Ud|Uds)\.$")
CLOSERS = "”’」』）)】》"
MATH = "equation|align|gather|multline|eqnarray|math|displaymath"
MATH_ENVS = re.compile(rf"\\begin\{{({MATH})(\*?)\}}")
# 只有一条 \begin{…} / \end{…}（公式环境除外）的行：环境边界，不是句子
ENV_LINE = re.compile(rf"^[ \t]*\\(?:begin|end)\{{(?!(?:{MATH})\*?\}})[^{{}}]*\}}(?:\[[^\]]*\])?[ \t]*$", re.M)


def split_sentences(body: str, lang: str = "zh") -> list[str]:
    """按“。！？；”（连同其后的右引号、右括号）切句；不在数学、花括号（命令参数）内切。
    % 注释、\\label 与只有 \\begin{…} / \\end{…} 的环境行不计；英文句点不作句末，所以小数点与英文缩写不会被切开。
    lang="en"：改按“.!?;”后接空白或段末切（缩写见 EN_ABBREV），其余规则相同。"""
    text = ENV_LINE.sub("", LABEL.sub("", uncomment(body)))
    out, cur, i, depth, n = [], [], 0, 0, len(text)

    def flush() -> None:
        s = re.sub(r"\s+", " ", "".join(cur)).strip()
        if s:
            out.append(s)
        cur.clear()

    while i < n:
        c = text[i]
        if c == "\\":
            m = MATH_ENVS.match(text, i)
            if m:  # 行间公式环境整体跳过
                end = text.find(f"\\end{{{m[1]}{m[2]}}}", m.end())
                stop = n if end < 0 else end + len(f"\\end{{{m[1]}{m[2]}}}")
            elif text.startswith(("\\(", "\\["), i):
                close = "\\)" if text[i + 1] == "(" else "\\]"
                end = text.find(close, i + 2)
                stop = n if end < 0 else end + 2
            else:  # 控制符：连同下一个字符一起收下（\\%、\\{ 等不改变状态）
                stop = min(i + 2, n)
            cur.append(text[i:stop])
            i = stop
            continue
        if c == "$":
            delim = "$$" if text.startswith("$$", i) else "$"
            end = i + len(delim)
            while True:
                end = text.find(delim, end)
                if end < 0 or text[end - 1] != "\\":
                    break
                end += 1
            stop = n if end < 0 else end + len(delim)
            cur.append(text[i:stop])
            i = stop
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth = max(depth - 1, 0)
        cur.append(c)
        i += 1
        if lang != "zh":
            if c in EN_ENDS and depth == 0 and (i >= n or text[i].isspace() or text[i] in "¿¡") \
                    and not EN_ABBREV.search("".join(cur)[-7:]):
                flush()
        elif c in ENDS and depth == 0:
            while i < n and (text[i] in ENDS or text[i] in CLOSERS):
                cur.append(text[i])
                i += 1
            flush()
    flush()
    return out


# ---------------------------------------------------------------------------- 节与段

def _lines(main: Path, extra_dirs: Sequence[Path], *, provider: GitProvider | None = None, all_inputs: bool = False):
    """按 \\input 顺序展开源码；None 是段的边界。查删除注释时也展开没有章节或编号的文件。"""
    base = main.parent
    dirs = [base, *extra_dirs]
    seen: set[Path] = set()

    def key(path: Path) -> Path:
        return Path(normpath(path.as_posix())) if provider else path.resolve()

    def read(path: Path) -> list[str]:
        text = provider.read(key(path).as_posix()) if provider else path.read_text(encoding="utf-8")
        return text.splitlines()

    def resolve(name: str) -> Path | None:
        for d in dirs:
            for cand in (d / name, d / f"{name}.tex"):
                exists = provider.exists(key(cand).as_posix()) if provider else cand.is_file()
                if exists:
                    return cand
        return None

    def expand(path: Path, lines: list[str]):
        seen.add(key(path))
        rel = path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path)
        for no, line in enumerate(lines, 1):
            if all_inputs:
                inputs = INPUT.finditer(uncomment(line))
            else:
                m = INPUT.match(line.lstrip())
                inputs = [m] if m else []
            expanded = False
            for m in inputs:
                target = resolve(m[1].strip())
                if target is None or key(target) in seen:
                    continue
                content = read(target)
                if all_inputs or any(MARKER.match(s) or HEADING.match(s) for s in content):
                    yield rel, no, None
                    yield from expand(target, content)
                    expanded = True
            if not expanded:
                yield rel, no, line
        yield rel, 0, None

    yield from expand(main, read(main))


def merges(doc) -> dict[str, list[str]]:
    """从中文主稿的删除注释提取各段并入过的旧编号，按源码出现顺序去重。"""
    merged: dict[str, list[str]] = {}
    for _, _, line in _lines(doc.root / doc.main(doc.langs()[0]), [doc.root], all_inputs=True):
        if line is None or not (m := DELETED.match(line)):
            continue
        note, _ = braced(line, m.start(2), "（）" if m[2] == "（" else "()")
        for target in MERGED_INTO.findall(note):
            srcs = merged.setdefault(target, [])
            if m[1] not in srcs:
                srcs.append(m[1])
    return merged


def parse(main: Path, extra_dirs: Sequence[Path] = (), lang: str = "zh", *,
          provider: GitProvider | None = None) -> list[Section]:
    """主文件 → 节列表（第一个节标题之前的段归入伪节 front）；lang 决定段的切句方式。"""
    sections = [Section(FRONT, "前置", 0)]
    cur: dict | None = None  # 正在收集的段：{id, file, line, body}
    pending_label: Section | None = None  # 刚见到标题、等它的 \label

    def close() -> None:
        nonlocal cur
        if cur is not None:
            sections[-1].paras.append(Para(cur["id"], cur["file"], cur["line"], "\n".join(cur["body"]), lang))
            cur = None

    for rel, no, line in _lines(main, extra_dirs, provider=provider):
        if line is None:
            close()
            continue
        m = MARKER.match(line)
        if m:
            close()
            pending_label = None
            cur = {"id": m[1], "file": rel, "line": no, "body": []}
            continue
        h = HEADING.match(line)
        if h:
            if cur is None or normalized("\n".join(cur["body"])):
                close()  # 编号行紧挨节标题时段还空着：不关，归入新节
            title, after = braced(line, h.end() - 1)
            sec = Section("", re.sub(r"\s+", " ", title).strip(), LEVELS.index(h[1]) + 1)
            label = LABEL.search(line[after:])
            sec.ref = label[1] if label else sec.title
            sec.has_label = bool(label)
            sections.append(sec)
            pending_label = None if label else sec
            continue
        if pending_label is not None and line.strip() and not line.lstrip().startswith("%"):
            label, sec, pending_label = LABEL.match(line.strip()), pending_label, None
            if label:  # 不是 \label 的行照常归入段
                sec.ref = label[1]
                sec.has_label = True
                continue
        if STOP.match(line):
            close()
            continue
        if cur is not None:
            cur["body"].append(line)
    close()
    return [s for s in sections if s.ref != FRONT or s.paras]
