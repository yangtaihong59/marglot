"""内置插件 block-edit：在页面里按块编辑 LaTeX 源码并写回原文件。

可编辑的块（“单元”，一律是某个源文件里的一段行区间 [start, end)，行号从 1 起）：
- ``body``：正文里渲染出来的块（段落、公式、图表、标题行）。区间是这一块所在 ``%%¶`` 编号行的下一行到下一编号行
  （或文件末尾）之前，即 lang_sync 计算段落指纹的那段源码；文件开头第一个编号行之前的文字（如节标题）
  自成一块（id 为空）。编号行本身不在区间里，所以编辑不会改动编号。
  区间里若有不成对的环境边界（``\\begin{abstract}`` 在编号行之前、``\\end{abstract}`` 在之后），它们连同两侧的空行、
  整行注释属于块与块之间的结构，不进编辑框（见 editable）；边界落在中间时，两侧的正文各成一段（part），各自编辑。
  段落指纹与编号仍按整段区间算，不受影响。
- ``preamble``：导言区（主文件 ``\\begin{document}`` 之前）与导言区 ``\\input`` 的本地文件，按空行切成若干块。
- ``file``：被块或导言引用的共享文件整份（如 shared/tables/*.tex 的表体），中英两稿都引用时标 ``shared``。

正文块即时预览：把编辑中的文字叠加在工作区文件上，用同一组源/渲染插件渲染这种语言，取回这一块的 HTML。
保存是乐观锁：请求带打开时的源码（base），磁盘上该块（按编号或导言块序号重新定位）与它不同就拒绝并返回磁盘版本，
force=1 时覆盖。只写论文目录内、本文档实际引用的 .tex 文件；不提交 Git。核心只读稿件，写入只经本插件。

保存时可请求自动重编 PDF（compile=1）：经核心钩子 ``doc.compile``（插件 builds，与文档管理里“编译并解析”同一路径）
编译后重新解析；同一文档 ``[plugins.block-edit] compile_delay`` 秒（默认 3）内多次保存只编一次，编译期间又保存则
编完再排一次；只编被改动的一侧语言（共享文件两种都编）。``GET /blocks/compile`` 查状态与最近一次结果。
"""

from __future__ import annotations

import os
import posixpath
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from ...document import Pipeline, block_diff, item_keys
from ...plugins import Plugin, PluginContext
from ...providers import WorktreeProvider
from ...server import json_body

MARKER = re.compile(r"^\s*%%¶\s+(\S+)")
INPUT = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
BEGIN_DOC = re.compile(r"\\begin\s*\{document\}")
TD_USE = re.compile(r"\\TD\s*\{([^{}]+)\}")
CHUNK_MIN = 8      # 导言块至少这么多行才在空行处切开
SINGLE_MAX = 30    # 不超过这么多行的导言区或文件整块编辑


def uncomment(line: str) -> str:
    """去掉行内第一个未转义的 % 之后的部分。"""
    i = 0
    while True:
        i = line.find("%", i)
        if i < 0:
            return line
        k, slashes = i - 1, 0
        while k >= 0 and line[k] == "\\":
            slashes += 1
            k -= 1
        if slashes % 2 == 0:
            return line[:i]
        i += 1


def begin_line(lines: list[str]) -> int | None:
    """\\begin{document} 所在行（0 起），没有时为 None。"""
    return next((i for i, line in enumerate(lines) if BEGIN_DOC.search(uncomment(line))), None)


def marker_lines(lines: list[str]) -> list[int]:
    return [i for i, line in enumerate(lines) if MARKER.match(line)]


def body_span(lines: list[str], line: int, is_main: bool) -> tuple[int, int, str | None] | None:
    """含第 line 行（1 起；编号块给编号行）的正文块：(start, end, 编号)，行号 0 起、左闭右开。"""
    at = line - 1
    markers = marker_lines(lines)
    before = [m for m in markers if m <= at]
    if before:
        m = before[-1]
        nxt = next((x for x in markers if x > m), len(lines))
        return m + 1, nxt, MARKER.match(lines[m])[1]
    head = 0
    if is_main:
        begin = begin_line(lines)
        if begin is None or at <= begin:
            return None
        head = begin + 1
    return head, (markers[0] if markers else len(lines)), None


