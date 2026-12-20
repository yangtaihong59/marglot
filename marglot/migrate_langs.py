"""``marglot migrate-langs``：把旧布局（英文在稿件根、中文在 zh/）迁到新布局 ``langs/<语言>/``。

不加 --write 只打印计划。迁移内容（DESIGN-multilang §10）：
  1. 英文的 main/supplementary/sections/supp/lang-en/latexmkrc/build 移入 langs/en/，zh/ 整个移为 langs/zh/；
     lang-en.tex、lang-zh.tex 改名 lang.tex，``\\input{lang-xx}`` 改为 ``\\input{lang}``；
  2. 每种语言一份 latexmkrc（稿件根进 TEXINPUTS 与 BIBINPUTS，输出在 langs/<语言>/build/），相对路径
     （latexmkrc 的 abs_path、\\graphicspath、``\\input{../..}`` 等）按新位置重算；
  3. 用 lang_sync 的 import_v1 在移动之前生成 v2 的 SYNC.json，并去掉 %%¶ 行上的 zh=（其余元数据保留）；
  4. glossary.tsv 表头改为语言代码；paper-review.toml 改为新格式（没有则按当前识别结果生成）；
  5. 单语稿件（只有一个 main.tex）不移文件，只改配置为 files = { 语言 = 主文件 }；
  6. 稿件不在 git 里时，--write 先整份 cp -a 到备份目录并写逐文件 sha256 清单（不用硬链接）；
  7. 任一步不能自动完成时拒绝 --write，并列出需要手工处理的项。
不改动稿件根以外的路径，不碰 paper-session/ 下的运行状态。
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import tools
from .config import declaration_toml

LANG_DIR = "langs"
EN_ITEMS = ("main.tex", "supplementary.tex", "sections", "supp", "latexmkrc")
ARTIFACT_SUFFIXES = (".aux", ".out", ".pdf", ".log", ".toc", ".lof", ".lot", ".bbl", ".blg", ".fls",
                     ".fdb_latexmk", ".synctex.gz", ".idx", ".hd", ".nav", ".snm")
SKIP_SCAN_DIRS = {".git", "build", "fonts", "node_modules", "__pycache__", ".venv"}
SCAN_SUFFIXES = {".yaml", ".yml", ".md", ".sh", ".py", ".toml", ".json", ".txt", ".cfg", ".tex", ".tsv", ""}
OLD_REF_PATTERNS = (re.compile(r"(?<![\w./-])zh/"), re.compile(r"\blang-(?:zh|en)\b"),
                    re.compile(r"(?<![\w./-])(?:sections|supp)/"))
MARKER = re.compile(r"^(\s*%%¶\s+\S+)(.*?)(\s*)$")
GRAPHICSPATH = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\}\s*)+)\}")
PATH_CMD = re.compile(r"\\(input|include|includegraphics|bibliography|externaldocument|lstinputlisting|includepdf)"
                      r"\s*((?:\[[^\]]*\]\s*)*)\{([^{}]*)\}")
HANDLED_KEYS = {"id", "name", "kind", "root", "zh", "en", "files", "main", "langs", "build", "build_dir", "sync",
                "page_limit", "icon"}


class Refuse(Exception):
    """不能自动完成：携带手工处理项。"""


# ---------------------------------------------------------------- 小工具
def _git_top(path: Path) -> Path | None:
    done = tools.run("core", ["git", "-C", str(path), "rev-parse", "--show-toplevel"], timeout=60)
    return Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else None


def _tracked(top: Path, path: Path) -> bool:
    done = tools.run("core", ["git", "-C", str(top), "ls-files", "--", str(path)], timeout=60)
    return done.returncode == 0 and bool(done.stdout.strip())


def _dirty(top: Path, path: Path) -> list[str]:
    done = tools.run("core", ["git", "-C", str(top), "status", "--porcelain", "--", str(path)], timeout=60)
    return [line for line in done.stdout.splitlines() if line.strip()]


def _ignored(top: Path | None, paths: list[Path]) -> set[Path]:
    """被 git 忽略的路径子集（非 git 稿件返回空集）。"""
    if top is None or not paths:
        return set()
    data = "\0".join(str(p) for p in paths) + "\0"
    done = tools.run("core", ["git", "-C", str(top), "check-ignore", "-z", "--stdin"], timeout=120, input_data=data)
    return {Path(s) for s in done.stdout.split("\0") if s} if done.returncode in (0, 1) else set()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_lang_sync():
    path = Path(__file__).resolve().parent / "ext" / "lang_sync" / "lang_sync.py"
    spec = importlib.util.spec_from_file_location("marglot_lang_sync_for_migrate", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def _rel(path: Path, base: Path) -> str:
    return Path(os.path.relpath(path, base)).as_posix()


# ---------------------------------------------------------------- 路径映射
class Mapping:
    """旧位置 -> 新位置（绝对路径）。只关心稿件根 ms 下被移动的东西。"""

    def __init__(self, ms: Path, en_moved: dict[str, str], zh_dir: bool) -> None:
        self.ms = ms
        self.en_moved = en_moved  # 稿件根下的名字 -> langs/en/ 下的名字
        self.zh_dir = zh_dir

    def new(self, old: Path) -> Path:
        old = Path(os.path.normpath(old))
        try:
            rest = old.relative_to(self.ms)
        except ValueError:
            return old
        parts = rest.parts
        if not parts:
            return old
        if parts[0] == "zh" and self.zh_dir:
            tail = ("lang.tex",) + parts[2:] if len(parts) >= 2 and parts[1] == "lang-zh.tex" else parts[1:]
            return self.ms / LANG_DIR / "zh" / Path(*tail) if tail else self.ms / LANG_DIR / "zh"
        if parts[0] in self.en_moved:
            return self.ms / LANG_DIR / "en" / self.en_moved[parts[0]] / Path(*parts[1:]) if len(parts) > 1 \
                else self.ms / LANG_DIR / "en" / self.en_moved[parts[0]]
        return old

    def rebase(self, entry: str, old_dir: Path, new_dir: Path) -> str:
        """旧目录里的相对路径 entry -> 新目录里的相对路径（保留末尾斜杠）。"""
        if not entry or entry.startswith(("/", "~", "$")) or re.match(r"^[A-Za-z]:", entry):
            return entry
        target = self.new(old_dir / entry)
        out = _rel(target, new_dir)
        if entry.endswith("/") and not out.endswith("/"):
            out += "/"
        return out


def rebase_tex(text: str, mapping: Mapping, old_dir: Path, new_dir: Path, lang: str) -> tuple[str, list[str]]:
    """\\input{lang-xx}->\\input{lang}；\\graphicspath 与 ../ 开头的路径按新位置重算。返回 (新文本, 改动说明)。"""
    changes: list[str] = []

    def commented(match: re.Match) -> bool:
        start = text.rfind("\n", 0, match.start()) + 1
        return "%" in text[start:match.start()].replace("\\%", "")

    def lang_input(match: re.Match) -> str:
        if commented(match):
            return match.group(0)
        changes.append(f"\\input{{lang-{lang}}} -> \\input{{lang}}")
        return match.group(0).replace(f"lang-{lang}.tex", "lang").replace(f"lang-{lang}", "lang")

    text = re.sub(r"\\(?:input|include)\s*\{lang-" + re.escape(lang) + r"(?:\.tex)?\}", lang_input, text)

    def graphics(match: re.Match) -> str:
        if commented(match):
            return match.group(0)
        def one(entry: re.Match) -> str:
            new = mapping.rebase(entry.group(1), old_dir, new_dir)
            if new != entry.group(1):
                changes.append(f"\\graphicspath {entry.group(1)} -> {new}")
            return "{" + new + "}"
        return "\\graphicspath{" + re.sub(r"\{([^{}]*)\}", one, match.group(1)) + "}"

    text = GRAPHICSPATH.sub(graphics, text)

    def paths(match: re.Match) -> str:
        if commented(match):
            return match.group(0)
        items = match.group(3).split(",")
        out = []
        for item in items:
            core = item.strip()
            if core.startswith("../"):
                new = mapping.rebase(core, old_dir, new_dir)
                if new != core:
                    changes.append(f"\\{match.group(1)} {core} -> {new}")
                item = item.replace(core, new)
            out.append(item)
        return f"\\{match.group(1)}{match.group(2) and ' ' + match.group(2).strip() or ''}{{{','.join(out)}}}" \
            if any(i.strip().startswith("../") for i in items) else match.group(0)

    text = PATH_CMD.sub(paths, text)
    return text, changes


def widen_graphicspath(text: str) -> tuple[str, list[str]]:
    r"""共用文件（shared/）里的 \graphicspath 在新旧目录深度下都要能用：
    对每个 ``../`` 开头的条目补一个多上两级的候选（langs/<lang>/ 比旧位置深两级）。"""
    changes: list[str] = []

    def one(match: re.Match) -> str:
        start = text.rfind("\n", 0, match.start()) + 1
        if "%" in text[start:match.start()].replace("\\%", ""):
            return match.group(0)
        entries = re.findall(r"\{([^{}]*)\}", match.group(1))
        out = list(entries)
        for e in entries:
            if e.startswith("../") and "../../" + e not in out:
                out.append("../../" + e)
                changes.append("\\graphicspath 补候选 ../../" + e)
        return "\\graphicspath{" + "".join("{" + e + "}" for e in out) + "}"

    return GRAPHICSPATH.sub(one, text), changes


def strip_zh_marks(text: str) -> tuple[str, int]:
    """去掉 %%¶ 行上的 zh=<值>，其余元数据保留。指纹取标记行之后的正文，不受影响。"""
    n = 0
    out = []
    for line in text.splitlines(keepends=True):
        match = MARKER.match(line.rstrip("\r\n"))
        if match and re.search(r"(?:^|\s)zh=\S+", match.group(2)):
            rest = re.sub(r"(?:^|\s+)zh=\S+", "", match.group(2))
            tail = line[len(line.rstrip("\r\n")):]
            line = match.group(1) + rest + match.group(3) + tail
            n += 1
        out.append(line)
    return "".join(out), n


# ---------------------------------------------------------------- latexmkrc
def build_rc(old_text: str | None, mapping: Mapping, old_dir: Path, new_dir: Path, lang: str, pdf_mode: int) -> str:
    sep = "$search_path_separator"
    lines: list[str] = []
    if old_text:
        for raw in old_text.splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            raw = re.sub(r"abs_path\('([^']*)'\)", lambda m: "abs_path('" + mapping.rebase(m.group(1), old_dir, new_dir).rstrip("/") + "')", raw)
            raw = re.sub(r"(\$out_dir\s*=\s*)'[^']*'", r"\1'build'", raw)
            lines.append(raw)
    body = "\n".join(lines)
    root = _rel(mapping.ms, new_dir)
    head = [f"# {lang} 稿的编译设置（marglot migrate-langs 生成）：在本目录运行 latexmk，输出到 build/。",
            f"# 稿件根（{root}）加入 TEXINPUTS 与 BIBINPUTS，使 shared/、*.bib 等共用文件可被解析。"]
    out = head[:]
    if "use Cwd" not in body:
        out.append("use Cwd qw(abs_path);")
    out += lines if lines else []
    if "TEXINPUTS" not in body:
        out.append(f"$ENV{{'TEXINPUTS'}} = '.' . {sep} . abs_path('{root}') . {sep} . ($ENV{{'TEXINPUTS'}} // '');")
    elif f"abs_path('{root}')" not in body.split("TEXINPUTS", 1)[1].split("\n", 1)[0]:
        out.append(f"$ENV{{'TEXINPUTS'}} = $ENV{{'TEXINPUTS'}} . {sep} . abs_path('{root}');")
    if "BIBINPUTS" not in body:
        out.append(f"ensure_path('BIBINPUTS', abs_path('{root}'));")
    elif f"abs_path('{root}')" not in "\n".join(l for l in lines if "BIBINPUTS" in l):
        out.append(f"ensure_path('BIBINPUTS', abs_path('{root}'));")
    if "$pdf_mode" not in body:
        out.append(f"$pdf_mode = {pdf_mode};")
    if "$out_dir" not in body:
        out.append("$out_dir = 'build';")
    if pdf_mode == 5 and "$xelatex" not in body:
        out.append("$xelatex = 'xelatex -synctex=1 %O %S';")
    if pdf_mode == 1 and "$pdflatex" not in body:
        out.append("$pdflatex = 'pdflatex -synctex=1 %O %S';")
    return "\n".join(out) + "\n"


def _pdf_mode(cmds, lang: str) -> int:
    text = " ".join(cmds if isinstance(cmds, list) else [str(cmds or "")])
    if "-lualatex" in text:
        return 4
    if "-xelatex" in text or (lang == "zh" and "-pdf" not in text):
        return 5
    return 1


# ---------------------------------------------------------------- toml
def _split_blocks(text: str) -> tuple[list[str], list[str]]:
    """把文本按 [[docs]] 切开：返回 (前导行, 块列表)；块含到下一个顶层表头之前的行，其后的 [render...] 归入尾部。"""
    lines = text.splitlines(keepends=True)
    head: list[str] = []
    blocks: list[list[str]] = []
    tail: list[str] = []
    state = "head"
    for line in lines:
        if re.match(r"^\[\[docs\]\]\s*(#.*)?$", line):
            blocks.append([line])
            state = "doc"
        elif re.match(r"^\s*\[", line) and state in ("doc", "tail"):
            state = "tail"
            tail.append(line)
        elif state == "head":
            head.append(line)
        elif state == "doc":
            blocks[-1].append(line)
        else:
            tail.append(line)
    return head, ["".join(b) for b in blocks] + ["".join(tail)]


def transform_toml(text: str, ms: Path, paper_dir: Path, bilingual: bool, mono_langs: list[str]) -> tuple[str, list[str], list[dict]]:
    """返回 (新文本, 手工项, 迁移的文档摘要)。"""
    data = tomllib.loads(text)
    manual: list[str] = []
    migrated: list[dict] = []
    head, blocks = _split_blocks(text)
    docs = data.get("docs", [])
    tail = blocks.pop()
    new_blocks: list[str] = []
    for item, block in zip(docs, blocks, strict=True):
        root = (paper_dir / item.get("root", ".")).resolve()
        legacy = {k: item[k] for k in ("zh", "en") if k in item}
        if root != ms.resolve() or not legacy or "files" in item or "main" in item:
            new_blocks.append(block)
            continue
        did = item["id"]
        fields: dict = {k: item[k] for k in ("id", "name", "kind", "root") if k in item}
        info = {"id": did, "files_old": legacy}
        if len(legacy) == 2:
            zh, en = legacy["zh"], legacy["en"]
            if not bilingual:
                manual.append(f"文档 {did} 声明了 zh 与 en 两侧，但稿件目录不是双语旧布局")
            if zh != f"zh/{en}" or "/" in en:
                manual.append(f"文档 {did} 的 zh={zh!r} 与 en={en!r} 不是 zh/<名> 对 <名> 的形式，无法套用 main 模板")
            fields["main"] = en
            fields["build_dir"] = "build"
            build_old = item.get("build_dir", "build")
            raw = item.get("build")
            if isinstance(raw, dict):
                vals = list(raw.values())
                fields["build"] = {"default": vals[0]} if vals and all(v == vals[0] for v in vals) and len(raw) >= 2 else raw
            elif raw is not None:
                fields["build"] = {"default": raw}
            info.update(mode="main-template", build_dir_old=build_old, main=en,
                        pdf_mode={l: _pdf_mode((raw.get(l) if isinstance(raw, dict) else raw) or "", l) for l in ("zh", "en")})
        else:
            lang, path = next(iter(legacy.items()))
            fields["files"] = {lang: path}
            fields["build_dir"] = item.get("build_dir", "build")
            if "build" in item:
                fields["build"] = item["build"]
            info.update(mode="files", build_dir_old=item.get("build_dir", "build"))
        for key in ("sync", "page_limit", "icon"):
            if key in item:
                fields[key] = item[key]
        for key, value in item.items():
            if key not in HANDLED_KEYS:
                fields[key] = value
        new_blocks.append("[[docs]]\n" + "".join(f"{k} = {_toml_value(v)}\n" for k, v in fields.items()) + "\n")
        migrated.append(info)
    if "langs" not in data:
        langs = ["zh", "en"] if bilingual else mono_langs
        marker = [i for i, l in enumerate(head) if l.strip() and not l.lstrip().startswith("#")]
        head = head + ([] if not head or head[-1].strip() == "" else ["\n"]) + [f"langs = {_toml_value(langs)}\n", "\n"]
    out = "".join(head) + "".join(new_blocks) + tail
    tomllib.loads(out)
    return out, manual, migrated


# ---------------------------------------------------------------- 引用扫描
SECTION_REF = re.compile(r"(?<![\w./-])((?:sections|supp)/[^\s{}\"',)]*)")
HISTORY_HINTS = ("记录", "备案", "round")
CODE_SUFFIXES = (".sh", ".toml", ".yaml", ".yml", ".json", ".py", ".cfg")


def scan_old_refs(paper_dir: Path, ms: Path | None = None) -> list[tuple[str, int, str]]:
    """扫描旧路径写法：zh/、lang-zh|en、以及稿件根下仍存在的 sections/ supp/ 引用。返回 (相对 paper_dir 的路径, 行号, 行文)。"""
    hits: list[tuple[str, int, str]] = []
    for dirpath, dirnames, filenames in os.walk(paper_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_SCAN_DIRS and not d.startswith(".git"))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if name in ("SYNC.json", "SYNC.md") or path.suffix.lower() not in SCAN_SUFFIXES or path.is_symlink():
                continue
            rel = path.relative_to(paper_dir).as_posix()
            if rel.startswith(f"{LANG_DIR}/") or "/langs/" in rel:
                continue
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                hit = bool(OLD_REF_PATTERNS[0].search(line) or OLD_REF_PATTERNS[1].search(line))
                if not hit and ms is not None and path.is_relative_to(ms):
                    for m in SECTION_REF.finditer(line):
                        tok = m.group(1).rstrip(".;:")
                        if (ms / tok).exists() or (ms / (tok + ".tex")).exists():
                            hit = True
                            break
                if hit:
                    hits.append((rel, number, line.strip()[:160]))
    return hits


def classify_ref(rel: str, line: str) -> str:
    """a 影响功能（脚本、配置、路径命令）；b 仅说明文字；c 历史记录。"""
    low = rel.lower()
    name = low.rsplit("/", 1)[-1]
    if name.startswith("sync-changes") or "zh_en_sync" in low or any(k in rel for k in HISTORY_HINTS):
        return "c"
    stripped = line.strip()
    if low.endswith((".md", ".txt", ".tsv")) or stripped.startswith(("%", "#", "//")):
        return "b"
    if low.endswith(".tex") and not (PATH_CMD.search(line) or GRAPHICSPATH.search(line)):
        return "b"
    return "a"


def rewrite_unmoved(rel: str, text: str, protect: set[str], mapping: "Mapping") -> tuple[str, list[int]]:
    """改写不随目录移动的文件（build_all.sh 一类脚本、extended 一类未迁移文档）。返回 (新文本, 改动行号)。"""
    low = rel.lower()
    ms = mapping.ms
    lines = text.split("\n")
    changed: list[int] = []
    for idx, line in enumerate(lines):
        new = line
        stripped = line.strip()
        if low.endswith(".tex"):
            if stripped.startswith("%"):
                continue
            new = re.sub(r"(\\(?:input|include)\s*\{)lang-(zh|en)(?:\.tex)?\}", lambda m: f"{m.group(1)}langs/{m.group(2)}/lang}}", new)
            new = _extdoc(new, protect, mapping)
            if "\\graphicspath" in new:
                new = GRAPHICSPATH.sub(lambda m: "\\graphicspath{" + re.sub(r"\{([^{}]*)\}", lambda e: "{" + mapping.rebase(e.group(1), ms, ms) + "}", m.group(1)) + "}", new)
        elif low.endswith(".sh"):
            if stripped.startswith("#"):
                continue
            new = _rewrite_shell_line(new)
        if new != line:
            lines[idx] = new
            changed.append(idx + 1)
    return "\n".join(lines), changed


def _extdoc(line: str, protect: set[str], mapping: "Mapping") -> str:
    def one(m: re.Match) -> str:
        arg = m.group(2)
        if not arg.startswith("build/"):
            return m.group(0)
        if arg.split("/")[1] in protect:
            return m.group(0)
        return f"{m.group(1)}{{langs/en/{arg}}}"
    return re.sub(r"(\\externaldocument\s*(?:\[[^\]]*\]\s*)*)\{([^{}]*)\}", one, line)


SHELL_ROOT_CMD = re.compile(r"^(\s*)(\$\w+|latexmk)((?:\s+-\S+)*)\s+(main|supplementary)\.tex(.*)$")


def _rewrite_shell_line(line: str) -> str:
    if "cd " not in line:
        m = SHELL_ROOT_CMD.match(line)
        if m and "-outdir" not in m.group(3) and "&&" not in line and ";" not in m.group(5):
            return f"{m.group(1)}(cd langs/en && {m.group(2)}{m.group(3)} {m.group(4)}.tex{m.group(5).rstrip()})"
    line = re.sub(r"\bcd\s+zh\b(?!/)", "cd langs/zh", line)
    line = re.sub(r"(?<![\w./-])zh/build/", "langs/zh/build/", line)
    line = re.sub(r"(?<![\w./-])build/(main|supplementary)\b", r"langs/en/build/\1", line)
    return line


def summarize_refs(hits, pdir: Path, ms: Path, mapping: "Mapping", protect: set[str]) -> tuple[dict, dict]:
    """给每处引用定类；对类 a 中可自动改写的做改写预案。返回 (old_refs 摘要, {abs_path: 新文本})。"""
    moved_tops = set(mapping.en_moved) | {"zh"}
    rewrites: dict[str, str] = {}
    cache: dict[str, tuple[str, set[int]]] = {}
    out: dict = {"a_auto": [], "a_manual": [], "b": [], "c": [], "moved_ok": 0}
    # 先对稿件根下不随目录移动的脚本/tex 试改写（这些文件未必含旧写法关键字，如 build_all.sh 里的 `$L main.tex`）
    for dirpath, dirnames, filenames in os.walk(ms):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_SCAN_DIRS and not d.startswith(".git") and d != LANG_DIR)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix not in (".tex", ".sh") or path.is_symlink():
                continue
            rel_ms = path.relative_to(ms)
            if rel_ms.parts[0] in moved_tops:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            new, changed = rewrite_unmoved(rel_ms.as_posix(), text, protect, mapping)
            if changed:
                rel = path.relative_to(pdir).as_posix()
                cache[rel] = (new, set(changed))
                rewrites[str(path)] = new
                src = text.split("\n")
                for n in changed:
                    out["a_auto"].append(f"{rel}:{n}: {src[n - 1].strip()[:160]}")
    auto_seen = set(out["a_auto"])
    ignored = _ignored(_git_top(pdir), [pdir / r for r in sorted({h[0] for h in hits})])
    for rel, number, line in hits:
        label = f"{rel}:{number}: {line}"
        path = pdir / rel
        if path in ignored:
            out["c"].append(label)  # 被 git 忽略：会话/历史材料
            continue
        if rel != "paper-review.toml" and not path.is_relative_to(ms):
            out["b"].append(label)  # 稿件根目录以外：不属于本稿编译链
            continue
        cls = classify_ref(rel, line)
        try:
            ms_rel = path.relative_to(ms)
        except ValueError:
            ms_rel = None
        if cls == "a" and ms_rel is not None and ms_rel.parts[0] in moved_tops:
            out["moved_ok"] += 1  # 随目录一起移动，由 rebase_tex 处理
            continue
        if cls == "a":
            if rel in cache and number in cache[rel][1]:
                continue  # 已在上面计入自动改写
            if rel.endswith("paper-review.toml"):
                if label not in auto_seen:
                    out["a_auto"].append(label)  # transform_toml 负责
                continue
            out["a_manual"].append(label)
        else:
            out[cls].append(label)
    out["counts"] = {"a": len(out["a_auto"]) + len(out["a_manual"]), "a_auto": len(out["a_auto"]),
                     "a_manual": len(out["a_manual"]), "b": len(out["b"]), "c": len(out["c"]),
                     "moved_ok": out["moved_ok"]}
    return out, rewrites


# ---------------------------------------------------------------- 计划
def make_plan(cfg, paper, args) -> dict:
    ms = Path(os.path.abspath(paper.manuscript))
    pdir = Path(os.path.abspath(paper.dir))
    plan: dict = {"paper": paper.name, "manuscript": str(ms), "mode": None, "git": None, "moves": [], "edits": [],
                  "manual": [], "warnings": [], "sync": None, "toml": None, "old_refs": None, "backup": None}
    top = _git_top(ms)
    in_git = bool(top and _tracked(top, ms))
    plan["git"] = str(top) if in_git else None
    toml_path = pdir / "paper-review.toml"
    en_main, zh_main = ms / "main.tex", ms / "zh" / "main.tex"
    migrated_already = False
    for cand in (ms, pdir / "manuscript-ieee", pdir / "manuscript"):
        if (cand / LANG_DIR).is_dir() and any((d / "main.tex").is_file() for d in (cand / LANG_DIR).glob("*")):
            migrated_already, ms = True, cand
            plan["manuscript"] = str(ms)
    if migrated_already:
        plan["mode"] = "already-migrated"
        plan["warnings"].append(f"{ms / LANG_DIR} 已有语言目录，无需迁移")
        return plan
    bilingual = en_main.is_file() and zh_main.is_file()
    if bilingual:
        plan["mode"] = "bilingual"
    else:
        plan["mode"] = "config-only"
    old_text = toml_path.read_text(encoding="utf-8") if toml_path.is_file() else declaration_toml(paper)
    if not toml_path.is_file():
        plan["warnings"].append("论文目录没有 paper-review.toml：按当前识别结果生成")
    mono = []
    if not bilingual:
        data = tomllib.loads(old_text)
        for item in data.get("docs", []):
            for key in ("zh", "en"):
                if key in item and key not in mono:
                    mono.append(key)
        if not mono:
            plan["manual"].append("单语稿件但配置里没有 zh/en 主文件声明")
    try:
        new_toml, manual, migrated = transform_toml(old_text, ms, pdir, bilingual, mono)
    except (tomllib.TOMLDecodeError, KeyError) as exc:
        plan["manual"].append(f"paper-review.toml 无法改写：{exc}")
        return plan
    plan["manual"] += manual
    plan["toml"] = {"path": str(toml_path), "new": new_toml, "docs": migrated, "existed": toml_path.is_file()}
    if not bilingual:
        if not migrated:
            plan["mode"] = "nothing"
            plan["warnings"].append("没有需要改写的旧格式文档声明")
        return plan
    # 文件移动
    en_moved: dict[str, str] = {}
    moves: list[tuple[Path, Path]] = []
    for name in EN_ITEMS:
        if (ms / name).exists():
            en_moved[name] = name
    if (ms / "lang-en.tex").is_file():
        en_moved["lang-en.tex"] = "lang.tex"
    else:
        plan["warnings"].append("英文缺少 lang-en.tex，跳过改名")
    if (ms / "zh" / "lang-zh.tex").is_file() is False:
        plan["warnings"].append("中文缺少 zh/lang-zh.tex，跳过改名")
    protect: set[str] = set()
    if (ms / "build").is_dir():
        # 未迁移文档（如 extended）的输出若落在 build/ 之下，保留在原处
        data = tomllib.loads(old_text)
        for item in data.get("docs", []):
            if (pdir / item.get("root", ".")).resolve() == ms.resolve() and ("zh" in item and "en" in item):
                continue
            base = (pdir / item.get("root", ".")).resolve() / (item.get("files", {}).get("en") or item.get("en") or item.get("zh") or "x")
            outdir = (base.parent / item.get("build_dir", "build")).resolve()
            try:
                parts = outdir.relative_to((ms / "build").resolve()).parts
            except ValueError:
                continue
            if parts:
                protect.add(parts[0])
        en_moved["build"] = "build"
    for name, dst in en_moved.items():
        src = ms / name
        if name == "build" and protect:
            for child in sorted(src.iterdir()):
                if child.name in protect:
                    plan["warnings"].append(f"build/{child.name} 是未迁移文档的输出目录，原地保留")
                else:
                    moves.append((child, ms / LANG_DIR / "en" / "build" / child.name))
            continue
        moves.append((src, ms / LANG_DIR / "en" / dst))
    moves.append((ms / "zh", ms / LANG_DIR / "zh"))
    for src, dst in moves:
        if dst.exists():
            plan["manual"].append(f"目标已存在：{dst}")
    mapping = Mapping(ms, {k: v for k, v in en_moved.items() if k != "build" or not protect}, True)
    mapping.build_partial = protect
    plan["moves"] = [{"src": str(s.relative_to(ms)), "dst": str(d.relative_to(ms)),
                      "how": "git mv" if in_git and _tracked(top, s) else "mv"} for s, d in moves]
    if (ms / "zh" / "lang-zh.tex").is_file():
        plan["moves"].append({"src": "langs/zh/lang-zh.tex", "dst": "langs/zh/lang.tex", "how": "git mv" if in_git else "mv"})
    # 改写预览
    for lang, old_dir in (("en", ms), ("zh", ms / "zh")):
        new_dir = ms / LANG_DIR / lang
        for tex in sorted(old_dir.rglob("*.tex")):
            rel = tex.relative_to(old_dir)
            if lang == "en" and (rel.parts[0] not in ("main.tex", "supplementary.tex", "sections", "supp", "lang-en.tex")):
                continue
            if any(p in SKIP_SCAN_DIRS for p in rel.parts):
                continue
            try:
                text = tex.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                plan["warnings"].append(f"非 UTF-8 文件未处理：{tex}")
                continue
            new_old_dir = tex.parent
            new_text, changes = rebase_tex(text, mapping, new_old_dir, mapping.new(new_old_dir) if new_old_dir != ms else new_dir, lang)
            _, nzh = strip_zh_marks(new_text)
            if changes or nzh:
                plan["edits"].append({"file": str(tex.relative_to(ms)), "changes": changes + ([f"去掉 {nzh} 处 zh="] if nzh else [])})
    for tex in sorted((ms / "shared").rglob("*.tex")) if (ms / "shared").is_dir() else []:
        try:
            _, changes = widen_graphicspath(tex.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
        if changes:
            plan["edits"].append({"file": str(tex.relative_to(ms)), "changes": changes})
    # 同步状态
    syncmod = _load_lang_sync()
    tmp = Path(tempfile.mkdtemp(prefix="marglot-migrate-"))
    try:
        try:
            result = syncmod.import_v1(ms, tmp / "SYNC.json")
            plan["sync"] = {k: result[k] for k in ("paragraphs", "zh_marker_missing", "en_only", "kept_old_en", "used_current_en", "retired_ids")}
            if result["zh_marker_missing"]:
                plan["warnings"].append(f"{len(result['zh_marker_missing'])} 个英文编号没有 zh= 标记，迁移后无同步基线（状态为待同步）")
        except (ValueError, OSError, KeyError) as exc:
            plan["manual"].append(f"import_v1 失败：{exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if in_git and not getattr(args, "allow_dirty", False):
        dirty = _dirty(top, pdir)
        if dirty:
            plan["manual"].append(f"git 工作区有未提交改动（{len(dirty)} 项，如 {dirty[0].strip()}）；先提交或加 --allow-dirty")
    refs, rewrites = summarize_refs(scan_old_refs(pdir, ms), pdir, ms, mapping, protect)
    plan["old_refs"] = refs
    plan["_rewrites"] = rewrites
    for item in refs["a_manual"]:
        plan["manual"].append(f"旧路径引用无法自动改写（类 a）：{item}")
    for path, _ in rewrites.items():
        plan["edits"].append({"file": str(Path(path).relative_to(ms)) if Path(path).is_relative_to(ms) else path,
                              "changes": ["旧路径改写（脚本/未迁移文档）"]})
    plan["_mapping"] = mapping
    plan["_en_moved"] = en_moved
    return plan


# ---------------------------------------------------------------- 执行
def backup_tree(src: Path, dest: Path) -> dict:
    if dest.exists():
        raise Refuse([f"备份目录已存在：{dest}"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(src, dest, symlinks=True)
    except (OSError, shutil.Error) as exc:
        raise Refuse([f"备份失败：{exc}"])
    manifest = dest.parent / f"{dest.name}.sha256"
    count = 0
    with manifest.open("w", encoding="utf-8") as out:
        for dirpath, _, filenames in os.walk(dest):
            for name in sorted(filenames):
                p = Path(dirpath) / name
                if p.is_symlink():
                    continue
                out.write(f"{_sha256(p)}  {p.relative_to(dest).as_posix()}\n")
                count += 1
    # 校验备份与原件逐文件一致
    for dirpath, _, filenames in os.walk(src):
        for name in filenames:
            s = Path(dirpath) / name
            d = dest / s.relative_to(src)
            if not s.is_symlink() and (not d.is_file() or _sha256(s) != _sha256(d)):
                raise Refuse([f"备份校验不一致：{s}"])
    return {"dir": str(dest), "manifest": str(manifest), "files": count}


def _move(top: Path | None, src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if top and _tracked(top, src):
        done = tools.run("core", ["git", "-C", str(top), "mv", "--", str(src), str(dst)], timeout=60)
        if done.returncode != 0:
            raise OSError(f"git mv {src} 失败：{done.stderr.strip()}")
    else:
        shutil.move(str(src), str(dst))


def apply_plan(plan: dict, paper, args) -> dict:
    ms = Path(plan["manuscript"])
    pdir = Path(os.path.abspath(paper.dir))
    top = Path(plan["git"]) if plan["git"] else None
    mapping: Mapping = plan["_mapping"]
    en_moved = plan["_en_moved"]
    result: dict = {}
    if not top:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        root = args.backup_dir or Path(os.environ.get("MARGLOT_BACKUP_ROOT") or Path.home() / ".local/state/marglot/backups")
        dest = Path(root) / f"backup-{paper.name}-{stamp}" if not args.backup_dir else Path(args.backup_dir)
        if args.backup_dir and not str(args.backup_dir).strip():
            raise Refuse(["--backup-dir 为空"])
        result["backup"] = backup_tree(pdir, dest)
    syncmod = _load_lang_sync()
    tmp = Path(tempfile.mkdtemp(prefix="marglot-migrate-"))
    try:
        syncmod.import_v1(ms, tmp / "SYNC.json")  # 必须在移动之前
        state_text = (tmp / "SYNC.json").read_text(encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 记下旧 latexmkrc 与旧目录，移动之后再生成
    old_rc = {"en": (ms / "latexmkrc").read_text(encoding="utf-8") if (ms / "latexmkrc").is_file() else None,
              "zh": (ms / "zh" / "latexmkrc").read_text(encoding="utf-8") if (ms / "zh" / "latexmkrc").is_file() else None}
    (ms / LANG_DIR).mkdir(exist_ok=True)
    for item in plan["moves"]:
        src, dst = ms / item["src"], ms / item["dst"]
        if item["src"] == "langs/zh/lang-zh.tex":
            _move(top, src, dst)
            continue
        _move(top, src, dst)
    # 文本改写
    docs = plan["toml"]["docs"]
    modes = {l: 1 for l in ("zh", "en")}
    for d in docs:
        for l, m in d.get("pdf_mode", {}).items():
            modes[l] = max(modes[l], m) if m != 1 else modes[l]
    stripped = 0
    for lang in ("en", "zh"):
        new_dir = ms / LANG_DIR / lang
        old_dir = ms if lang == "en" else ms / "zh"
        for tex in sorted(new_dir.rglob("*.tex")):
            rel = tex.relative_to(new_dir)
            if rel.parts[0] in SKIP_SCAN_DIRS:
                continue
            text = tex.read_text(encoding="utf-8")
            old_file_dir = old_dir / rel.parent
            if lang == "en" and rel.parts[0] == "lang.tex":
                old_file_dir = ms
            text2, _ = rebase_tex(text, mapping, old_file_dir, tex.parent, lang)
            text2, n = strip_zh_marks(text2)
            stripped += n
            if text2 != text:
                tex.write_bytes(text2.encode("utf-8")) if False else tex.write_text(text2, encoding="utf-8", newline="")
        rc = build_rc(old_rc[lang], mapping, old_dir, new_dir, lang, modes[lang])
        (new_dir / "latexmkrc").write_text(rc, encoding="utf-8")
    for tex in sorted((ms / "shared").rglob("*.tex")) if (ms / "shared").is_dir() else []:
        text = tex.read_text(encoding="utf-8")
        text2, _ = widen_graphicspath(text)
        if text2 != text:
            tex.write_text(text2, encoding="utf-8", newline="")
    for path, new_text in plan.get("_rewrites", {}).items():
        Path(path).write_text(new_text, encoding="utf-8", newline="")
    # 旧 build_dir="." 的编译产物挪进 build/
    for d in docs:
        if d.get("build_dir_old") == "." and d.get("main"):
            stem = Path(d["main"]).stem
            for lang in ("en", "zh"):
                base = ms / LANG_DIR / lang
                for f in sorted(base.glob(stem + ".*")):
                    if f.name.endswith(ARTIFACT_SUFFIXES):
                        _move(top, f, base / "build" / f.name)
    # SYNC.json / glossary / toml
    (ms / "SYNC.json").write_text(state_text, encoding="utf-8")
    gloss = ms / "glossary.tsv"
    if gloss.is_file():
        result["glossary"] = _fix_glossary(gloss)
    toml_path = Path(plan["toml"]["path"])
    toml_path.write_text(plan["toml"]["new"], encoding="utf-8")
    result["stripped_zh_marks"] = stripped
    return result


def _fix_glossary(path: Path) -> str:
    names = {"中文": "zh", "英文": "en", "备注": "note"}
    raw = path.read_text(encoding="utf-8-sig")
    lines = raw.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.rstrip("\r\n").split("\t")
        new = [names.get(c.strip(), c) for c in cells]
        ending = line[len(line.rstrip("\r\n")):]
        lines[i] = "\t".join(new) + ending
        path.write_text("".join(lines), encoding="utf-8")
        return "\t".join(new)
    return ""


# ---------------------------------------------------------------- CLI
def add_migrate_langs(sub, add_common) -> None:
    parser = sub.add_parser("migrate-langs", help="把旧布局（英文在稿件根、中文在 zh/）迁到 langs/<语言>/（不加 --write 只打印计划）")
    add_common(parser)
    parser.add_argument("--paper", default=None, help="论文（编号、目录名或路径）")
    parser.add_argument("--write", action="store_true", help="执行迁移（默认只打印计划）")
    parser.add_argument("--json", action="store_true", help="计划与结果以 JSON 输出")
    parser.add_argument("--backup-dir", type=Path, default=None, help="稿件不在 git 里时的备份目录（须尚不存在）；默认 $MARGLOT_BACKUP_ROOT 或 ~/.local/state/marglot/backups 下带时间戳")
    parser.add_argument("--allow-dirty", action="store_true", help="git 工作区有未提交改动时仍执行")


def _public(plan: dict) -> dict:
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def run_migrate(cfg, paper, args) -> int:
    plan = make_plan(cfg, paper, args)
    out = _public(plan)
    if not args.write:
        _print(out, args.json, wrote=False)
        return 0
    if plan["mode"] in ("already-migrated", "nothing"):
        _print(out, args.json, wrote=False)
        return 0
    if plan["manual"]:
        out["refused"] = True
        _print(out, args.json, wrote=False)
        print("拒绝 --write：有需要手工处理的项（见上）", file=sys.stderr)
        return 2
    if plan["mode"] == "config-only":
        toml_path = Path(plan["toml"]["path"])
        top = _git_top(toml_path.parent)
        result = {}
        if not (top and _tracked(top, paper.dir)):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            dest = args.backup_dir or Path(os.environ.get("MARGLOT_BACKUP_ROOT") or Path.home() / ".local/state/marglot/backups") / f"backup-{paper.name}-{stamp}"
            result["backup"] = backup_tree(Path(os.path.abspath(paper.dir)), Path(dest))
        toml_path.write_text(plan["toml"]["new"], encoding="utf-8")
    else:
        try:
            result = apply_plan(plan, paper, args)
        except Refuse as exc:
            out["manual"] = list(exc.args[0])
            out["refused"] = True
            _print(out, args.json, wrote=False)
            return 2
    out["result"] = result
    _print(out, args.json, wrote=True)
    return 0


def _print(out: dict, as_json: bool, *, wrote: bool) -> None:
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    print(f"论文 {out['paper']}：模式 {out['mode']}，{'已写入' if wrote else '预览（加 --write 执行）'}")
    if out.get("git"):
        print(f"  稿件在 git 中（{out['git']}），用 git mv")
    for m in out.get("moves", []):
        print(f"  {m['how']:7s} {m['src']} -> {m['dst']}")
    for e in out.get("edits", []):
        print(f"  改写 {e['file']}：{'；'.join(e['changes'])}")
    if out.get("sync"):
        s = out["sync"]
        print(f"  SYNC.json(v2)：{s['paragraphs']} 段记录，缺 zh= 标记 {len(s['zh_marker_missing'])}，en-only 豁免 {len(s['en_only'])}")
    if out.get("toml"):
        print(f"  paper-review.toml：{'改写' if out['toml']['existed'] else '新建'} {out['toml']['path']}")
        for line in out["toml"]["new"].splitlines():
            print("    | " + line)
    for w in out.get("warnings", []):
        print(f"  注意：{w}")
    for m in out.get("manual", []):
        print(f"  需手工：{m}")
    refs = out.get("old_refs")
    if refs:
        c = refs["counts"]
        print(f"  旧路径引用：a 影响功能 {c['a']}（自动改写 {c['a_auto']}，需手工 {c['a_manual']}）；"
              f"b 仅说明文字 {c['b']}（不改，迁移后由论文会话自行处理）；c 历史记录 {c['c']}（不改）；随目录移动已处理 {c['moved_ok']}")
        for key, title in (("a_manual", "a 需手工"), ("a_auto", "a 自动改写"), ("b", "b 说明文字"), ("c", "c 历史记录")):
            for h in refs[key][:8]:
                print(f"    [{title}] {h}")
            if len(refs[key]) > 8:
                print(f"    [{title}] ……另有 {len(refs[key]) - 8} 处（--json 看全部）")
    if wrote and out.get("result"):
        print("  结果：" + json.dumps(out["result"], ensure_ascii=False))
