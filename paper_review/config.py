"""读取 config.toml 与各论文目录的 paper-review.toml：论文、文档、同步工具与服务端口。

论文（“工作”）来源：
- config.toml 的 [[papers]] 显式登记（可设简称 id、default_base、page_limit 等）；
- 自动发现：仓库根目录下含 paper-review.toml，或含 manuscript*/main.tex 的目录。每次访问 Config.papers 时
  按根目录状态重新扫描，新增或删除论文无需重启服务。

文档：每篇论文下可有多个 LaTeX 文档（正文、补充材料、cover letter、审稿回复、附件……）。清单取自
<论文>/paper-review.toml 的 [[docs]]；没有声明文件时按常见文件名自动猜测（DocConfig.source = "guessed"）。

--paper 可以写编号、目录名或路径，解析后必须是上面两种来源之一；所有路径都限定在仓库与论文目录内。
"""

from __future__ import annotations

import os
import re
import shlex
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = TOOL_DIR / "config.toml"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DECLARATION = "paper-review.toml"
DOC_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
DOC_KINDS = ("manuscript", "supplement", "cover-letter", "response", "attachment", "other")
KIND_NAMES = {"manuscript": "正文", "supplement": "补充材料", "cover-letter": "Cover letter",
              "response": "审稿回复", "attachment": "附件", "other": "其他"}
# 自动发现与猜测时跳过的目录（旧稿归档、产物、视频工程等）。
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


@dataclass
class DocConfig:
    """一篇论文下的一个 LaTeX 文档。zh/en 为相对 root 的主文件路径，至少有一个。"""

    id: str
    name: str
    kind: str
    root: Path
    zh: str | None = None
    en: str | None = None
    build_dir: str = "build"
    build: dict[str, list[str]] = field(default_factory=dict)  # 语言 → 编译命令（在主文件所在目录运行）
    sync: bool = False
    page_limit: int | None = None
    source: str = "declared"  # declared / guessed
    order: int = 0

    def main(self, lang: str) -> str | None:
        return self.zh if lang == "zh" else self.en

    def langs(self) -> list[str]:
        return [lang for lang in ("zh", "en") if self.main(lang)]

    def lang_root(self, lang: str) -> str:
        """主文件所在目录（相对 root）：zh/main.tex → zh，main.tex → ""。"""
        rel = self.main(lang)
        if not rel:
            return "zh" if lang == "zh" else ""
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
                "root": root or ".", "zh": self.zh, "en": self.en, "langs": self.langs(), "build_dir": self.build_dir,
                "build": {k: " ".join(shlex.quote(a) for a in v) for k, v in self.build.items()},
                "sync": self.sync, "page_limit": self.page_limit, "source": self.source}


@dataclass
class PaperConfig:
    id: str
    dir: Path
    manuscript: Path
    sync_tool: Path
    build_dir: str = "build"
    title: str = ""
    default_base: str | None = None
    page_limit: int = 12  # 正文页数上限（以英文稿计）
    source: str = "config"  # config / discovered
    display_name: str = ""  # config.toml 的 name：界面显示的论文名
    floats: str = "logical"  # logical：图表按段落逻辑位置显示；source：按 LaTeX 源码位置
    float_prefix_rule: bool = True  # 段号前缀错位的浮动体移回同前缀段落（见 floats.py 规则 2）

    @property
    def name(self) -> str:
        return self.dir.name

    def state_dir(self, override: Path | None = None) -> Path:
        """批注库与缓存的位置：默认 <论文>/paper-session/review/（被 */paper-session/ 忽略）。"""
        if override is not None:
            return override / self.id
        return self.dir / "paper-session" / "review"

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


def load_declaration(paper: PaperConfig, path: Path) -> list[DocConfig]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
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
        mains = {}
        for lang in ("zh", "en"):
            rel = item.get(lang)
            if rel:
                _inside(root / rel, root, f"文档 {did} 的 {lang}")
                if not str(rel).endswith(".tex"):
                    raise ConfigError(f"文档 {did} 的 {lang} 须为 .tex 文件")
                mains[lang] = Path(rel).as_posix()
        if not mains:
            raise ConfigError(f"文档 {did} 至少要有 zh 或 en 主文件")
        build: dict[str, list[str]] = {}
        raw = item.get("build")
        if isinstance(raw, dict):
            for lang, cmd in raw.items():
                if lang in mains:
                    build[lang] = _command(cmd, f"文档 {did}.{lang}")
        elif raw is not None:
            cmd = _command(raw, f"文档 {did}")
            build = {lang: list(cmd) for lang in mains}
        limit = item.get("page_limit")
        docs.append(DocConfig(
            id=did, name=str(item.get("name") or KIND_NAMES.get(kind, did)), kind=kind, root=root,
            zh=mains.get("zh"), en=mains.get("en"), build_dir=str(item.get("build_dir", "build")), build=build,
            sync=bool(item.get("sync", False)) and len(mains) == 2,
            page_limit=int(limit) if limit is not None else None, source="declared", order=index))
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
                id=did, name=KIND_NAMES[kind], kind=kind, root=ms, zh=zh, en=en, build_dir=paper.build_dir,
                sync=bool(zh and en and paper.sync_tool.is_file()),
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
            root=base, zh=zh_path.relative_to(base).as_posix() if zh_path else None,
            en=en_path.relative_to(base).as_posix() if en_path else None, source="guessed", order=len(docs)))
    return docs


