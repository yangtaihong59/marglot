"""读取 config.toml 与各论文目录的 paper-review.toml：论文、文档与服务端口。

插件的设置在 ``[plugins.<名字>]``（经 ``ctx.config`` 读取）；插件化之前就有的旧键（如 ``[defaults]`` /
``[[papers]]`` 里的浮动体与同步工具选项）原样保留在 ``PaperConfig.settings`` 中，由对应插件读取，核心不解释它们。

论文（“工作”）来源：
- config.toml 的 [[papers]] 显式登记（可设简称 id、default_base、page_limit 等）；
- 自动发现：仓库根目录下含 paper-review.toml，或含 manuscript*/main.tex 的目录。每次访问 Config.papers 时
  按根目录状态重新扫描，新增或删除论文无需重启服务。

文档：每篇论文下可有多个 LaTeX 文档（正文、补充材料、cover letter、审稿回复、附件……）。清单取自
<论文>/paper-review.toml 的 [[docs]]；没有声明文件时按常见文件名自动猜测（DocConfig.source = "guessed"）。

--paper 可以写编号、目录名或路径，解析后必须是上面两种来源之一；所有路径都限定在仓库与论文目录内。
"""

from __future__ import annotations

import json
import os
import re
import shlex
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = TOOL_DIR / "config.toml"
LOCAL_CONFIG = "marglot.toml"  # 论文仓库根的配置（marglot init-config 生成）；不给 --config 且没有工具目录的 config.toml 时读它
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DECLARATION = "paper-review.toml"
DOC_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
LANG_RE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")  # 语言代码（zh / en / es / pt-BR）
LANG_DIR = "langs"  # 新布局：<root>/langs/<lang>/<main>
LEGACY_LANG_ORDER = ("zh", "en")  # 旧写法 zh= / en= 的语言顺序
DOC_KINDS = ("manuscript", "supplement", "cover-letter", "response", "attachment", "other")
# 配置只传递安全的名称，能否显示由客户端当前的内置图标表决定。
DOC_ICON_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
KIND_NAMES = {"manuscript": "正文", "supplement": "补充材料", "cover-letter": "Cover letter",
              "response": "审稿回复", "attachment": "附件", "other": "其他"}
# 自动发现与猜测时跳过的目录（旧稿归档、产物、视频工程、图片目录等；是文件系统目录名，与插件无关）。
SKIP_DIRS = {"archive", "build", "node_modules", "paper-session", "video", "figures", "sections", "supp", "shared",
             "fonts", "tools", "previews", ".git", "__pycache__", "materials"}
GUESS_PATTERNS = (
    ("cover-letter", re.compile(r"cover", re.I)),
    ("response", re.compile(r"response|rebuttal|reply|answer", re.I)),
    ("attachment", re.compile(r"attach|appendix|annex|highlight", re.I)),
    ("other", re.compile(r"letter", re.I)),
)


class ConfigError(ValueError):
    pass


def _legacy_files(zh: str | None, en: str | None) -> dict[str, str]:
    """猜测发现只认中英：按 zh、en 的顺序组成 files。"""
    return {lang: rel for lang, rel in (("zh", zh), ("en", en)) if rel}


