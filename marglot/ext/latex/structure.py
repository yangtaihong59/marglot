"""按 main.tex 的 \\input 顺序遍历一种语言的稿件，切出编号块、标题与跨块的环境上下文。

编号块边界与 lang_sync.py 相同：从编号行下一行到下一编号行（或文件末尾）之前，指纹也按同一规则计算。
渲染用的“内容”另行清理：去掉 \\input、\\maketitle、\\bibliography 等结构命令，把标题拆成独立条目，
并记录块开始时仍未闭合的环境（表格被拆成表题、表体、表注三块，列表项各自编号时都靠它渲染）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from ... import tools
from ...providers import FileProvider, GitProvider, WorktreeProvider
from .macros import UserEnv, parse_env_aliases, parse_user_envs
from .rules import RenderRules, class_rules, class_sources, heading_source, read_macro_args, tail_source
from .texutil import (
    BEGIN_END,
    FLOAT_ENVS,
    INPUT,
    KNOWN_ENVS,
    LIST_ENVS,
    MARKER,
    TABULAR_ENVS,
    VERBATIM_ENVS,
    TexError,
    find_env_end,
    fingerprint,
    match_brace,
    read_env_args,
    read_group,
    read_optional,
    skip_ws,
    uncomment,
)

HEADING_LEVELS = ("part", "chapter", "section", "subsection", "subsubsection")
HEADING = re.compile(r"\\(part|chapter|section|subsection|subsubsection)(\*?)\s*(?=[\[{])")
# 结构与生成型命令（目录、索引、书籍分区等）：从块内容里去掉，单独成块时不产生空块。
STRUCTURAL = re.compile(
    r"\\(?:maketitle|clearpage|newpage|cleardoublepage|IEEEpeerreviewmaketitle|IEEEdisplaynontitleabstractindextext"
    r"|balance|onecolumn|twocolumn|appendix|frontmatter|mainmatter|backmatter|tableofcontents|listoffigures"
    r"|listoftables|printindex|makeindex)\b\*?"
    r"|\\(?:bibliographystyle|bibliography|bstctlcite|nocite|IEEEtriggeratref|IEEEtriggercmd)\s*\{[^{}]*\}"
    r"|\\(?:begin|end)\s*\{document\}"
)


def normalize_rel(path: str) -> str:
    """规范化相对路径（处理 ../ 与 ./），越出根目录时抛错。"""
    parts: list[str] = []
    for part in PurePosixPath(path).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                raise TexError(f"路径越界：{path}")
            parts.pop()
        else:
            parts.append(part)
    return "/".join(parts)


# ---------------------------------------------------------------------------
# 条目
# ---------------------------------------------------------------------------


@dataclass
class EnvEntry:
    name: str
    begin: str
    items: int = 0
    parts: int = 0

    def snapshot(self) -> "EnvEntry":
        return EnvEntry(self.name, self.begin, self.items, self.parts)


@dataclass
class Heading:
    level: str
    starred: bool
    title: str
    label: str | None
    file: str
    line: int
    block_id: str | None = None
    kind: str = "heading"
    part: str = "main"


@dataclass
class Block:
    id: str
    file: str
    line: int
    raw: str
    content: str
    env: list[EnvEntry]
    metadata: dict[str, str] = field(default_factory=dict)
    unmarked: bool = False
    part: str = "main"
    kind: str = "block"

    @property
    def sha(self) -> str:
        return fingerprint(self.raw)


@dataclass
class LangWalk:
    lang: str
    items: list[Heading | Block]
    files: list[str]
    preamble: str
    warnings: list[dict]
    supp_preamble: str = ""
    rules: RenderRules = field(default_factory=RenderRules)

    @property
    def blocks(self) -> list[Block]:
        return [item for item in self.items if isinstance(item, Block)]


# ---------------------------------------------------------------------------
# 遍历
# ---------------------------------------------------------------------------


class Walker:
    def __init__(self, provider: FileProvider, lang: str, lang_root: str, part: str = "main", stem_ids: bool = False,
                 rules: RenderRules | None = None):
        self.provider = provider
        self.user_rules = rules or RenderRules()  # [render] 的用户指定；读到导言区后与类文件的自动归类合并
        self.rules = self.user_rules
        self.open_rules: list[str] = []  # 已打开的按规则处理的环境：结束处要补的源码
        self.stem_ids = stem_ids  # 无编号文字用“文件名:序号”作编号（补充材料、信件等，不随行号漂移）
        self.lang = lang
        self.lang_root = lang_root.strip("/")
        self.part = part
        self.items: list[Heading | Block] = []
        self.stack: list[EnvEntry] = []
        self.visited: list[str] = []
        self.warnings: list[dict] = []
        self.preamble_parts: list[str] = []
        self.env_aliases: dict[str, str] = {}
        self.user_envs: dict[str, UserEnv] = {}
        self.pseudo_counter: dict[str, int] = {}

    # 路径解析：语言根（zh/）优先，其次稿件根（manuscript-ieee/），与 zh/latexmkrc 的 TEXINPUTS 一致。
    def resolve(self, name: str, base_dir: str = "") -> str | None:
        name = name.strip()
        candidates = [name] if name.endswith(".tex") else [name + ".tex", name]
        roots = [self.lang_root, ""] if self.lang_root else [""]
        for root in roots:
            for candidate in candidates:
                try:
                    rel = normalize_rel(f"{root}/{candidate}" if root else candidate)
                except TexError:
                    continue
                if self.provider.exists(rel):
                    return rel
        return None

    def local(self, rel: str) -> str:
        """sync 工具记录的文件名：相对语言根。"""
        if self.lang_root and rel.startswith(self.lang_root + "/"):
            return rel[len(self.lang_root) + 1 :]
        return rel

    def is_structural(self, rel: str) -> bool:
        local = self.local(rel)
        if local.startswith(("sections/", "supp/")):
            return True
        if local.startswith("shared/"):
            return False
        try:
            text = self.provider.read(rel)
        except (OSError, FileNotFoundError, tools.CalledProcessError):
            return False
        # 带编号行的文件，或没有编号行但含章节命令的章节文件（如只有英文的附件，按未编号段落显示）
        return "%%¶" in text or re.search(r"^[^%\n]*\\(?:chapter|(?:sub){0,2}section)\*?\s*[\[{]", text, re.M) is not None

    def is_prose_input(self, target: str, line: str, match: re.Match, pending: str) -> bool:
        """独占一行、不在浮动体或表格里的 \\input（如摘要、致谢正文）：与章节文件一样按文件遍历。"""
        if line.strip() != match[0] or self.local(target).startswith("shared/"):
            return False
        names = [entry.name for entry in self.stack]
        for m in BEGIN_END.finditer(pending):
            if m[1] == "begin":
                names.append(m[2].strip())
            elif m[2].strip() in names:
                del names[len(names) - 1 - names[::-1].index(m[2].strip()):]
        return not any(self.env_aliases.get(n, n) in FLOAT_ENVS | TABULAR_ENVS | set(VERBATIM_ENVS) for n in names)

    def expand_shared_inputs(self, text: str, depth: int = 0) -> str:
        """块内的 \\input{shared/...} 就地展开（与 lang_sync.expand_shared 一致，只限 shared/）。"""
        if depth > 6:
            return text

        def replace(match: re.Match) -> str:
            rel = self.resolve(match[1])
            if rel is None or not self.local(rel).startswith("shared/"):
                return match[0]
            try:
                return self.expand_shared_inputs(uncomment(self.provider.read(rel)), depth + 1)
            except (OSError, FileNotFoundError, tools.CalledProcessError):
                return match[0]

        return INPUT.sub(replace, text)

    def walk(self, main: str = "main.tex") -> LangWalk:
        main_rel = self.resolve(main)
        # 独立语言目录的入口只能来自本语言，根目录仍可提供共享的 input 文件。
        if main_rel is None or (self.lang_root.startswith("langs/") and not main_rel.startswith(self.lang_root + "/")):
            raise FileNotFoundError(f"找不到 {self.lang_root}/{main}")
        self.process(main_rel, is_main=True)
        # 与 sync 工具一致：未被 \input 的 sections/*.tex 也纳入（附在末尾并告警）。
        return LangWalk(self.lang, self.items, self.visited, "\n".join(self.preamble_parts), self.warnings,
                        rules=self.rules)

    def process(self, rel: str, is_main: bool = False) -> None:
        if rel in self.visited:
            return
        self.visited.append(rel)
        text = self.provider.read(rel)
        lines = text.splitlines(keepends=True)
        markers = {i: m for i, line in enumerate(lines) if (m := MARKER.match(line))}
        marker_lines = sorted(markers)
        raw_bodies = {}
        for pos, i in enumerate(marker_lines):
            end = marker_lines[pos + 1] if pos + 1 < len(marker_lines) else len(lines)
            raw_bodies[i] = "".join(lines[i + 1 : end])
        begin = 0
        if is_main:
            for idx, line in enumerate(lines):
                if "\\begin{document}" in uncomment(line):
                    begin = idx + 1
                    preamble = "".join(lines[:idx])
                    self.preamble_parts.append(preamble)
                    own: list[str] = []
                    for _, src in preamble_sources(self.provider, self.lang, preamble, lang_root=self.lang_root):
                        users = parse_user_envs(src)
                        for name in users:
                            self.env_aliases.pop(name, None)
                        self.env_aliases.update(parse_env_aliases(src))
                        self.user_envs.update(users)
                        own.append(src)
                    known = KNOWN_ENVS | set(self.user_envs) | set(self.env_aliases)
                    sources = class_sources(self.provider, preamble, self.lang_root)
                    self.rules = class_rules(sources, known, "\n".join(own)).merged(self.user_rules)
                    break
            else:
                self.preamble_parts.append(text)
                return
        local = self.local(rel)
        segment: list[str] = []
        state = {"block": None, "start": begin + 1}

        def flush() -> None:
            self.flush(local, "".join(segment), state["block"], state["start"])
            segment.clear()

        for i in range(begin, len(lines)):
            line = lines[i]
            if i in markers:
                flush()
                marker = markers[i]
                metadata = {}
                for token in marker[2].split():
                    if "=" in token:
                        key, value = token.split("=", 1)
                        metadata[key] = value
                state["block"] = (marker[1], i + 1, raw_bodies[i], metadata)
                state["start"] = i + 2
                continue
            plain = uncomment(line)
            if is_main and "\\end{document}" in plain:
                break
            inputs = [m for m in INPUT.finditer(plain)]
            structural = []
            for m in inputs:
                target = self.resolve(m[1])
                if target and (self.is_structural(target)
                               or self.is_prose_input(target, plain, m, uncomment("".join(segment)))):
                    structural.append(target)
            if structural:
                flush()
                for target in structural:
                    self.process(target)
                # \input 之后、下一编号行之前的文字不属于该块的渲染内容（顺序上在被引入的文件之后）。
                state["block"] = None
                state["start"] = i + 2
                continue
            segment.append(line)
        flush()

    def flush(self, file: str, text: str, block: tuple | None, start_line: int) -> None:
        if block is None and not text.strip():
            return
        content = self.apply_rules(self.expand_shared_inputs(uncomment(text)))
        parts = split_headings(content)
        emitted_block = False
        heading_only: Heading | None = None
        for kind, value, offset in parts:
            line = start_line + offset
            if kind == "heading":
                value.file, value.line, value.part = file, line, self.part
                self.items.append(value)
                if block is not None and not emitted_block and heading_only is None:
                    heading_only = value
                continue
            cleaned = STRUCTURAL.sub("", value)
            if not cleaned.strip():
                self.transition(cleaned, had_content=False)
                continue
            if block is not None and not emitted_block:
                bid, mline, raw, metadata = block
                env = [entry.snapshot() for entry in self.stack]
                self.items.append(Block(bid, file, mline, raw, cleaned, env, metadata, part=self.part))
                emitted_block = True
                heading_only = None
                self.transition(cleaned)
                continue
            # 无编号的文字：按顶层空行切成段（补充材料没有编号行时尤其需要）。
            owner = block[0] if block is not None else None
            for sub_offset, chunk in split_unmarked(cleaned):
                if not chunk.strip():
                    self.transition(chunk, had_content=False)
                    continue
                env = [entry.snapshot() for entry in self.stack]
                chunk_line = line + sub_offset
                if owner is not None:
                    count = self.pseudo_counter.get(owner, 1) + 1
                    self.pseudo_counter[owner] = count
                    pid = f"~{owner}~{count}"
                elif self.part == "supp" or self.stem_ids:
                    stem = PurePosixPath(file).stem
                    count = self.pseudo_counter.get(stem, 0) + 1
                    self.pseudo_counter[stem] = count
                    pid = f"S:{stem}:{count}"
                else:
                    pid = f"~{file}:{chunk_line}"
                self.items.append(Block(pid, file, chunk_line, chunk, chunk, env, {}, unmarked=True, part=self.part))
                if self.part != "supp":
                    self.warnings.append({"code": "unmarked_text", "lang": self.lang, "file": file, "line": chunk_line})
                self.transition(chunk)
        if block is not None and not emitted_block:
            bid, mline, raw, metadata = block
            if heading_only is not None:
                heading_only.block_id = bid
                heading_only.raw = raw  # type: ignore[attr-defined]
                heading_only.metadata = metadata  # type: ignore[attr-defined]
            else:
                env = [entry.snapshot() for entry in self.stack]
                self.items.append(Block(bid, file, mline, raw, "", env, metadata, part=self.part))

    def env_signature(self, name: str) -> str | None:
        user = self.user_envs.get(name)
        if user is not None:
            return user.signature if user.safe else None
        known = self.rules.class_envs.get(name)
        return known.signature if known is not None else None

    def apply_rules(self, content: str) -> str:
        """按 [render] 与类文件归类处理环境边界：当作标题的换成 \\<层级>*{标题}，透明包装的去掉边界
        （此后不进跨块环境栈，各段不再带它）；行数不变。用户指定为标题的宏同样换成标题命令。"""
        envs = {name: rule for name, rule in self.rules.envs.items() if rule.kind in ("wrap", "text", "heading")}
        heads = [name for name, rule in self.rules.macros.items() if rule.kind == "heading"]
        if not envs and not heads:
            return content
        out: list[str] = []
        pos = 0
        pattern = BEGIN_END if not heads else re.compile(
            BEGIN_END.pattern + r"|\\(" + "|".join(map(re.escape, heads)) + r")(?![A-Za-z@])")
        for m in pattern.finditer(content):
            k = m.start() - 1
            while k >= 0 and content[k] == "\\":
                k -= 1
            if m.start() < pos or (m.start() - 1 - k) % 2:
                continue
            name = (m[2] or m[3] or "").strip()
            rule = envs.get(name) if m[2] else self.rules.macros.get(name)
            if rule is None:
                continue
            if m[1] == "end":  # 标题环境标题外的参数显示在结束处
                out.append(content[pos : m.start()] + (self.open_rules.pop() if m[2] and self.open_rules else ""))
                pos = m.end()
                continue
            try:
                if m[2]:
                    args, end = read_env_args(content, m.end(), name, rule.signature or "o")
                else:
                    args, end = read_macro_args(content, m.end(), rule)
            except TexError:
                continue
            new = heading_source(rule, args, name, self.rules) if rule.kind == "heading" else ""
            if m[2]:
                self.open_rules.append(tail_source(rule, args) if rule.kind == "heading" else "")
            out.append(content[pos : m.start()] + new + "\n" * content.count("\n", m.start(), end))
            pos = end
        out.append(content[pos:])
        return "".join(out)

    def transition(self, content: str, had_content: bool = True) -> None:
        """按块内的 \\begin/\\end/\\item 更新跨块环境栈。

        块开始时已打开的环境：本块属于它的一部分（parts+1）。本块新打开且未闭合的环境：
        只有 \\begin 之后确有可见内容时才算已有一部分，否则下一块是它的第一部分（显示表框上沿等）。
        """
        opened_here: dict[int, int] = {}
        for entry in self.stack:
            if had_content:
                entry.parts += 1
        i = 0
        n = len(content)
        pattern = re.compile(r"\\(begin|end)\s*\{([^{}]+)\}|\\item(?![A-Za-z])")
        while True:
            match = pattern.search(content, i)
            if not match:
                break
            k, slashes = match.start() - 1, 0
            while k >= 0 and content[k] == "\\":
                slashes += 1
                k -= 1
            if slashes % 2:
                i = match.end()
                continue
            if match[1] is None:
                if self.stack and self.env_aliases.get(self.stack[-1].name, self.stack[-1].name) in LIST_ENVS:
                    self.stack[-1].items += 1
                i = match.end()
                continue
            name = match[2].strip()
            if name == "document":
                i = match.end()
                continue
            if match[1] == "begin":
                if name in VERBATIM_ENVS:
                    found = find_env_end(content, match.end(), name)
                    i = found[1] if found else n
                    continue
                try:
                    canonical = self.env_aliases.get(name, name)
                    _, end = read_env_args(content, match.end(), canonical, self.env_signature(name))
                except TexError:
                    end = match.end()
                self.stack.append(EnvEntry(name, content[match.start() : end]))
                opened_here[id(self.stack[-1])] = end
                i = end
            else:
                for depth in range(len(self.stack) - 1, -1, -1):
                    if self.stack[depth].name == name:
                        if depth != len(self.stack) - 1:
                            self.warnings.append({"code": "env_mismatch", "lang": self.lang, "env": name})
                        del self.stack[depth:]
                        break
                else:
                    self.warnings.append({"code": "unbalanced_end", "lang": self.lang, "env": name})
                i = match.end()
        for entry in self.stack:
            start = opened_here.get(id(entry))
            if start is not None:
                entry.parts = 1 if has_visible(content[start:]) else 0


DECLARATIONS = re.compile(
    r"\\(?:centering|raggedright|raggedleft|noindent|par|smallskip|medskip|bigskip|small|footnotesize|scriptsize"
    r"|tiny|normalsize|large|Large|relax|null|leavevmode|hfill|vfill)(?![A-Za-z])"
    r"|\\(?:setlength|addtolength|renewcommand|setcounter|addtocounter)\s*\{[^{}]*\}\s*\{[^{}]*\}"
    r"|\\(?:vspace|hspace)\*?\s*\{[^{}]*\}"
    r"|\\(?:medmuskip|thinmuskip|thickmuskip|arraystretch|tabcolsep|arrayrulewidth|extrarowheight)\s*=?\s*[-+]?[\d.]*\s*(?:pt|mu|em|ex|mm|cm|in|bp)?"
    r"|\\(?:begin|end)\s*\{[^{}]+\}(?:\[[^\]]*\])?(?:\{[^{}]*\})*"
)


def has_visible(text: str) -> bool:
    """去掉版式声明与环境边界后是否还有内容。"""
    return bool(DECLARATIONS.sub("", text).strip())


def split_unmarked(text: str) -> list[tuple[int, str]]:
    """在花括号与环境深度为 0 的空行处切分，返回 [(行偏移, 文本)]。"""
    chunks: list[tuple[int, str]] = []
    depth = 0
    env_depth = 0
    start = 0
    i = 0
    n = len(text)
    pattern = re.compile(r"\\(begin|end)\s*\{[^{}]+\}")
    while i < n:
        c = text[i]
        if c == "\\":
            m = pattern.match(text, i)
            if m:
                env_depth += 1 if m[1] == "begin" else -1
                env_depth = max(env_depth, 0)
                i = m.end()
                continue
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
        elif c == "\n" and depth == 0 and env_depth == 0:
            m = re.match(r"\n[ \t]*\n\s*", text[i:])
            if m:
                chunk = text[start:i]
                chunks.append((text.count("\n", 0, start), chunk))
                i += m.end()
                start = i
                continue
        i += 1
    chunks.append((text.count("\n", 0, start), text[start:]))
    return chunks


def split_headings(content: str) -> list[tuple[str, object, int]]:
    """把内容按顶层 \\section 等标题切开，返回 [('content', 文本, 行偏移) | ('heading', Heading, 行偏移)]。"""
    parts: list[tuple[str, object, int]] = []
    depth_at = brace_depths(content)
    pos = 0
    for match in HEADING.finditer(content):
        if match.start() < pos or depth_at[match.start()] != 0:
            continue
        k, slashes = match.start() - 1, 0
        while k >= 0 and content[k] == "\\":
            slashes += 1
            k -= 1
        if slashes % 2:
            continue
        try:
            short, i = read_optional(content, match.end())
            title, i = read_group(content, i, allow_par=False)
        except TexError:
            continue
        if title is None:
            continue
        label = None
        j = skip_ws(content, i, allow_par=False)
        lm = re.match(r"\\label\s*\{([^{}]+)\}", content[j:])
        if lm:
            label = lm[1].strip()
            i = j + lm.end()
        before = content[pos : match.start()]
        if before.strip():
            parts.append(("content", before, content.count("\n", 0, pos)))
        elif before:
            parts.append(("content", before, content.count("\n", 0, pos)))
        heading = Heading(match[1], bool(match[2]), title, label, "", 0)
        parts.append(("heading", heading, content.count("\n", 0, match.start())))
        pos = i
    rest = content[pos:]
    if rest or not parts:
        parts.append(("content", rest, content.count("\n", 0, pos)))
    return parts


def brace_depths(text: str) -> list[int]:
    depths = [0] * (len(text) + 1)
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        depths[i] = depth
        c = text[i]
        if c == "\\" and i + 1 < n:
            depths[i + 1] = depth
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
        i += 1
    depths[n] = depth
    return depths


def walk_language(
    provider: FileProvider, lang: str, include_supplement: bool = False, main: str = "main.tex",
    lang_root: str | None = None, stem_ids: bool = False, rules: RenderRules | None = None,
) -> LangWalk:
    """遍历一种语言的稿件。lang_root 为该语言主文件所在目录（默认中文 zh/、英文稿件根）；main 相对 lang_root。"""
    if lang_root is None:
        lang_root = "zh" if lang == "zh" else ""
    walker = Walker(provider, lang, lang_root, stem_ids=stem_ids, rules=rules)
    result = walker.walk(main)
    if include_supplement:
        supp = walker.resolve("supplementary.tex")
        if supp and (not lang_root or supp.startswith(lang_root + "/")):
            supp_walker = Walker(provider, lang, lang_root, part="supp", rules=rules)
            try:
                supp_result = supp_walker.walk("supplementary.tex")
            except FileNotFoundError:
                supp_result = None
            if supp_result:
                result.items.extend(supp_result.items)
                result.files.extend(supp_result.files)
                result.warnings.extend(supp_result.warnings)
                result.supp_preamble = supp_result.preamble
    return result


def preamble_sources(provider: FileProvider, lang: str, preamble: str, depth: int = 0,
                     lang_root: str | None = None) -> list[tuple[str, str]]:
    """导言区及其 \\input 的文件（宏、语言词、共享表体），返回 [(相对路径, 文本)]。"""
    walker = Walker(provider, lang, ("zh" if lang == "zh" else "") if lang_root is None else lang_root)
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def visit(text: str, rel: str, level: int) -> None:
        text = uncomment(text)
        pos = 0
        depths = brace_depths(text)
        for match in INPUT.finditer(text):
            if depths[match.start()] != 0:
                continue
            # 按 input 的位置分段，后面的 renewenvironment / renewcommand 才能覆盖导入定义。
            found.append((rel, text[pos:match.start()]))
            pos = match.end()
            target = walker.resolve(match[1])
            if target is None or target in seen or level > 6:
                continue
            seen.add(target)
            try:
                body = provider.read(target)
            except (OSError, FileNotFoundError, tools.CalledProcessError):
                continue
            visit(body, target, level + 1)
        found.append((rel, text[pos:]))

    visit(preamble, "<preamble>", depth)
    return found


def match_env_body(content: str, start: int, name: str) -> tuple[str, int, bool]:
    """返回 (环境正文, 结束位置, 是否闭合)。"""
    found = find_env_end(content, start, name)
    if found is None:
        return content[start:], len(content), False
    return content[start : found[0]], found[1], True


__all__ = [
    "Block",
    "EnvEntry",
    "FileProvider",
    "GitProvider",
    "Heading",
    "LangWalk",
    "WorktreeProvider",
    "match_brace",
    "match_env_body",
    "preamble_sources",
    "split_headings",
    "walk_language",
]