def marker_span(lines: list[str], pid: str | None, is_main: bool) -> tuple[int, int] | None:
    """按编号重新定位正文块；pid 为空时是文件开头第一个编号行之前的那一块。"""
    markers = marker_lines(lines)
    if pid is None:
        head = 0
        if is_main:
            begin = begin_line(lines)
            if begin is None:
                return None
            head = begin + 1
        return head, (markers[0] if markers else len(lines))
    for pos, m in enumerate(markers):
        if MARKER.match(lines[m])[1] == pid:
            return m + 1, (markers[pos + 1] if pos + 1 < len(markers) else len(lines))
    return None


VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "comment"}
BOUNDARY = re.compile(r"\\(begin|end)\s*\{([^{}\n]+)\}")
# 只含这些的一段没有可编辑的正文：标签、版面命令、\input 与参考文献等
FILLER = re.compile(
    r"\\renewcommand\*?\s*\{?\\arraystretch\}?\s*\{[^{}]*\}|\\(?:label|input|include|bibliography|bibliographystyle|vspace|hspace)\*?\s*\{[^{}]*\}|\\setlength\s*\{?\\\w+\}?\s*\{[^{}]*\}"
    r"|\\(?:centering|maketitle|clearpage|cleardoublepage|newpage|appendix|balance|small|footnotesize|scriptsize|normalsize|par|noindent"
    r"|raggedright|raggedleft|toprule|midrule|bottomrule|hline|tableofcontents|frontmatter|mainmatter|backmatter|smallskip|medskip|bigskip|FloatBarrier|IEEEpeerreviewmaketitle)(?![A-Za-z])")


def blank_out(text: str) -> str:
    """注释换成等长空格（位置不变），\\% 不算注释。"""
    return "".join((kept := uncomment(line.rstrip("\r\n"))) + " " * (len(line.rstrip("\r\n")) - len(kept))
                   + line[len(line.rstrip("\r\n")):] for line in text.splitlines(keepends=True))


def args_end(code: str, i: int) -> int:
    """\\begin{X} 之后紧跟着的各组 [..]、{..} 参数的结束位置；括号不配对的那一组不算。"""
    while m := re.compile(r"[ \t]*([\[{])").match(code, i):
        want, depth, j = {"[": "]", "{": "}"}[m[1]], 0, m.end()
        while j < len(code) and (depth or code[j] != want):
            if code[j] == "\\":
                j += 1
            elif code[j] in "{}":
                depth += 1 if code[j] == "{" else -1
                if depth < 0:
                    return i
            j += 1
        if j >= len(code):
            return i
        i = j + 1
    return i


def loose_ends(text: str) -> list[tuple[int, int, str, str]]:
    """不成对的环境边界：(起, 止（含参数）, begin|end, 环境名)。注释、转义的 \\\\begin 与 verbatim 类环境里的文字不算。"""
    code = blank_out(text)
    opened: list[tuple[int, int, str, str]] = []
    loose: list[tuple[int, int, str, str]] = []
    pos = 0
    while m := BOUNDARY.search(code, pos):
        pos = m.end()
        k = m.start()
        while k and code[k - 1] == "\\":
            k -= 1
        if (m.start() - k) % 2:
            continue
        kind, name = m[1], m[2].strip()
        if kind == "begin":
            if name in VERBATIM_ENVS:  # 里面是原样文字：直接跳到它的结束处（注释符在里面也是文字，所以查原文）
                close = text.find(f"\\end{{{name}}}", m.end())
                if close >= 0:
                    pos = close + len(name) + 6
                    continue
            opened.append((m.start(), args_end(code, m.end()), kind, name))
            pos = m.end()
            continue
        at = next((i for i in range(len(opened) - 1, -1, -1) if opened[i][3] == name), None)
        if at is None:
            loose.append((m.start(), m.end(), kind, name))
        else:
            loose += opened[at + 1:]  # 里面没关上的
            del opened[at:]
    return sorted(loose + opened)