@dataclass
class DocConfig:
    """一篇论文下的一个 LaTeX 文档。files 为 语言 → 相对 root 的主文件路径（至少一种语言，顺序即语言顺序，第一个为主语言）。

    """

    id: str
    name: str
    kind: str
    root: Path
    build_dir: str = "build"
    build: dict[str, list[str]] = field(default_factory=dict)  # 语言 → 编译命令（在主文件所在目录运行）
    sync: bool = False
    page_limit: int | dict | None = None  # 整数（各语言共用）或 {语言: 整数}
    source: str = "declared"  # declared / guessed
    order: int = 0
    icon: str | None = None
    files: dict[str, str] = field(default_factory=dict)

    def main(self, lang: str) -> str | None:
        return self.files.get(lang)

    def langs(self) -> list[str]:
        return list(self.files)

    def limit_for(self, lang: str) -> int | None:
        """该语言的页数上限；page_limit 为整数时各语言相同。"""
        if isinstance(self.page_limit, dict):
            return self.page_limit.get(lang)
        return self.page_limit

    def lang_root(self, lang: str) -> str:
        """主文件所在目录（相对 root）：zh/main.tex → zh，main.tex → ""，langs/es/main.tex → langs/es。"""
        rel = self.main(lang)
        if not rel:
            return "zh" if lang == "zh" else ("" if lang == "en" else f"{LANG_DIR}/{lang}")
        parent = Path(rel).parent.as_posix()
        return "" if parent == "." else parent

    def lang_dir(self, lang: str) -> Path:
        sub = self.lang_root(lang)
        return self.root / sub if sub else self.root

    def stem(self, lang: str) -> str:
        rel = self.main(lang)
        return Path(rel).stem if rel else "main"

    def pdf(self, lang: str) -> Path | None:
        if not self.main(lang):
            return None
        return self.lang_dir(lang) / self.build_dir / f"{self.stem(lang)}.pdf"

    def as_dict(self, base: Path | None = None) -> dict:
        root = self.root.relative_to(base).as_posix() if base and self.root.is_relative_to(base) else str(self.root)
        return {"id": self.id, "name": self.name, "kind": self.kind, "kind_name": KIND_NAMES.get(self.kind, self.kind),
                **({"icon": self.icon} if self.icon else {}),
                "root": root or ".", "files": dict(self.files),
                "langs": self.langs(), "build_dir": self.build_dir,
                "build": {k: " ".join(shlex.quote(a) for a in v) for k, v in self.build.items()},
                "sync": self.sync, "page_limit": self.page_limit, "source": self.source}


# config.toml 里核心自己解释的论文键；其余键（[defaults] 与 [[papers]] 合并，论文覆盖默认）进 PaperConfig.settings。
CORE_PAPER_KEYS = {"id", "dir", "manuscript", "build_dir", "title", "name", "short", "default_base", "page_limit"}


@dataclass
class PaperConfig:
    id: str
    dir: Path
    manuscript: Path
    build_dir: str = "build"
    title: str = ""
    default_base: str | None = None
    page_limit: int = 12  # 正文页数上限（以英文稿计）
    source: str = "config"  # config / discovered
    display_name: str = ""  # config.toml 的 name：界面显示的论文名
    short: str = ""  # config.toml 的 short：工作区编号旁的简称（缺省用 id）
    # 插件读取的旧键（[defaults] 与 [[papers]] 中核心不解释的键，论文覆盖默认；值保持 TOML 原样）。
    settings: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.dir.name

    @property
    def label(self) -> str:
        """对外的论文简称：界面工作区旁的简称与下载文件名都用它（config.toml 的 short，缺省用 id）。"""
        return self.short or self.id

    def state_dir(self, override: Path | None = None) -> Path:
        """批注库与缓存的位置：默认 <论文>/paper-session/review/（被 */paper-session/ 忽略）。"""
        if override is not None:
            return override / self.id
        return self.dir / "paper-session" / "review"

    def render_settings(self) -> dict:
        """paper-review.toml 的 [render] 表：未识别宏与环境的处理方式（见 docs/guide/render-rules.md）。"""
        try:
            return tomllib.loads((self.dir / DECLARATION).read_text(encoding="utf-8")).get("render", {})
        except (OSError, tomllib.TOMLDecodeError):
            return {}

    # -- 文档 ------------------------------------------------------------------
    def docs(self) -> tuple[list[DocConfig], dict]:
        """(文档清单, 说明)。每次调用重新读取声明文件，改动无需重启服务。"""
        path = self.dir / DECLARATION
        info = {"declaration": str(path), "declared": path.is_file(), "errors": []}
        if path.is_file():
            try:
                docs = load_declaration(self, path)
                if docs:
                    return docs, info
                if not self.render_settings():  # 只有 [render] 的声明文件只给渲染规则，文档清单照常猜测
                    info["errors"].append(f"{DECLARATION} 中没有 [[docs]]，改用自动猜测")
            except (ConfigError, tomllib.TOMLDecodeError, OSError) as exc:
                info["errors"].append(f"{DECLARATION} 无法读取：{exc}；改用自动猜测")
            info["declared"] = False
        return guess_docs(self), info

    def doc(self, doc_id: str | None = None) -> DocConfig:
        """按 id 找文档；不给 id 时取 main（没有 main 时取第一个）。找不到时抛 KeyError。"""
        docs, _ = self.docs()
        if not docs:
            raise KeyError(f"{self.name} 下没有可识别的 LaTeX 文档")
        if not doc_id:
            return next((d for d in docs if d.id == "main"), docs[0])
        for doc in docs:
            if doc.id == doc_id:
                return doc
        raise KeyError(f"{self.name} 下没有文档 {doc_id}；可选：{', '.join(d.id for d in docs)}")


