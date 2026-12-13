#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0

"""把写了一半的旧论文接入 Marglot：检查、存原稿快照、加 %%¶ 段落编号、核对原文未被改动。

只用标准库与 git。第一原则：不丢、不改原稿。
  inspect  <论文目录> [--json]                    只读：找主文件、文件树、语言、已有编号、git 状态、与约定的差距
  snapshot <论文目录> [--backup-dir D]            用 git 存原稿并打 tag（不在 git 里则 git init + tar.gz 备份）
  number   <论文目录> [--write] [--main REL ...]  预演（默认）或写入 %%¶ 编号行；只插入新行，不改原有任何一行
  verify   <论文目录>                             去掉新增的编号行后与 tag 逐字节比较，证明原文一字未改

流程与失败恢复见同目录上一级的 references/onboard.md。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

MARKER = re.compile(r"^\s*%%¶\s+(\S+)(.*?)\s*$")
INPUT = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
BEGIN_END = re.compile(r"\\(begin|end)\s*\{([^{}]+)\}|\\\[|\\\]")
HEADING = re.compile(r"^\s*\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\s*[\[{]")
SECTION_TITLE = re.compile(r"\\(?:chapter|section)\*?\s*(?:\[[^\]]*\])?\s*\{([^{}]*)")
FLOAT_START = re.compile(r"^\s*\\begin\{(?:figure|table|algorithm|sidewaysfigure|sidewaystable|wrapfigure|wraptable)\*?\}")
DISPLAY_MATH = re.compile(
    r"^\s*(?:\\begin\{(equation|align|gather|multline|eqnarray|flalign|displaymath)\*?\}.*?\\end\{\1\*?\}"
    r"|\\\[.*?\\\])\s*(?:\\label\{[^{}]*\})?\s*$", re.S)
SKIP_FIRST = re.compile(r"^\s*\\(?:newcommand|renewcommand|providecommand|def|let|usepackage|setlength|maketitle|appendix"
                        r"|clearpage|newpage|bibliographystyle|bibliography|nocite|tableofcontents|printbibliography"
                        r"|bstctlcite|IEEEpeerreviewmaketitle|balance|label)\b")
# 里面的段落也单独编号的环境（编号行放在 \begin 之后）；其余环境整体属于所在段落，环境内的空行不切块。
TRANSPARENT = {"abstract": "abs", "IEEEkeywords": "kw", "keywords": "kw"}
SKIP_DIRS = {"archive", "build", "node_modules", "paper-session", "video", "figures", "fonts", "previews",
             ".git", "__pycache__", "materials"}
GITIGNORE = "*.aux\n*.log\n*.out\n*.toc\n*.bbl\n*.blg\n*.fls\n*.fdb_latexmk\n*.synctex.gz\n*.xdv\nbuild/\npaper-session/\n"
# 节标题 -> 编号前缀（先匹配先用）；都不匹配时取标题里第一个英文词的前 5 个字母，再退到文件名。
PREFIXES = [("intro|引言|绪论|导论", "intro"), ("related|背景|相关工作|文献综述", "rel"), ("method|方法|模型", "meth"),
            ("setup|设置", "setup"), ("result|结果", "res"), ("analysis|分析", "ana"), ("discussion|讨论", "disc"),
            ("experiment|实验", "exp"), ("conclusion|结论|总结", "conc"), ("acknowledg|致谢", "ack"),
            ("appendix|附录", "app"), ("abstract|摘要", "abs")]


class OnboardError(Exception):
    """可预期的拒绝执行（给出原因后以非零退出）。"""


# ---------------------------------------------------------------------------
# 基础：git、文本
# ---------------------------------------------------------------------------


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise OnboardError(f"git {' '.join(args)} 失败：{proc.stderr.strip() or proc.stdout.strip()}")
    return proc


def toplevel(path: Path) -> Path | None:
    proc = git(path, "rev-parse", "--show-toplevel", check=False)
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 else None


def tag_name(paper: Path) -> str:
    return f"marglot-onboard/{paper.name}/original"


def read_text(path: Path) -> str:
    """按字节读、不转换换行；非 UTF-8 的稿件要先转码（转码本身是改动，须在 snapshot 之后单独提交）。"""
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OnboardError(f"{path} 不是 UTF-8 编码：{exc}") from exc


def uncomment(line: str) -> str:
    """去掉行内未转义的 % 注释。"""
    for m in re.finditer("%", line):
        prefix = line[: m.start()]
        if (len(prefix) - len(prefix.rstrip("\\"))) % 2 == 0:
            return prefix
    return line


def cjk_ratio(text: str) -> float:
    letters = re.findall(r"[A-Za-z\u3400-\u9fff]", re.sub(r"%[^\n]*", "", text))
    return sum("\u3400" <= c <= "\u9fff" for c in letters) / len(letters) if letters else 0.0


# ---------------------------------------------------------------------------
# 找文档与遍历 \input
# ---------------------------------------------------------------------------


def find_mains(paper: Path) -> list[Path]:
    """论文目录内（跳过 build/archive 等）含 \\begin{document} 的 .tex。"""
    found = []
    for path in sorted(paper.rglob("*.tex")):
        rel = path.relative_to(paper).parts[:-1]
        if any(p in SKIP_DIRS or p.startswith(".") for p in rel):
            continue
        if "\\begin{document}" in read_text(path):
            found.append(path)
    return found


@dataclass
class Doc:
    """一份文档：中文主文件与英文主文件（可只有一侧）。"""
    zh: Path | None
    en: Path | None

    @property
    def mains(self) -> list[tuple[str, Path]]:
        return [(lang, p) for lang, p in (("zh", self.zh), ("en", self.en)) if p]


def pair_docs(paper: Path, mains: list[Path]) -> list[Doc]:
    """zh/<名> 与同名上级文件配对；其余按文字里中文字符占比判断语言，单侧成一份文档。"""
    docs, used = [], set()
    for path in mains:
        twin = path.parent.parent / path.name
        if path.parent.name == "zh" and twin in mains:
            docs.append(Doc(zh=path, en=twin))
            used |= {path, twin}
    for path in mains:
        if path not in used:
            zh = cjk_ratio(read_text(path)) > 0.05
            docs.append(Doc(zh=path if zh else None, en=None if zh else path))
    return docs


class Resolver:
    """\\input 的文件解析：先主文件所在目录（语言根），再稿件根（zh/ 的上一级），与 Marglot 一致。"""

    def __init__(self, main: Path):
        self.lang_root = main.parent
        self.roots = [main.parent] + ([main.parent.parent] if main.parent.name == "zh" else [])

    def resolve(self, name: str) -> Path | None:
        name = name.strip()
        for root in self.roots:
            for cand in ([name] if name.endswith(".tex") else [name + ".tex", name]):
                if (root / cand).is_file():
                    return (root / cand).resolve()
        return None

    def local(self, path: Path) -> str:
        for root in self.roots:
            try:
                return path.relative_to(root.resolve()).as_posix()
            except ValueError:
                continue
        return path.name


def is_structural(resolver: Resolver, target: Path, line: str, match: re.Match, in_env: bool) -> bool:
    """与 Marglot 相同：sections/ 与 supp/ 下、含 %%¶ 或章节命令的文件，以及独占一行的 \\input（不在环境里）。"""
    local = resolver.local(target)
    if local.startswith(("sections/", "supp/")):
        return True
    if local.startswith("shared/"):
        return False
    text = read_text(target)
    if "%%¶" in text or re.search(r"^[^%\n]*\\(?:chapter|(?:sub){0,2}section)\*?\s*[\[{]", text, re.M):
        return True
    return line.strip() == match[0] and not in_env


# ---------------------------------------------------------------------------
# 切块：与 Marglot 读取一致（空行分段；环境、花括号内不切）
# ---------------------------------------------------------------------------


@dataclass
class Chunk:
    line: int                  # 第一行的行号（0 起），编号行插在它前面
    kind: str                  # text / float
    heading: bool              # 块里有标题（章节命令）
    title: str | None = None   # 块里 \section / \chapter 的标题
    env: str | None = None     # 所在的透明环境（abstract 等）
    lines: list[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        return f"{'H:' if self.heading else ''}{self.kind}"


@dataclass
class FilePlan:
    path: Path
    local: str
    chunks: list[Chunk]
    marked: bool                # 已有 %%¶ 编号：不再加
    inputs: list[tuple[int, Path]] = field(default_factory=list)


def code_of(lines: list[str]) -> str:
    return "\n".join(uncomment(x).rstrip("\n").rstrip("\r") for x in lines).strip()


def finish_chunk(chunks: list[Chunk], start: int, lines: list[str], env: str | None) -> None:
    """把收集到的行收成一个块，并做三种归并：不可见的丢掉、纯标题并入下一块、纯公式并入上一块。"""
    code = code_of(lines)
    if not code or SKIP_FIRST.match(code):
        return
    rows = code.split("\n")
    title = SECTION_TITLE.search(code)
    chunk = Chunk(start, "float" if FLOAT_START.match(code) else "text", any(HEADING.match(x) for x in rows),
                  title[1] if title else None, env, lines)
    if all(HEADING.match(x) or re.match(r"\s*\\label\{", x) or not x.strip() for x in rows):
        # 标题（及其 \label）本身不成块：与后面的块合并，编号行放在标题前
        if chunks and chunks[-1].kind == "heading-only":
            chunks[-1].lines += lines
            chunks[-1].title = chunks[-1].title or chunk.title
        else:
            chunk.kind = "heading-only"
            chunks.append(chunk)
        return
    merged = bool(chunks) and chunks[-1].kind == "heading-only"
    if merged:
        pending = chunks.pop()
        chunk.line, chunk.heading = pending.line, True
        chunk.title = pending.title or chunk.title
        chunk.lines = pending.lines + lines
    if not merged and DISPLAY_MATH.match(code) and chunks and chunks[-1].kind == "text" and chunks[-1].env == env:
        chunks[-1].lines += lines  # 独立成段的公式属于上一段
        return
    chunks.append(chunk)


def plan_file(resolver: Resolver, path: Path, is_main: bool) -> FilePlan:
    text = read_text(path)
    lines = text.splitlines(keepends=True)
    plan = FilePlan(path, resolver.local(path), [], marked=any(MARKER.match(x) for x in lines))
    start = 0
    if is_main:
        start = next(i for i, x in enumerate(lines) if "\\begin{document}" in uncomment(x)) + 1
    stack: list[str] = []      # 非透明环境名
    env: str | None = None     # 当前透明环境
    depth = 0
    cur: list[str] = []
    cur_start = start

    def flush() -> None:
        finish_chunk(plan.chunks, cur_start, cur[:], env)
        cur.clear()

    for i in range(start, len(lines)):
        raw = lines[i]
        code = re.sub(r"\\\\", "", uncomment(raw))
        if is_main and "\\end{document}" in code:
            break
        # 独占一行的透明环境边界、结构性 \input：分隔符，自身不进块
        tokens = [(m[1], (m[2] or "").strip()) for m in BEGIN_END.finditer(code)]
        if len(tokens) == 1 and tokens[0][1] in TRANSPARENT and not stack and code.strip() == BEGIN_END.search(code)[0]:
            flush()
            env = TRANSPARENT[tokens[0][1]] if tokens[0][0] == "begin" else None
            continue
        target = None
        for m in INPUT.finditer(code):
            found = resolver.resolve(m[1])
            if found and is_structural(resolver, found, code, m, bool(stack)):
                target = found
        if target:
            flush()
            plan.inputs.append((i, target))
            continue
        if not cur and not raw.strip():
            continue
        if not cur:
            cur_start = i
        if not raw.strip() and depth == 0 and not stack:
            flush()
            continue
        cur.append(raw)
        for m in BEGIN_END.finditer(code):   # 环境栈：\begin/\end 与 \[ \]
            if m[0] == "\\[":
                stack.append("[")
            elif m[0] == "\\]":
                if "[" in stack:
                    stack.remove("[")
            elif m[1] == "begin":
                stack.append(m[2].strip())
            elif m[2].strip() in stack:
                del stack[len(stack) - 1 - stack[::-1].index(m[2].strip()):]
        depth = max(0, depth + len(re.findall(r"(?<!\\)\{", code)) - len(re.findall(r"(?<!\\)\}", code)))
    flush()
    plan.chunks = [c for c in plan.chunks if c.kind != "heading-only"]
    return plan


def walk(main: Path) -> list[FilePlan]:
    """按 \\input 顺序遍历一份主文件，返回各结构文件的切块（主文件第一）。"""
    resolver = Resolver(main)
    plans: list[FilePlan] = []
    seen: set[Path] = set()

    def visit(path: Path, is_main: bool) -> None:
        if path in seen:
            return
        seen.add(path)
        plan = plan_file(resolver, path, is_main)
        plans.append(plan)
        for _, target in plan.inputs:
            visit(target, False)

    visit(main.resolve(), True)
    return plans


# ---------------------------------------------------------------------------
# 编号
# ---------------------------------------------------------------------------


def slug(title: str | None, stem: str, index: int) -> str:
    """节标题 -> 编号前缀：关键词表，其次标题里的英文词，其次文件名，最后 s<序号>。"""
    for pattern, prefix in PREFIXES:
        if title and re.search(pattern, title, re.I):
            return prefix
    for source in (title or "", re.sub(r"^[\d_\-\s]+", "", stem)):
        word = re.search(r"[A-Za-z]{3,}", source)
        if word:
            return word[0].lower()[:5]
    return f"s{index}"


class Namer:
    """生成论文内唯一的编号：前缀-两位数字。"""

    def __init__(self, existing: set[str]):
        self.used = set(existing)
        self.counters: dict[str, int] = {}
        self.prefix = "front"
        self.sections = 0

    def enter(self, chunk: Chunk, stem: str) -> str:
        if chunk.title is not None:
            self.sections += 1
            self.prefix = slug(chunk.title, stem, self.sections)
        return {"abs": "abs", "kw": "kw"}.get(chunk.env or "", self.prefix)

    def new(self, prefix: str) -> str:
        while True:
            self.counters[prefix] = self.counters.get(prefix, 0) + 1
            name = f"{prefix}-{self.counters[prefix]:02d}"
            if name not in self.used:
                self.used.add(name)
                return name


def existing_ids(paper: Path) -> set[str]:
    ids: set[str] = set()
    for path in paper.rglob("*.tex"):
        if not any(p in SKIP_DIRS for p in path.relative_to(paper).parts):
            ids |= {m[1] for x in read_text(path).splitlines() if (m := MARKER.match(x))}
    return ids


def assign(plan: FilePlan, namer: Namer) -> list[str]:
    return [namer.new(namer.enter(c, Path(plan.local).stem)) for c in plan.chunks]


def plan_doc(doc: Doc, namer: Namer, report: dict) -> dict[Path, list[tuple[int, str]]]:
    """为一份文档规划插入：先按主稿（中文优先）编号，英文对应文件在块数与块类型序列一致时复用同一组编号。"""
    inserts: dict[Path, list[tuple[int, str]]] = {}
    namer.prefix = "front"   # 每份文档从“章节之前”重新开始，不沿用上一份文档的最后一节
    ids_of: dict[str, list[str]] = {}    # 中文侧 本地路径 -> 编号序列
    sig_of: dict[str, list[str]] = {}
    done: set[Path] = set()
    zh_plans = walk(doc.zh) if doc.zh else []
    en_plans = walk(doc.en) if doc.en else []
    zh_locals = {plan.local for plan in zh_plans}

    def put(plan: FilePlan, ids: list[str]) -> None:
        inserts[plan.path] = [(c.line, i) for c, i in zip(plan.chunks, ids)]
        report["files"].append({"file": str(plan.path), "status": "numbered",
                                "blocks": len(ids), "ids": f"{ids[0]} .. {ids[-1]}" if ids else ""})

    def skip(plan: FilePlan, why: str, status: str) -> None:
        report["files"].append({"file": str(plan.path), "status": status, "reason": why})

    for plan in zh_plans or en_plans:
        done.add(plan.path)
        if plan.marked:
            skip(plan, "已有 %%¶ 编号，跳过", "skipped_has_markers")
            continue
        ids = assign(plan, namer)
        ids_of[plan.local], sig_of[plan.local] = ids, [c.signature for c in plan.chunks]
        put(plan, ids)
    if not (zh_plans and en_plans):
        return inserts
    for plan in en_plans:
        if plan.path in done:
            continue
        if plan.marked:
            skip(plan, "已有 %%¶ 编号，跳过", "skipped_has_markers")
            continue
        sigs = [c.signature for c in plan.chunks]
        if plan.local not in zh_locals:   # 英文独有的文件：自己编号
            put(plan, assign(plan, namer))
            report["en_only"].append(plan.local)
        elif plan.local not in ids_of:    # 中文对应文件已有编号而英文没有：不猜
            report["manual_align"].append({"file": plan.local, "zh_blocks": "中文已有编号", "en_blocks": sigs})
            skip(plan, "中文对应文件已有编号、英文没有，需人工对齐", "manual_align")
        elif sigs == sig_of[plan.local]:
            put(plan, ids_of[plan.local])
        else:
            report["manual_align"].append({"file": plan.local, "zh_blocks": sig_of[plan.local], "en_blocks": sigs})
            skip(plan, "与中文对应文件的块数或类型序列不一致，英文未编号，需人工对齐", "manual_align")
    return inserts


def apply_inserts(inserts: dict[Path, list[tuple[int, str]]]) -> None:
    for path, items in inserts.items():
        lines = read_text(path).splitlines(keepends=True)
        for line_no, ident in sorted(items, reverse=True):
            target = lines[line_no]
            eol = "\r\n" if target.endswith("\r\n") else "\n"
            lines.insert(line_no, f"%%¶ {ident}{eol}")
        path.write_bytes("".join(lines).encode("utf-8"))


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------


def tex_tree(paper: Path, doc: Doc) -> list[dict]:
    rows = []
    for lang, main in doc.mains:
        for plan in walk(main):
            text = read_text(plan.path)
            rows.append({"lang": lang, "file": plan.path.relative_to(paper).as_posix(),
                         "cjk_ratio": round(cjk_ratio(text), 3),
                         "markers": sum(1 for x in text.splitlines() if MARKER.match(x)), "blocks": len(plan.chunks)})
    return rows


def git_state(paper: Path) -> dict:
    top = toplevel(paper)
    if top is None:
        return {"in_repo": False}
    status = git(paper, "status", "--porcelain", "--", ".").stdout.splitlines()
    return {"in_repo": True, "toplevel": str(top), "clean": not status, "changes": status[:20],
            "tag_exists": bool(git(paper, "tag", "--list", tag_name(paper)).stdout.strip())}


def gaps_of(paper: Path, docs: list[Doc], state: dict) -> list[str]:
    gaps = []
    if not docs:
        return ["没有找到含 \\begin{document} 的 .tex"]
    for i, doc in enumerate(docs, 1):
        tag = f"文档{i}（{(doc.zh or doc.en).relative_to(paper)}）"
        if doc.zh and not doc.en:
            gaps.append(f"{tag}：只有中文稿，没有英文稿（可以接入，页面按单语显示；英文稿放在上一级同名文件即成双语）")
        if doc.zh and doc.zh.parent.name != "zh" and doc.en:
            gaps.append(f"{tag}：中文稿应放在英文主文件同级的 zh/ 下")
        if doc.zh and cjk_ratio(read_text(doc.zh)) < 0.05:
            gaps.append(f"{tag}：zh 一侧的中文字符占比很低，请确认语言是否放反")
    if not (paper / "paper-review.toml").is_file():
        gaps.append("没有 paper-review.toml（接入时用 init-docs --write 生成）")
    if not list(paper.rglob("*.aux")):
        gaps.append("没有 .aux：先编译一遍，引用编号才与 PDF 一致")
    if state["in_repo"] and not state["clean"]:
        gaps.append("git 工作区有未提交改动：snapshot 会把本目录的改动先提交成“接入前原稿快照”")
    if not state["in_repo"]:
        gaps.append("不在 git 仓库里：snapshot 会在本目录 git init，并要求 --backup-dir 先做 tar.gz 备份")
    return gaps


def cmd_inspect(args: argparse.Namespace) -> int:
    paper = Path(args.paper).resolve()
    docs = pair_docs(paper, find_mains(paper))
    state = git_state(paper)
    result = {"paper": str(paper), "git": state, "tag": tag_name(paper),
              "docs": [{"zh": str(d.zh.relative_to(paper)) if d.zh else None,
                        "en": str(d.en.relative_to(paper)) if d.en else None, "files": tex_tree(paper, d)} for d in docs],
              "gaps": gaps_of(paper, docs, state),
              "suggested_layout": "<论文目录>/{paper-review.toml, manuscript/{main.tex, sections/, shared/, figures/, "
                                  "zh/{main.tex, sections/}}}；zh/ 是中文主稿，英文跟随；详见 docs/guide/manuscript.md"}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(f"论文目录：{paper}")
    print(f"git：{'仓库 ' + state['toplevel'] + ('，工作区干净' if state['clean'] else '，有未提交改动') if state['in_repo'] else '不在仓库里'}")
    for i, doc in enumerate(result["docs"], 1):
        print(f"\n文档 {i}：中文 {doc['zh']}  英文 {doc['en']}")
        for row in doc["files"]:
            print(f"  [{row['lang']}] {row['file']}  中文占比 {row['cjk_ratio']}  已有编号 {row['markers']}  可编号块 {row['blocks']}")
    print("\n与约定的差距：")
    for gap in result["gaps"] or ["无"]:
        print(f"  - {gap}")
    print(f"\n建议布局：{result['suggested_layout']}")
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    paper = Path(args.paper).resolve()
    name = tag_name(paper)
    top = toplevel(paper)
    if top is None and not args.backup_dir:
        raise OnboardError("论文不在 git 仓库里：必须用 --backup-dir 指定 tar.gz 备份目录，否则拒绝执行")
    if top is not None and git(paper, "tag", "--list", name).stdout.strip():
        raise OnboardError(f"tag {name} 已存在，不覆盖；原稿快照已经有了（git show {name} 查看）")
    result: dict = {"tag": name}
    if args.backup_dir:
        result["backup"] = backup_tarball(paper, Path(args.backup_dir).resolve())
    if top is None:
        git(paper, "init", "-q")
        gitignore = paper / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(GITIGNORE, encoding="utf-8")
        git(paper, "add", "-A", "--", ".")
        git(paper, *ident(paper), "commit", "-q", "-m", "接入 Marglot 前的原稿快照")
        result["git_init"] = True
    elif git(paper, "status", "--porcelain", "--", ".").stdout.strip():
        git(paper, "add", "-A", "--", ".")   # 只加本目录；暂存区里别处的改动不进这个提交
        git(paper, *ident(paper), "commit", "-q", "-m", f"接入 Marglot 前的原稿快照：{paper.name}", "--", ".")
        result["committed_changes"] = True
    if not git(paper, "ls-files", "--", ".").stdout.strip():
        raise OnboardError("本目录下没有被 git 跟踪的文件（可能整个目录被 .gitignore 忽略），无法保存原稿")
    commit = git(paper, "rev-parse", "HEAD").stdout.strip()
    git(paper, *ident(paper), "tag", "-a", name, commit, "-m", f"接入 Marglot 前的原稿：{paper.name}")
    result["commit"] = commit
    result["ignored_files"] = ignored_files(paper)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def ident(paper: Path) -> list[str]:
    """本机没配 git 身份时给一个占位身份（只用于这次提交与打 tag）。"""
    if git(paper, "config", "user.name", check=False).stdout.strip():
        return []
    return ["-c", "user.name=marglot-onboard", "-c", "user.email=marglot-onboard@localhost"]


def backup_tarball(paper: Path, backup_dir: Path) -> dict:
    if backup_dir == paper or paper in backup_dir.parents:
        raise OnboardError("--backup-dir 不能在论文目录内")
    backup_dir.mkdir(parents=True, exist_ok=True)
    archive = backup_dir / f"{paper.name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(paper, arcname=paper.name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (archive.parent / (archive.name + ".sha256")).write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return {"archive": str(archive), "sha256": digest}


def ignored_files(paper: Path) -> list[str]:
    """被 .gitignore 忽略、因此不在 tag 里的文件（可能是原稿的一部分，需要人看一眼）。"""
    out = git(paper, "status", "--porcelain", "--ignored", "--", ".").stdout.splitlines()
    return [x[3:] for x in out if x.startswith("!!")][:30]


def cmd_number(args: argparse.Namespace) -> int:
    paper = Path(args.paper).resolve()
    if args.write and not git(paper, "tag", "--list", tag_name(paper), check=False).stdout.strip():
        raise OnboardError(f"没有原稿快照 tag {tag_name(paper)}：先运行 snapshot，再 number --write")
    mains = [paper / m for m in args.main] if args.main else find_mains(paper)
    namer = Namer(existing_ids(paper))
    report: dict = {"files": [], "manual_align": [], "en_only": [], "written": args.write}
    inserts: dict[Path, list[tuple[int, str]]] = {}
    for doc in pair_docs(paper, mains):
        inserts.update(plan_doc(doc, namer, report))
    for row in report["files"]:
        row["file"] = Path(row["file"]).relative_to(paper).as_posix()
    report["inserted_lines"] = sum(len(v) for v in inserts.values())
    if args.write:
        apply_inserts(inserts)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.write:
        return cmd_verify(argparse.Namespace(paper=args.paper))
    print("\n以上是预演，未写盘；确认后加 --write。", file=sys.stderr)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    paper = Path(args.paper).resolve()
    name = tag_name(paper)
    if not git(paper, "tag", "--list", name, check=False).stdout.strip():
        raise OnboardError(f"没有原稿快照 tag {name}")
    names = [x for x in git(paper, "ls-tree", "-r", "-z", "--name-only", name, "--", ".").stdout.split("\0") if x]
    if not names:
        raise OnboardError(f"tag {name} 里没有本目录的文件")
    problems = []
    for rel in names:
        original = subprocess.run(["git", "-C", str(paper), "show", f"{name}:./{rel}"], capture_output=True).stdout
        path = paper / rel
        if not path.is_file():
            problems.append(f"{rel}：已被删除")
            continue
        current = path.read_bytes()
        if rel.endswith(".tex"):
            current = strip_new_markers(current, original)
        if current != original:
            problems.append(f"{rel}：除新增编号行外有改动")
    print(json.dumps({"tag": name, "checked_files": len(names), "problems": problems, "ok": not problems},
                     ensure_ascii=False, indent=2))
    if problems:
        print(f"\n原文被改动。恢复：git checkout {name} -- <文件>（详见 references/onboard.md）", file=sys.stderr)
    return 1 if problems else 0


def strip_new_markers(current: bytes, original: bytes) -> bytes:
    """去掉当前稿里本次新增的编号行：原稿里没有这个编号 id 的整行 %%¶。"""
    try:
        text, base = current.decode("utf-8"), original.decode("utf-8")
    except UnicodeDecodeError:
        return current
    old_ids = {m[1] for x in base.splitlines() if (m := MARKER.match(x))}
    kept = [x for x in text.splitlines(keepends=True) if not ((m := MARKER.match(x)) and m[1] not in old_ids)]
    return "".join(kept).encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect", help="只读检查")
    p.add_argument("paper")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect)
    p = sub.add_parser("snapshot", help="用 git 存原稿并打 tag")
    p.add_argument("paper")
    p.add_argument("--backup-dir", help="tar.gz 备份目录（论文不在 git 里时必填；不能在论文目录内）")
    p.set_defaults(func=cmd_snapshot)
    p = sub.add_parser("number", help="加 %%¶ 编号行（默认只预演）")
    p.add_argument("paper")
    p.add_argument("--write", action="store_true", help="真正写盘（需要先 snapshot）")
    p.add_argument("--main", action="append", help="只编这份主文件（相对论文目录，可重复）；默认编全部含 \\begin{document} 的文件")
    p.set_defaults(func=cmd_number)
    p = sub.add_parser("verify", help="核对除新增编号行外原文一字未改")
    p.add_argument("paper")
    p.set_defaults(func=cmd_verify)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except OnboardError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