def segments(text: str) -> list[tuple[int, int, bool]]:
    """一块源码在不成对的环境边界处断开成的各段：(起, 止, 有没有正文)，字符区间，已去掉边界两侧的空行与整行注释。
    没有不成对的边界时就是整块。段的序号按边界数，改段里的文字不会让它变。"""
    loose = loose_ends(text)
    if not loose:
        return [(0, len(text), True)]
    code = blank_out(text)
    edges = [(0, 0), *((a, b) for a, b, _, _ in loose), (len(text), len(text))]
    out = []
    for k, ((_, a), (b, _)) in enumerate(zip(edges, edges[1:])):
        b = max(a, b)
        real = bool(FILLER.sub("", code[a:b]).strip())
        if k:  # 前面是边界：它那一行剩下的空白，与其后的空行、注释行
            while (nl := code.find("\n", a, b)) >= 0 and not code[a:nl].strip():
                a = nl + 1
        if k < len(loose):  # 后面是边界
            stop = b
            while (nl := code.rfind("\n", a, b)) >= 0 and not code[nl + 1:b].strip():
                b = nl
            if b < stop:
                b += 1  # 末行自己的换行留在段里
        out.append((a, b, real))
    if not any(real for _, _, real in out):  # 整块都是 \\bibliography、\\input 之类：照样能编辑
        out = [(a, b, bool(code[a:b].strip())) for a, b, _ in out]
    return out


def editable(text: str) -> list[tuple[int, int, int]]:
    """一块源码里可以编辑的各段：(序号, 起, 止)。只有标签、版面命令的段不算（除非整块都是）。"""
    return [(k, a, b) for k, (a, b, real) in enumerate(segments(text)) if real]


def chunks(lines: list[str], start: int, end: int) -> list[tuple[int, int]]:
    """导言区按空行切块：块够 CHUNK_MIN 行后在下一处空行之后切开；短区域整块。"""
    if end - start <= SINGLE_MAX:
        return [(start, end)] if end > start else []
    out, s = [], start
    for i in range(start, end - 1):
        if i + 1 - s >= CHUNK_MIN and not lines[i].strip() and lines[i + 1].strip():
            out.append((s, i + 1))
            s = i + 1
    out.append((s, end))
    return out


@dataclass
class Sources:
    """一个文档的可编辑文件：每种语言遍历到的正文文件、导言文件、经 \\input 能到达的全部文件。"""

    root: Path
    paper_dir: Path
    langs: list[str]
    lang_roots: dict[str, str]
    mains: dict[str, str]
    body: dict[str, list[str]] = field(default_factory=dict)
    preamble: dict[str, list[str]] = field(default_factory=dict)
    refs: dict[str, set[str]] = field(default_factory=dict)

    def path(self, rel: str) -> Path:
        path = (self.root / rel).resolve()
        if not path.is_relative_to(self.paper_dir.resolve()) or path.suffix != ".tex":
            raise HTTPException(400, f"路径不在论文目录内：{rel}")
        return path

    def lines(self, rel: str) -> list[str]:
        return self.path(rel).read_text(encoding="utf-8").splitlines(keepends=True)

    def resolve(self, name: str, lang: str) -> str | None:
        name = name.strip()
        roots = [self.lang_roots[lang], ""] if self.lang_roots[lang] else [""]
        for root in roots:
            for cand in ([name] if name.endswith(".tex") else [name + ".tex", name]):
                rel = posixpath.normpath(posixpath.join(root, cand))
                if rel.startswith("../") or rel == "..":
                    continue
                if (self.root / rel).is_file() and (self.root / rel).resolve().is_relative_to(self.paper_dir.resolve()):
                    return rel
        return None

    def inputs(self, text: str, lang: str) -> list[str]:
        found = (self.resolve(m[1], lang) for line in text.splitlines() for m in INPUT.finditer(uncomment(line)))
        return list(dict.fromkeys(rel for rel in found if rel))

    def shared(self, rel: str) -> bool:
        return len(self.langs) > 1 and all(rel in self.refs[lang] for lang in self.langs)

    def allowed(self, rel: str) -> bool:
        return any(rel in self.refs[lang] for lang in self.langs)

    def is_main(self, rel: str, lang: str) -> bool:
        return rel == self.mains[lang]

    def lang_of(self, rel: str) -> str:
        return next((lang for lang in self.langs if rel in self.refs[lang]), self.langs[0])