def _inside(path: Path, root: Path, what: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ConfigError(f"{what} 必须在 {root} 内：{path}")
    return resolved


def _command(value, where: str) -> list[str]:
    if isinstance(value, str):
        parts = shlex.split(value)
    elif isinstance(value, list) and all(isinstance(v, str) for v in value):
        parts = list(value)
    else:
        raise ConfigError(f"{where} 的 build 须为字符串或字符串数组")
    if not parts:
        raise ConfigError(f"{where} 的 build 为空")
    return parts


def _lang_list(value, where: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where} 的 langs 须为非空字符串数组")
    for lang in value:
        if not LANG_RE.fullmatch(lang):
            raise ConfigError(f"{where} 的语言代码不合法：{lang!r}")
    if len(set(value)) != len(value):
        raise ConfigError(f"{where} 的 langs 有重复")
    return list(value)


def _doc_files(item: dict, did: str, root: Path, paper_langs: list[str] | None) -> dict[str, str]:
    """主文件表（语言 → 相对 root 的路径）。来源：显式 files 表 > main 模板（langs/<lang>/<main>）> 旧写法 zh= / en=。

    语言顺序：文档 langs > files 表的写法顺序 > 论文 langs（模板）> 旧写法的 zh、en。"""
    files: dict[str, str] = {}
    doc_langs = _lang_list(item["langs"], f"文档 {did}") if "langs" in item else None
    table = item.get("files")
    if table is not None:
        if not isinstance(table, dict):
            raise ConfigError(f"文档 {did} 的 files 须为 {{语言 = 路径}} 表")
        for lang, rel in table.items():
            if not LANG_RE.fullmatch(lang):
                raise ConfigError(f"文档 {did} 的语言代码不合法：{lang!r}")
            files[lang] = str(rel)
    template = item.get("main")
    if template:
        langs = doc_langs or paper_langs
        if langs is None:  # 都没写：看 <root>/langs/ 下有哪些语言目录含这个主文件
            base = root / LANG_DIR
            langs = sorted(d.name for d in base.iterdir() if d.is_dir() and (d / str(template)).is_file()) \
                if base.is_dir() else []
        for lang in langs:
            files.setdefault(lang, f"{LANG_DIR}/{lang}/{template}")
    for lang in LEGACY_LANG_ORDER:
        if item.get(lang):
            files.setdefault(lang, str(item[lang]))
    if doc_langs:
        files = {lang: files[lang] for lang in doc_langs if lang in files}
    for lang, rel in files.items():
        _inside(root / rel, root, f"文档 {did} 的 {lang}")
        if not rel.endswith(".tex"):
            raise ConfigError(f"文档 {did} 的 {lang} 须为 .tex 文件")
        files[lang] = Path(rel).as_posix()
    if table is None and not template and not doc_langs:  # 纯旧写法：顺序固定为 zh、en
        files = {lang: files[lang] for lang in LEGACY_LANG_ORDER if lang in files}
    return files


def _page_limit(value, did: str):
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(k): int(v) for k, v in value.items()}
    return int(value)