def declaration_toml(paper: PaperConfig) -> str:
    """把当前（猜测或声明的）文档清单写成 paper-review.toml 文本，供用户固定下来。"""
    docs, _ = paper.docs()
    lines = [f"# {paper.name} 的审阅文档清单（tools/paper-review 读取）。路径相对本论文目录。",
             "# id 是批注库的 doc 维度，定下后不要改；kind 取 " + " / ".join(DOC_KINDS) + "；",
             "# zh / en 为主文件（相对 root，可只有一侧）；build 为可选的按语言编译命令（在主文件所在目录运行，",
             "# 不经 shell）；sync 表示参与 zh_en_sync 同步检查；page_limit 可选。", ""]
    for doc in docs:
        root = doc.root.relative_to(paper.dir).as_posix() if doc.root != paper.dir else "."
        lines += ["[[docs]]", f'id = "{doc.id}"', f'name = "{doc.name}"', f'kind = "{doc.kind}"', f'root = "{root}"']
        for lang in ("zh", "en"):
            if doc.main(lang):
                lines.append(f'{lang} = "{doc.main(lang)}"')
        lines.append(f'build_dir = "{doc.build_dir}"')
        if doc.build:
            parts = ", ".join(f'{lang} = "{" ".join(cmd)}"' for lang, cmd in doc.build.items())
            lines.append(f"build = {{ {parts} }}")
        else:
            example = ", ".join(f'{lang} = "latexmk {Path(doc.main(lang)).name}"' for lang in doc.langs())
            lines.append(f"# build = {{ {example} }}")
        lines.append(f"sync = {'true' if doc.sync else 'false'}")
        if doc.page_limit is not None:
            lines.append(f"page_limit = {doc.page_limit}")
        lines.append("")
    return "\n".join(lines)


@dataclass
class Config:
    repo: Path
    configured: list[PaperConfig]
    host: str = "127.0.0.1"
    port: int = 8790
    path: Path = DEFAULT_CONFIG
    extra: dict = field(default_factory=dict)
    sync_default: Path | None = None
    discover: bool = True
    float_defaults: dict = field(default_factory=dict)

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
                                     sync_tool=self.sync_default or path, source="discovered",
                                     **self.float_defaults))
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
    """repo 不给时取 config.toml 的 repo（相对配置文件所在目录）。"""
    path = (path or DEFAULT_CONFIG).resolve()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    repo = (repo or (path.parent / data.get("repo", "../.."))).resolve()
    server = data.get("server", {})
    defaults = data.get("defaults", {})
    sync_path = defaults.get("sync_tool")
    sync_default = (repo / sync_path).resolve() if sync_path else TOOL_DIR / "scripts" / "zh_en_sync.py"
    float_defaults = float_options(defaults, {"floats": "logical", "float_prefix_rule": True})
    papers = []
    for item in data.get("papers", []):
        paper_dir = (repo / item["dir"]).resolve()
        if not paper_dir.is_relative_to(repo):
            raise ValueError(f"论文目录必须在仓库内：{item['dir']}")
        manuscript = (paper_dir / item.get("manuscript", "manuscript-ieee")).resolve()
        if not manuscript.is_relative_to(paper_dir):
            raise ValueError(f"稿件目录必须在论文目录内：{item}")
        sync_tool = (repo / item["sync_tool"]).resolve() if item.get("sync_tool") else sync_default
        papers.append(
            PaperConfig(
                id=item.get("id", paper_dir.name),
                dir=paper_dir,
                manuscript=manuscript,
                sync_tool=sync_tool,
                build_dir=item.get("build_dir", "build"),
                title=item.get("title", ""),
                display_name=str(item.get("name", "")).strip(),
                default_base=item.get("default_base") or None,
                page_limit=int(item.get("page_limit", 12)),
                **float_options(item, float_defaults),
            )
        )
    host = server.get("host", "127.0.0.1")
    if host not in LOOPBACK:
        raise ValueError(f"config.toml 的 server.host 只能是本机回环地址：{host}")
    return Config(repo=repo, configured=papers, host=host, port=int(server.get("port", 8790)), path=path, extra=data,
                  sync_default=sync_default, discover=bool(data.get("discover", True)), float_defaults=float_defaults)


def float_options(table: dict, fallback: dict) -> dict:
    """浮动体排版选项：floats = "logical" | "source"，float_prefix_rule = true | false。"""
    floats = table.get("floats", fallback["floats"])
    if floats not in ("logical", "source"):
        raise ValueError(f"floats 只能是 logical 或 source：{floats}")
    return {"floats": floats, "float_prefix_rule": bool(table.get("float_prefix_rule", fallback["float_prefix_rule"]))}