def sources(pipe: Pipeline) -> Sources:
    doc = pipe.doc
    src = Sources(doc.root, pipe.paper.dir, doc.langs(), {lang: doc.lang_root(lang) for lang in doc.langs()},
                  {lang: doc.main(lang) for lang in doc.langs()})
    source = pipe.hook("doc.source")
    for lang in src.langs:
        env = source(pipe, WorktreeProvider(doc.root), lang)
        src.body[lang] = list(env.files)
        main_lines = src.lines(src.mains[lang])
        begin = begin_line(main_lines)
        pre = [src.mains[lang]]
        queue = src.inputs("".join(main_lines[: begin if begin is not None else len(main_lines)]), lang)
        while queue:
            rel = queue.pop(0)
            if rel in pre:
                continue
            pre.append(rel)
            queue += src.inputs(src.path(rel).read_text(encoding="utf-8"), lang)
        src.preamble[lang] = pre
        refs = set(pre) | set(src.body[lang])
        queue = list(src.body[lang])
        while queue:
            for rel in src.inputs(src.path(queue.pop()).read_text(encoding="utf-8"), lang):
                if rel not in refs:
                    refs.add(rel)
                    queue.append(rel)
        src.refs[lang] = refs
    return src


def unit(src: Sources, kind: str, lang: str, rel: str, full: str, span: tuple[int, int], **extra) -> dict:
    return {"kind": kind, "lang": lang, "file": rel, **placed(full, span), "shared": src.shared(rel), **extra}


def placed(full: str, span: tuple[int, int]) -> dict:
    """文件里 [a, b) 这段字符的行号（end 为末行的下一行）与文字。"""
    a, b = span
    start, text = full.count("\n", 0, a) + 1, full[a:b]
    return {"start": start, "end": start + text.count("\n") + (bool(text) and not text.endswith("\n")), "text": text}


def chars(lines: list[str], span: tuple[int, int]) -> tuple[int, int]:
    """行区间换成字符区间。"""
    a = sum(map(len, lines[: span[0]]))
    return a, a + sum(map(len, lines[span[0]: span[1]]))


def body_units(src: Sources, lang: str, rel: str, lines: list[str], span: tuple[int, int], bid: str | None) -> list[dict]:
    """一块正文可编辑的各段；分成几段时带上段两侧、同一块里的源码（页面按整块对照正文与源码）。"""
    full = "".join(lines)
    s, e = chars(lines, span)
    parts = editable(full[s:e])
    around = lambda a, b: {"around": [full[s:s + a], full[s + b:e]]} if len(parts) > 1 else {}  # noqa: E731
    return [unit(src, "body", lang, rel, full, (s + a, s + b), id=bid, part=k, **around(a, b)) for k, a, b in parts]


def preamble_units(src: Sources, lang: str) -> list[dict]:
    out = []
    for rel in src.preamble[lang]:
        lines = src.lines(rel)
        end = begin_line(lines) if src.is_main(rel, lang) else None
        for index, span in enumerate(chunks(lines, 0, len(lines) if end is None else end)):
            out.append(unit(src, "preamble", lang, rel, "".join(lines), chars(lines, span), index=index))
    return out


def file_unit(src: Sources, rel: str) -> dict:
    full = "".join(src.lines(rel))
    return unit(src, "file", src.lang_of(rel), rel, full, (0, len(full)))