def load_declaration(paper: PaperConfig, path: Path) -> list[DocConfig]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    paper_langs = _lang_list(data["langs"], DECLARATION) if "langs" in data else None
    docs: list[DocConfig] = []
    seen: set[str] = set()
    for index, item in enumerate(data.get("docs", [])):
        did = str(item.get("id", "")).strip()
        if not DOC_ID_RE.fullmatch(did) or did in seen:
            raise ConfigError(f"第 {index + 1} 个文档的 id 不合法或重复：{did!r}（字母、数字、_ 与 -，≤40 字符）")
        seen.add(did)
        kind = item.get("kind", "other")
        if kind not in DOC_KINDS:
            raise ConfigError(f"文档 {did} 的 kind 须为 {'/'.join(DOC_KINDS)}")
        root = _inside(paper.dir / item.get("root", "."), paper.dir, f"文档 {did} 的 root")
        mains = _doc_files(item, did, root, paper_langs)
        if not mains:
            raise ConfigError(f"文档 {did} 至少要有一种语言的主文件")
        build: dict[str, list[str]] = {}
        raw = item.get("build")
        if isinstance(raw, dict):  # {default = 命令, <语言> = 命令}：default 给没有单独写的语言
            default = _command(raw["default"], f"文档 {did}.default") if "default" in raw else None
            for lang in mains:
                if lang in raw:
                    build[lang] = _command(raw[lang], f"文档 {did}.{lang}")
                elif default:
                    build[lang] = list(default)
        elif raw is not None:
            cmd = _command(raw, f"文档 {did}")
            build = {lang: list(cmd) for lang in mains}
        icon = item.get("icon")
        docs.append(DocConfig(
            icon=icon if isinstance(icon, str) and DOC_ICON_RE.fullmatch(icon) else None,
            id=did, name=str(item.get("name") or KIND_NAMES.get(kind, did)), kind=kind, root=root,
            files=mains, build_dir=str(item.get("build_dir", "build")), build=build,
            sync=bool(item.get("sync", True)) and len(mains) >= 2,
            page_limit=_page_limit(item.get("page_limit"), did), source="declared", order=index))
    return docs


def has_document(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            return "\\begin{document}" in fh.read(400_000)
    except OSError:
        return False


def guess_docs(paper: PaperConfig) -> list[DocConfig]:
    """没有声明文件时的猜测：稿件目录的 main/supplementary（中文在 zh/ 下），以及论文目录内名字像
    cover letter / 审稿回复 / 附件的 .tex（须含 \\begin{document}；中文版放在同级 zh/ 下，或文件名带 _zh/-zh）。"""
    docs: list[DocConfig] = []
    ms = paper.manuscript
    for did, stem, kind in (("main", "main", "manuscript"), ("supp", "supplementary", "supplement")):
        en = f"{stem}.tex" if (ms / f"{stem}.tex").is_file() else None
        zh = f"zh/{stem}.tex" if (ms / "zh" / f"{stem}.tex").is_file() else None
        if en or zh:
            docs.append(DocConfig(
                id=did, name=KIND_NAMES[kind], kind=kind, root=ms, files=_legacy_files(zh, en), build_dir=paper.build_dir,
                sync=bool(zh and en),
                page_limit=paper.page_limit if did == "main" else None, source="guessed", order=len(docs)))
    known = {(ms / d.main(lang)).resolve() for d in docs for lang in d.langs()}
    candidates: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(paper.dir):
        rel_depth = len(Path(dirpath).relative_to(paper.dir).parts)
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".") and rel_depth < 3)
        for name in sorted(filenames):
            if name.endswith(".tex") and any(p.search(name) for _, p in GUESS_PATTERNS):
                candidates.append(Path(dirpath) / name)
    used: set[Path] = set()
    for path in candidates:
        path = path.resolve()
        if path in known or path in used or not has_document(path):
            continue
        stem = path.stem
        m = re.fullmatch(r"(.+?)[_-](zh|cn|en)", stem, re.I)
        if path.parent.name == "zh":
            zh_path = path
            twin = path.parent.parent / path.name
            en_path = twin if twin.is_file() and has_document(twin) else None
            base = path.parent.parent
        elif m:
            lang = "en" if m[2].lower() == "en" else "zh"
            tags = ("zh", "cn") if lang == "en" else ("en",)
            twins = [path.with_name(f"{m[1]}{sep}{tag}.tex") for sep in "_-" for tag in tags]
            twin = next((t for t in twins if t.is_file() and has_document(t)), None)
            zh_path, en_path = (path, twin) if lang == "zh" else (twin, path)
            base = path.parent
            stem = m[1]
        else:
            en_path = path
            twin = path.parent / "zh" / path.name
            zh_path = twin if twin.is_file() and has_document(twin) else None
            base = path.parent
        used.update(p.resolve() for p in (zh_path, en_path) if p)
        kind = next(k for k, p in GUESS_PATTERNS if p.search(path.name))
        did = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-")[:36] or f"doc{len(docs)}"
        while any(d.id == did for d in docs):
            did = f"{did}-{len(docs)}"
        docs.append(DocConfig(
            id=did, name=f"{KIND_NAMES[kind]}（{stem}）" if kind == "other" else KIND_NAMES[kind], kind=kind,
            root=base, files=_legacy_files(
                zh_path.relative_to(base).as_posix() if zh_path else None,
                en_path.relative_to(base).as_posix() if en_path else None), source="guessed", order=len(docs)))
    return docs