def related(src: Sources, lang: str, text: str) -> list[dict]:
    """块里引用的共享文件：块内 \\input 的文件，与定义了块内 \\TD{表} 表体的文件（\\TDdef{表}…）。"""
    files = [rel for rel in src.inputs(text, lang) if rel not in src.body[lang]]
    keys = set(TD_USE.findall(text))
    if keys:
        pattern = re.compile(r"\\TDdef\s*\{(" + "|".join(map(re.escape, keys)) + r")\}")
        for rel in sorted(src.refs[lang]):
            if rel not in files and rel not in src.body[lang] and pattern.search(src.path(rel).read_text(encoding="utf-8")):
                files.append(rel)
    return [file_unit(src, rel) for rel in files]


def locate(src: Sources, spec: dict) -> tuple[str, tuple[int, int] | None]:
    """按单元的身份（编号与第几段、导言块序号、整份文件）在磁盘上重新找到它现在的字符区间；连同文件全文返回。"""
    rel, lang, kind = spec["file"], spec["lang"], spec["kind"]
    lines = src.lines(rel)
    full = "".join(lines)
    if kind == "file":
        return full, (0, len(full))
    if kind == "preamble":
        end = begin_line(lines) if src.is_main(rel, lang) else None
        spans = chunks(lines, 0, len(lines) if end is None else end)
        index = int(spec.get("index") or 0)
        return full, (chars(lines, spans[index]) if 0 <= index < len(spans) else None)
    span = marker_span(lines, spec.get("id"), src.is_main(rel, lang))
    if span is None:
        return full, None
    s, e = chars(lines, span)
    parts = segments(full[s:e])
    k = spec.get("part")
    if k is None:  # 没说第几段：第一段正文
        k = next((k for k, (_, _, real) in enumerate(parts) if real), None)
    if k is None or not 0 <= int(k) < len(parts):
        return full, None
    return full, (s + parts[int(k)][0], s + parts[int(k)][1])


def splice(full: str, span: tuple[int, int], text: str) -> str:
    """把 [a, b) 换成 text，其余逐字节不变；需要时补上末尾换行，免得后面的内容接到这一行（或行尾注释）上。"""
    a, b = span
    if text and not text.endswith("\n"):
        own_line = full[a:b].endswith("\n") or (a == b and b < len(full) and full[a - 1:a] in ("", "\n"))
        last = text.rsplit("\n", 1)[-1]
        if own_line or (b < len(full) and uncomment(last) != last):
            text += "\n"
    return full[:a] + text + full[b:]