def detected_build_dir(doc: DocConfig) -> str:
    """仅生成清单时探测。双语共用一个目录，先看 PDF 份数，再看配套的 SyncTeX。"""
    def score(directory: str) -> tuple[int, int]:
        pdfs = [doc.lang_dir(lang) / directory / f"{doc.stem(lang)}.pdf" for lang in doc.langs()]
        found = [pdf for pdf in pdfs if pdf.is_file()]
        return len(found), sum(pdf.with_suffix(".synctex.gz").is_file() for pdf in found)

    return max(dict.fromkeys((doc.build_dir, "build", ".")), key=score)


def latexmk_command(main: Path, directory: str) -> list[str]:
    """按主文件导言区选引擎，输出目录与 PDF 读取位置一致。"""
    try:
        with main.open(encoding="utf-8", errors="replace") as fh:
            source = fh.read(400_000)
    except OSError:
        source = ""
    preamble = re.sub(r"(?<!\\)%[^\n]*", "", source).partition(r"\begin{document}")[0]
    imports = re.findall(r"\\(?:documentclass|usepackage|RequirePackage)\s*(?:\[[^]]*\]\s*)?\{([^{}]+)\}", preamble)
    xe = any(name.strip() in {"ctex", "ctexart", "ctexrep", "ctexbook", "ctexbeamer", "xeCJK", "fontspec"}
             for group in imports for name in group.split(","))
    filename = "./" + main.name if main.name.startswith("-") else main.name
    return ["latexmk", "-xelatex" if xe else "-pdf", "-interaction=nonstopmode", "-synctex=1", f"-outdir={directory}", filename]


def build_toml(doc: DocConfig, directory: str) -> str:
    parts = []
    for lang in doc.langs():
        cmd = doc.build.get(lang) or latexmk_command(doc.root / doc.main(lang), directory)
        parts.append(f"{lang} = {json.dumps(shlex.join(cmd), ensure_ascii=False)}")
    return "build = { " + ", ".join(parts) + " }"