def write_text(path: Path, out: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(out)
        os.chmod(tmp, path.stat().st_mode & 0o7777)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


class OverlayProvider(WorktreeProvider):
    """工作区文件，其中一份换成编辑中的文字（预览用）。"""

    def __init__(self, root: Path, rel: str, text: str):
        super().__init__(root)
        self.rel, self.text = rel, text

    def read(self, rel: str) -> str:
        return self.text if posixpath.normpath(rel) == self.rel else super().read(rel)


class AutoCompile:
    """保存后防抖编译：同一文档 delay 秒内多次请求只编一次（各次要编的语言合并）；编译期间又有请求则编完后再排一次；
    编译因同一文档正被别处编译（如“编译并解析”）而被拒时，过 delay 秒重试。"""

    def __init__(self, delay: float):
        self.delay = delay
        self.lock = threading.Lock()
        self.jobs: dict[tuple, dict] = {}

    def request(self, key: tuple, run, langs: list[str]) -> str:
        with self.lock:
            job = self.jobs.setdefault(key, {"state": "idle", "timer": None, "again": False, "last": None, "langs": set()})
            job["langs"].update(langs)
            if job["state"] == "running":
                job["again"] = True
                return "queued"
            if job["timer"] is not None:
                job["timer"].cancel()
            self._arm(job, key, run)
            return "waiting"

    def _arm(self, job: dict, key: tuple, run) -> None:
        job["state"] = "waiting"
        job["timer"] = threading.Timer(self.delay, self.fire, (key, run))
        job["timer"].daemon = True
        job["timer"].start()

    def fire(self, key: tuple, run) -> None:
        with self.lock:
            job = self.jobs[key]
            langs, job["langs"] = sorted(job["langs"]), set()
            job["state"], job["timer"], job["running"] = "running", None, langs
        try:
            result = run(langs)
        except Exception as exc:  # noqa: BLE001 - 结果交给页面显示
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        with self.lock:
            if result.get("busy"):
                job["langs"].update(langs)
                job["again"] = True
            else:
                job["last"] = result
            if job["again"]:
                job["again"] = False
                self._arm(job, key, run)
            else:
                job["state"] = "idle"

    def status(self, key: tuple) -> dict:
        with self.lock:
            job = self.jobs.get(key) or {"state": "idle", "last": None}
            return {"state": job["state"], "queued": bool(job.get("again")), "last": job["last"],
                    "langs": sorted(job.get("langs") or job.get("running") or [])}


def render_stats(built) -> dict:
    render = built.stats["render"]
    return {lang: {"unknown_macros": render[lang]["unknown_macros"], "unresolved_refs": len(render[lang]["unresolved_refs"]),
                   "unresolved_cites": len(render[lang]["unresolved_cites"])} for lang in render}


def marked(found: list, keys: list[str], old: dict, has_base: bool, differ, lang: str) -> list[dict]:
    """预览条目的修订标记：found 是 [(键, 条目)]，old 是基准里 {键: 条目}，用页面“对比”的同一个 differ 比较。
    keys 是页面上这一块原有的各行；编辑中删空、而基准里有的那些补一个 gone 条目，按原来的次序插回去。"""
    def diff(key, item):
        return block_diff(key, {lang: item}, {lang: old}, has_base, differ)["diff"].get(lang)

    out = [(key, {"diff": diff(key, item)}) for key, item in found]
    for n, key in enumerate(keys):
        if key in old and all(k != key for k, _ in out):
            at = next((i + 1 for k in reversed(keys[:n]) for i, (have, _) in enumerate(out) if have == k), 0)
            item = old[key]
            out.insert(at, (key, {"gone": True, "type": item.type, "html": "", "level": item.level, "number": "",
                                  "diff": diff(key, None)}))
    return [extra for _, extra in out]


def routes(app, services, auto: AutoCompile) -> None:
    registry, cfg, get_built = services["registry"], services["cfg"], services["get_built"]
    compile_hook = registry.plugins.hook("doc.compile")

    def pipe_for(pid: str, doc: str | None) -> Pipeline:
        paper = registry.paper(pid)
        return Pipeline(paper, cfg.repo, registry.doc(pid, doc), False, None, None, registry.plugins)

    def lang_of(src: Sources, lang: str) -> str:
        if lang not in src.langs:
            raise HTTPException(400, f"本文档没有这种语言：{lang}")
        return lang

    @app.get("/api/papers/{pid}/blocks")
    def block(pid: str, lang: str, file: str, line: int, doc: str | None = None) -> dict:
        """正文块（文件与行号取自 /document 各行的 file / line）的源码，与它引用的共享文件。"""
        src = sources(pipe_for(pid, doc))
        lang = lang_of(src, lang)
        rel = next((r for r in (file, file.removeprefix("zh/")) if r in src.body[lang]), None)
        if rel is None:
            raise HTTPException(404, f"{file} 不是本文档{lang}稿的正文文件")
        lines = src.lines(rel)
        found = body_span(lines, line, src.is_main(rel, lang))
        if found is None:
            raise HTTPException(404, f"{rel}:{line} 不在正文块里")
        s, e, bid = found
        units = body_units(src, lang, rel, lines, (s, e), bid)
        if not units:
            raise HTTPException(404, "这里只有环境的开头或结尾，没有可以单独编辑的正文")
        item = next((u for u in units if line < u["end"]), units[-1])
        return {"unit": item, "units": units, "related": related(src, lang, "".join(lines[s:e]))}

    @app.get("/api/papers/{pid}/blocks/preamble")
    def preamble(pid: str, doc: str | None = None) -> dict:
        src = sources(pipe_for(pid, doc))
        return {"langs": {lang: preamble_units(src, lang) for lang in src.langs}}

    @app.post("/api/papers/{pid}/blocks/preview")
    async def preview(pid: str, request: Request, doc: str | None = None) -> dict:
        """正文块预览：把编辑中的文字放回原区间，渲染这种语言，取回落在该区间（含编号行）里的条目。
        给了 base（对比基准）时，每条另带 diff：基准 → 编辑中文字的修订标记，没有改动为 null。"""
        payload = await json_body(request)
        pipe = pipe_for(pid, doc)
        src = sources(pipe)
        lang = lang_of(src, str(payload.get("lang")))
        rel, text = str(payload.get("file")), str(payload.get("text", ""))
        if rel not in src.body[lang]:
            raise HTTPException(400, f"{rel} 不是本文档{lang}稿的正文文件")
        lines = src.lines(rel)
        if payload.get("kind") == "body":  # 给了单元身份：按编号在磁盘上重新定位（别处插删行后行号会移）
            full, span = locate(src, {**payload, "file": rel, "lang": lang})
            if span is None:
                raise HTTPException(409, "磁盘上已找不到这一块")
            s, e = marker_span(lines, payload.get("id"), src.is_main(rel, lang))  # 取回整块的条目：编号行起，下一编号行前
        else:
            s, e = int(payload["start"]) - 1, int(payload["end"]) - 1
            if not 0 <= s <= e <= len(lines):
                raise HTTPException(400, "区间不合法")
            full, span = "".join(lines), chars(lines, (s, e))
        new = splice(full, span, text)
        overlay = OverlayProvider(src.root, rel, new)
        source, attach = pipe.hook("doc.source"), pipe.hook("doc.assets")
        env = source(pipe, overlay, lang)
        # 图片照常显示：登记在本次请求自己的 pipe 上，不影响文档的登记表与版本指纹（新换的图保存后才能取到）。
        envs = {code: env if code == lang else source(pipe, WorktreeProvider(src.root), code) for code in src.langs} if attach else {}
        try:
            rendered = pipe.hook("doc.render")(pipe, env, lang, attach(pipe, envs) if attach else None)
        except Exception as exc:  # noqa: BLE001 - 源码写到一半（如花括号不平衡）是常态，把原因交给页面显示
            raise HTTPException(422, str(exc) or type(exc).__name__) from exc
        lang_root = src.lang_roots[lang]
        local = rel.removeprefix(lang_root + "/") if lang_root else rel
        last = e + new.count("\n") - full.count("\n")  # 区间末行（1 起）
        found = [(key, it) for key, it in zip(item_keys(rendered.items), rendered.items)
                 if it.file == local and s <= it.line <= last]
        items = [{"type": it.type, "html": it.html, "level": it.level, "number": it.number} for _, it in found]
        ref, base_hook = payload.get("base"), pipe.hook("doc.base")
        if not ref or base_hook is None:
            return {"items": items}
        if not isinstance(ref, str) or len(ref) > 200 or ref.startswith("-"):
            raise HTTPException(400, "对比基准不合法")
        state = registry.state(pid, doc)
        based = base_hook(Pipeline(state.paper, state.repo, state.doc, False, state.state_dir, ref, state.plugins, ext=state.ext))
        old = {code: dict(zip(item_keys(r.items), r.items)) for code, r in based["rendered"].items()}
        extras = marked(found, [str(k) for k in payload.get("keys") or []], old.get(lang, {}), bool(old), rendered.differ, lang)
        rest = iter(items)
        return {"items": [x if x.get("gone") else {**next(rest), **x} for x in extras], "base": ref,
                "base_note": based["note"] or based["error"]}

    @app.put("/api/papers/{pid}/blocks")
    async def save(pid: str, request: Request, doc: str | None = None):
        """写回一块。base 是打开时的源码；磁盘上的该块已不同则 409 并返回磁盘版本（force=1 覆盖）。"""
        payload = await json_body(request)
        spec, base, text = payload.get("unit") or {}, payload.get("base"), payload.get("text")
        if spec.get("kind") not in ("body", "preamble", "file") or not isinstance(base, str) or not isinstance(text, str):
            raise HTTPException(400, "参数不合法")
        state = registry.state(pid, doc)
        src = sources(pipe_for(pid, doc))
        lang_of(src, str(spec.get("lang")))
        rel = str(spec.get("file"))
        path = src.path(rel)
        if not src.allowed(rel):
            raise HTTPException(403, f"{rel} 不是本文档引用的源文件")
        full, span = locate(src, spec)
        now = {**spec, **placed(full, span)} if span else None
        current = now["text"] if now else None
        if current != base and not (payload.get("force") and span):
            return JSONResponse({"detail": "磁盘上的这一块在你打开之后被改过" if span else "磁盘上已找不到这一块",
                                 "current": now}, status_code=409)
        if payload.get("check"):  # 只核对（页面重新载入后挂回编辑器时用），不写
            return {"unit": now}
        loose = loose_ends(text) if spec["kind"] == "body" else []
        if loose:  # 编辑框里本来没有落单的边界；写进去会与块外的重复（如升级前打开的旧草稿）或拆散环境，force 也不行
            names = "、".join(f"\\{kind}{{{name}}}" for _, _, kind, name in loose)
            raise HTTPException(422, f"{names} 没有配对。环境的开头和结尾要在同一个编辑框里成对出现，请补全或删掉后再保存")
        before = render_stats(get_built(state, None, False, False))
        write_text(path, splice(full, span, text))
        after = render_stats(get_built(state, None, False, True))
        full, span = locate(src, spec)
        saved = {**spec, **placed(full, span)} if span else None
        out = {"unit": saved, "shared": src.shared(rel), "before": before, "after": after}
        if payload.get("compile"):
            out["compile"] = schedule(pid, state.doc_id, src.langs if src.shared(rel) else [str(spec["lang"])])
        return out

    def schedule(pid: str, did: str, langs: list[str]) -> str:
        """排一次防抖编译（只编被改动的语言，共享文件两种都编）；没有编译插件或文档没声明 build 命令时返回原因。"""
        paper, doc = registry.paper(pid), registry.doc(pid, did)
        if compile_hook is None:
            return "没有启用编译插件（builds），PDF 不会自动更新"
        if not doc.build:
            return ("未声明编译命令，PDF 不会自动更新：在 paper-review.toml 的 [[docs]] 里写 "
                    "build = { en = \"latexmk main.tex\" }（见 docs/guide/block-edit.md）")

        def run(todo: list[str]) -> dict:
            result = compile_hook(paper, doc, registry.state_dir(pid), langs=todo)
            if not result.get("skipped"):
                get_built(registry.state(pid, did), None, False, True)  # 与“编译并解析”相同：编完重新解析
            return result

        return auto.request((paper.id, did), run, langs)

    @app.get("/api/papers/{pid}/blocks/compile")
    def compile_status(pid: str, doc: str | None = None) -> dict:
        did = registry.doc(pid, doc).id
        return auto.status((registry.paper(pid).id, did))


def _setup(ctx: PluginContext) -> None:
    auto = AutoCompile(float(ctx.config.get("compile_delay", 3)))
    ctx.add_routes(lambda app, services: routes(app, services, auto))
    ctx.add_script("static/shell/source-map.js")
    ctx.add_script("static/shell/ext/block-edit.js")
    ctx.add_style("static/block-edit.css")


BLOCK_EDIT = Plugin(
    name="block-edit", display_name="按块编辑", category="批注与协作轮次", version="1", default=False, requires=("source-latex", "render-latex"),
    summary="按块编辑源码：正文块、导言块与共享文件原位编辑、即时预览、乐观锁写回 .tex（不提交 Git）",
    setup=_setup,
    capabilities=("write:论文目录内本文档引用的 .tex 源文件（按块替换，原子写入）",),
)