def declaration_toml(paper: PaperConfig) -> str:
    """把当前（猜测或声明的）文档清单写成 paper-review.toml 文本，供用户固定下来。"""
    docs, _ = paper.docs()
    lines = [f"# {paper.name} 的Marglot 审阅文档清单。路径相对本论文目录。",
             "# id 是批注库的 doc 维度，定下后不要改；kind 取 " + " / ".join(DOC_KINDS) + "；",
             "# main 指定各语言同名主文件，files 按语言指定相对 root 的路径；build 为可选的按语言编译命令（在主文件所在目录运行，",
             "# 不经 shell）；sync 表示参与多语言同步检查；page_limit 可选。", ""]
    for doc in docs:
        root = doc.root.relative_to(paper.dir).as_posix() if doc.root != paper.dir else "."
        directory = doc.build_dir if doc.build else detected_build_dir(doc)
        legacy = set(doc.langs()) <= set(LEGACY_LANG_ORDER)
        fields = {"id": doc.id, "name": doc.name, "kind": doc.kind, "root": root,
                  **({lang: doc.main(lang) for lang in doc.langs()} if legacy else {}), "build_dir": directory}
        if doc.icon:
            fields["icon"] = doc.icon
        lines.append("[[docs]]")
        lines.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
        if not legacy:  # 新布局 / 多语言：写成 files 表（语言 → 主文件）
            lines.append("files = { " + ", ".join(f"{lang} = {json.dumps(doc.main(lang))}" for lang in doc.langs()) + " }")
        lines.append(build_toml(doc, directory))
        lines.append(f"sync = {'true' if doc.sync else 'false'}")
        if isinstance(doc.page_limit, dict):
            lines.append("page_limit = { " + ", ".join(f"{k} = {v}" for k, v in doc.page_limit.items()) + " }")
        elif doc.page_limit is not None:
            lines.append(f"page_limit = {doc.page_limit}")
        lines.append("")
    return "\n".join(lines)


RENDER_KINDS = ("wrap", "heading", "drop", "text", "box")
RENDER_NAME = re.compile(r"[A-Za-z@][A-Za-z@*]{0,59}")
TABLE_HEADER = re.compile(r"^\s*\[")


def set_render_rule(paper: PaperConfig, name: str, kind: str) -> None:
    """把宏 / 环境名记进论文 paper-review.toml 的 [render] 里 kind 这一行的数组，并从其他处理方式中去掉。

    只改动涉及的几行（多行数组只增删相应元素行；[render.heading] / [render.expand] 子表里的同名行删去），文件其余内容与注释不变；
    没有 [render] 时在文件末尾追加。写入前用 tomllib 检查结果。"""
    if kind not in RENDER_KINDS:
        raise ConfigError(f"处理方式须为 {'/'.join(RENDER_KINDS)}")
    if not RENDER_NAME.fullmatch(name):
        raise ConfigError(f"名字不合法：{name!r}")
    path = paper.dir / DECLARATION
    lines = (path.read_text(encoding="utf-8") if path.is_file() else "").splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    key = name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else f'"{name}"'
    # 已有 [render.heading] 子表时“当作标题”写进子表（[render] 里不能再有 heading 键）。
    to_sub = kind == "heading" and any(re.match(r"\s*\[render\.heading\]", line) for line in lines)
    out: list[str] = []
    table = None
    placed = False

    def add_key() -> None:  # 加在 [render] 已有内容之后、表末空行之前
        at = len(out)
        while at and not out[at - 1].strip():
            at -= 1
        out.insert(at, f'{kind} = ["{name}"]\n')

    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if TABLE_HEADER.match(line):
            if table == "render" and not placed and not to_sub:
                add_key()
                placed = True
            table = line.strip().split("]")[0].lstrip("[").strip()
            out.append(line)
            if table == "render.heading" and to_sub:
                out.append(f"{key} = {{}}\n")
                placed = True
            continue
        if table == "render":
            m = re.match(r"^(\s*)(" + "|".join(RENDER_KINDS) + r")\s*=\s*(\[.*)$", line.rstrip("\n"))
            if m:
                block = [line]  # 多行数组：读到方括号闭合为止
                while not array_closed(block) and i < len(lines):
                    block.append(lines[i])
                    i += 1
                add = m[2] == kind and not to_sub
                out += edit_array(block, m[2], name, add)
                placed = placed or add
                continue
        elif table in ("render.heading", "render.expand") and re.match(
                rf'\s*(?:"{re.escape(name)}"|{re.escape(name)})\s*=', line):
            continue
        out.append(line)
    if table == "render" and not placed:
        add_key()
        placed = True
    if not placed:
        out.append(("\n" if out else "") + "# 未识别的宏与环境怎样显示（名字不带反斜杠），见 Marglot 文档“渲染规则”。\n"
                   f'[render]\n{kind} = ["{name}"]\n')
    new = "".join(out)
    tomllib.loads(new)  # 结果须仍是合法 TOML
    tmp = path.with_name(f".{DECLARATION}.tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(path)


def array_closed(block: list[str]) -> bool:
    try:
        tomllib.loads("v = " + "".join(block).split("=", 1)[1])
        return True
    except tomllib.TOMLDecodeError:
        return False


def edit_array(block: list[str], kind: str, name: str, add: bool) -> list[str]:
    """[render] 里 kind 这一项数组：去掉 name，add 时追加到末尾。单行数组整行重写（保留行尾注释）；
    多行数组只改涉及的行，其余元素、缩进与注释不变。"""
    values = [v for v in tomllib.loads("v = " + "".join(block).split("=", 1)[1])["v"] if v != name]
    if add:
        values.append(name)
    if len(block) == 1:
        m = re.match(r"^(\s*)(\S+\s*=\s*)(\[.*\])\s*(#.*)?$", block[0].rstrip("\n"))
        if not values and not m[4]:
            return []
        array = "[" + ", ".join(f'"{v}"' for v in values) + "]"
        return [f"{m[1]}{kind} = {array}" + (f"  {m[4]}" if m[4] else "") + "\n"]
    element = re.compile(r"""(["'])""" + re.escape(name) + r"""\1\s*,?[ \t]*""")
    head, bracket, rest = block[0].partition("[")
    lines = [head + bracket + element.sub("", rest.partition("#")[0]) + "".join(rest.partition("#")[1:])]
    for line in block[1:]:
        code, sep, comment = line.partition("#")
        new = element.sub("", code)
        if new != code and not new.strip() and not comment:
            continue  # 这一行只有这个元素：整行去掉
        lines.append(new + sep + comment)
    if add:
        last = lines[-1]
        if last.lstrip().startswith("]"):
            prev = lines[-2] if len(lines) > 1 else ""
            indent = re.match(r"\s*", prev)[0] if len(lines) > 2 else "    "
            code, sep, comment = prev.rstrip("\n").partition("#")
            if len(lines) > 2 and code.strip() and not code.rstrip().endswith((",", "[")):
                lines[-2] = code.rstrip() + "," + (" " + sep + comment if sep else "") + "\n"
            lines.insert(len(lines) - 1, f'{indent}"{name}",\n')
        else:
            at = last.rindex("]")
            lines[-1] = last[:at].rstrip() + f', "{name}"' + last[at:]
    try:
        if tomllib.loads("v = " + "".join(lines).split("=", 1)[1])["v"] == values:
            return lines
    except tomllib.TOMLDecodeError:
        pass
    indent = re.match(r"\s*", block[0])[0]  # 改不出来（如注释里有 #）：重写成单行
    return [f"{indent}{kind} = [" + ", ".join(f'"{v}"' for v in values) + "]\n"]


@dataclass
class Config:
    repo: Path
    configured: list[PaperConfig]
    host: str = "127.0.0.1"
    port: int = 8790
    path: Path = DEFAULT_CONFIG
    extra: dict = field(default_factory=dict)
    discover: bool = True
    defaults: dict = field(default_factory=dict)  # [defaults]（自动发现的论文用它作 settings）

    def __post_init__(self):
        self._lock = threading.Lock()
        self._scan_key: tuple | None = None
        self._discovered: list[PaperConfig] = []

    @property
    def papers(self) -> list[PaperConfig]:
        """显式登记的论文在前，其后为自动发现的论文；仓库根目录的候选状态变化时重新扫描。"""
        if not self.discover:
            return list(self.configured)
        with self._lock:
            key = self._scan_signature()
            if key != self._scan_key:
                self._discovered = self._scan()
                self._scan_key = key
            return [*self.configured, *self._discovered]

    def _candidates(self) -> list[Path]:
        try:
            return sorted(p for p in self.repo.iterdir()
                          if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP_DIRS)
        except OSError:
            return []

    def _scan_signature(self) -> tuple:
        parts = []
        for path in self._candidates():
            stamp = []
            for rel in (DECLARATION, "manuscript-ieee/main.tex", "manuscript/main.tex"):
                try:
                    stamp.append((path / rel).stat().st_mtime_ns)
                except OSError:
                    stamp.append(None)
            parts.append((path.name, tuple(stamp)))
        return tuple(parts)

    def _scan(self) -> list[PaperConfig]:
        known = {p.dir for p in self.configured}
        found = []
        for path in self._candidates():
            path = path.resolve()
            if path in known:
                continue
            manuscript = next((path / m for m in ("manuscript-ieee", "manuscript") if (path / m / "main.tex").is_file()),
                              None)
            if manuscript is None and not (path / DECLARATION).is_file():
                continue
            found.append(PaperConfig(id=path.name, dir=path, manuscript=(manuscript or path).resolve(),
                                     source="discovered", settings=dict(self.defaults)))
        return found

    def paper(self, key: str) -> PaperConfig:
        """按编号、目录名或路径查找论文；找不到时抛 KeyError。"""
        key = key.strip()
        papers = self.papers
        for paper in papers:
            if key in (paper.id, paper.name):
                return paper
        candidate = Path(key)
        options = [candidate] if candidate.is_absolute() else [Path.cwd() / candidate, self.repo / candidate]
        for option in options:
            try:
                resolved = option.resolve()
            except OSError:
                continue
            for paper in papers:
                if resolved in (paper.dir, paper.manuscript):
                    return paper
        allowed = ", ".join(f"{p.id} ({p.name})" for p in papers)
        raise KeyError(f"论文不在白名单中：{key}；可选：{allowed}")


def load(path: Path | None = None, repo: Path | None = None) -> Config:
    """读取配置。指定 repo 优先，其次取配置文件里的 repo（相对配置文件）。

    已安装的包里没有本机的 config.toml：不给 --config 又找不到默认文件时，读仓库根（--repo，再不给则当前目录）的
    marglot.toml；它也没有时用内置默认值。marglot.toml 的 repo 默认为它所在目录。"""
    implicit = path is None
    if implicit:
        path = DEFAULT_CONFIG if DEFAULT_CONFIG.is_file() else (repo or Path.cwd()) / LOCAL_CONFIG
    path = path.resolve()
    if implicit and not path.is_file():
        data, repo = {}, (repo or Path.cwd()).resolve()
    else:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        default_repo = "." if path.name == LOCAL_CONFIG else "../.."
        repo = (repo or (path.parent / data.get("repo", default_repo))).resolve()
    server = data.get("server", {})
    defaults = dict(data.get("defaults", {}))
    papers = []
    for item in data.get("papers", []):
        paper_dir = (repo / item["dir"]).resolve()
        if not paper_dir.is_relative_to(repo):
            raise ValueError(f"论文目录必须在仓库内：{item['dir']}")
        manuscript = (paper_dir / item.get("manuscript", "manuscript-ieee")).resolve()
        if not manuscript.is_relative_to(paper_dir):
            raise ValueError(f"稿件目录必须在论文目录内：{item}")
        papers.append(
            PaperConfig(
                id=item.get("id", paper_dir.name),
                dir=paper_dir,
                manuscript=manuscript,
                build_dir=item.get("build_dir", "build"),
                title=item.get("title", ""),
                display_name=str(item.get("name", "")).strip(),
                short=str(item.get("short", "")).strip(),
                default_base=item.get("default_base") or None,
                page_limit=int(item.get("page_limit", 12)),
                settings={**defaults, **{k: v for k, v in item.items() if k not in CORE_PAPER_KEYS}},
            )
        )
    host = server.get("host", "127.0.0.1")
    if host not in LOOPBACK:
        raise ValueError(f"config.toml 的 server.host 只能是本机回环地址：{host}")
    return Config(repo=repo, configured=papers, host=host, port=int(server.get("port", 8790)), path=path, extra=data,
                  discover=bool(data.get("discover", True)), defaults=defaults)
