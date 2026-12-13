"""LaTeX 文档源与渲染（内置插件 source-latex / render-latex 的实现）。

源：沿 \\input 遍历稿件、按 %%¶ 编号切块、收集导言区宏、共享表体与构建产物（.aux/.bbl）位置；
渲染：把编号块渲染成 HTML 节点（数学、引用、表格、未知宏），并给出渲染统计与参考文献表。
核心只认 ``marglot.model`` 的合同（条目 ``Item``，渲染结果的 items / title / aux_info / stats() / bib_tables() /
classify() / differ），不解析 LaTeX，也不看这里的节点模型与标志位。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode

from ...config import DocConfig
from ...model import Item
from ...providers import FileProvider, WorktreeProvider
from . import diff as diffmod
from .auxdata import AuxData, parse_aux, parse_bbl, parse_bib_titles
from .macros import Macro, UserEnv, parse_definitions, parse_env_aliases, parse_user_envs
from .rules import RenderRules, user_rules
from .render import TD_KEYS, BibResolver, BlockRender, Node, RefResolver, Renderer, anchor_id, has_visible_content, to_html, visible_text
from .structure import Block, Heading, LangWalk, preamble_sources, walk_language
from .texutil import TexError, fingerprint, match_brace, toc_title_source, uncomment

# ---------------------------------------------------------------------------
# 语言环境：导言区宏、共享表体、构建产物
# ---------------------------------------------------------------------------


@dataclass
class LangEnv:
    lang: str
    walk: LangWalk
    macros: dict[str, Macro]
    tables: dict[tuple[str, str], str]
    graphicspath: list[str]
    doc_class: str
    cite_style: str
    names: dict[str, str]
    externals: list[tuple[str, str]]
    supplement: LangEnv | None = None
    env_aliases: dict[str, str] = field(default_factory=dict)
    user_envs: dict[str, UserEnv] = field(default_factory=dict)

    # 核心合同（marglot.model）：本次读到的源文件与遍历告警。
    @property
    def files(self) -> list[str]:
        return self.walk.files

    @property
    def warnings(self) -> list:
        return self.walk.warnings


def parse_tddefs(text: str) -> dict[tuple[str, str], str]:
    rows = {}
    text = uncomment(text)
    for match in re.finditer(r"\\TDdef" + TD_KEYS + r"\s*\{", text):
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        rows[(match[1].strip(), match[2].strip())] = text[match.end() : end - 1]
    return rows


def lang_env(provider: FileProvider, lang: str, include_supp: bool, doc: DocConfig | None = None,
             rules: RenderRules | None = None) -> LangEnv:
    """rules：论文 [render] 的用户指定（遍历时与类文件的自动归类合并，结果在 walk.rules）。"""
    if doc is None:
        walk = walk_language(provider, lang, include_supplement=include_supp, rules=rules)
        lang_root = None
    else:
        lang_root = doc.lang_root(lang)
        walk = walk_language(provider, lang, include_supplement=include_supp, main=PurePosixPath(doc.main(lang)).name,
                             lang_root=lang_root, stem_ids=doc.id != "main", rules=rules)
    env = preamble_env(provider, lang, walk, lang_root)
    if walk.supp_preamble:
        supp_walk = LangWalk(lang, [], [], walk.supp_preamble, [])
        env.supplement = preamble_env(provider, lang, supp_walk, lang_root)
    return env


def preamble_env(provider: FileProvider, lang: str, walk: LangWalk, lang_root: str | None) -> LangEnv:
    """每个文档使用自己的导言区，避免补充材料的定义覆盖正文。"""
    sources = preamble_sources(provider, lang, walk.preamble, lang_root=lang_root)
    macros: dict[str, Macro] = {}
    env_aliases: dict[str, str] = {}
    user_envs: dict[str, UserEnv] = {}
    tables: dict[tuple[str, str], str] = {}
    graphicspath: list[str] = []
    doc_class = "article"
    cite_style = "ieee"
    externals: list[tuple[str, str]] = []
    for rel, text in sources:
        plain = uncomment(text)
        for macro in parse_definitions(plain, rel):
            if macro.name in macros and "providecommand" in plain and macro.source == rel:
                continue
            macros[macro.name] = macro
        users = parse_user_envs(plain)
        for name in users:
            env_aliases.pop(name, None)
        env_aliases.update(parse_env_aliases(plain))
        user_envs.update(users)
        tables.update(parse_tddefs(plain))
        gp = re.search(r"\\graphicspath\s*\{((?:\{[^{}]*\})+)\}", plain)
        if gp:
            graphicspath = re.findall(r"\{([^{}]*)\}", gp[1])
        dc = re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", plain)
        if dc:
            doc_class = dc[1].strip()
        if re.search(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^{}]*\bnatbib\b", plain):
            cite_style = "natbib"
        # xr / xr-hyper：\externaldocument[前缀][选项（如 nocite）]{文件}[网址]
        for m in re.finditer(r"\\externaldocument\s*(?:\[([^\]]*)\])?\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", plain):
            externals.append((m[1] or "", m[2]))
    # 后备：补齐 shared/tables/ 中导言区未引入的表体（与 zh_en_sync 的读取范围一致）。
    shared_files = sorted(
        rel for rel in getattr(provider, "files", []) if rel.startswith("shared/tables/") and rel.endswith(".tex")
    )
    if isinstance(provider, WorktreeProvider):
        shared_files = sorted(
            p.relative_to(provider.root).as_posix() for p in (provider.root / "shared" / "tables").glob("*.tex")
        )
    for rel in shared_files:
        try:
            for key, value in parse_tddefs(provider.read(rel)).items():
                tables.setdefault(key, value)
        except (OSError, FileNotFoundError):
            continue
    if lang == "zh":
        names = {"figure": "图", "table": "表"}
    elif doc_class == "IEEEtran":
        names = {"figure": "Fig.", "table": "TABLE"}
    else:
        names = {"figure": "Figure", "table": "Table"}
    for key, macro_name in (("figure", "figurename"), ("table", "tablename")):
        macro = macros.get(macro_name)
        if macro and macro.safe and "\\" not in macro.body:
            names[key] = macro.body.strip()
    return LangEnv(lang, walk, macros, tables, graphicspath, doc_class, cite_style, names, externals,
                   env_aliases=env_aliases, user_envs=user_envs)


def empty_env(lang: str) -> LangEnv:
    """文档没有这种语言时的空环境（渲染结果为空，页面按单侧显示）。"""
    return LangEnv(lang, LangWalk(lang, [], [], "", []), {}, {}, [], "article", "ieee",
                   {"figure": "图", "table": "表"} if lang == "zh" else {"figure": "Figure", "table": "Table"}, [])


def load_aux(manuscript: Path, lang: str, build_dir: str, stem: str, externals: list[tuple[str, str]],
             base: Path | None = None, links: dict[Path, str] | None = None) -> tuple[AuxData, dict]:
    """读取 <base>/<build_dir>/<stem>.aux 与 .bbl；base 默认中文 <稿件>/zh、英文 <稿件>。

    xr 外部文档（\\externaldocument，路径相对编译目录：先按 base，找不到再按稿件根目录——主文件在子目录、
    在稿件根目录编译的文档）限定在稿件内，其标签记下出处；
    links 把外部文档的 aux 路径映射到本工具里已登记文档的地址，跨文档引用据此可点。"""
    if base is None:
        base = manuscript / "zh" if lang == "zh" else manuscript
    aux_path = base / build_dir / f"{stem}.aux"
    aux = parse_aux(aux_path)
    for prefix, target in externals:
        name = target if target.endswith(".aux") else target + ".aux"
        external = next((d / name for d in dict.fromkeys((base, manuscript)) if (d / name).is_file()), base / name)
        resolved = external.resolve()
        if resolved.is_relative_to(manuscript.resolve()):
            parse_aux(external, aux, prefix=prefix, origin=(resolved.stem, (links or {}).get(resolved)))
    bbl = parse_bbl(base / build_dir / f"{stem}.bbl")
    return aux, bbl


# ---------------------------------------------------------------------------
# 渲染一种语言
# ---------------------------------------------------------------------------


def normalize_title(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text).casefold()


class Differ:
    """改动对比（核心合同 model：same / whole / html），词元来自 diff.tokens。"""

    @staticmethod
    def same(old: list, new: list) -> bool:
        return diffmod.keys(old) == diffmod.keys(new)

    whole = staticmethod(diffmod.whole)
    html = staticmethod(diffmod.diff_html)


DIFFER = Differ()


class HeadingBlock:
    """把独立编号的标题当作正文块显示时使用的占位条目。"""

    def __init__(self, heading: Heading):
        self.id = heading.block_id
        self.file = heading.file
        self.line = heading.line
        self.raw = getattr(heading, "raw", heading.title)
        self.content = ""
        self.env = []
        self.metadata = getattr(heading, "metadata", {})
        self.unmarked = False
        self.part = "main"

    @property
    def sha(self) -> str:
        return fingerprint(self.raw)


# 标题里需要按目录口径另行处理的命令（书签版本、修订宏、标签等）。
TOC_SPECIAL = re.compile(r"\\(?:texorpdfstring|revdel|revdelblk|revadd|label|index|protect)(?![A-Za-z@])")


def toc_text(renderer: Renderer, title: str, text: str) -> str:
    """目录用的标题文字（公式以 $..$ 表示）：\\texorpdfstring 取书签版本，修订宏只留新文。
    没有这些命令时就是标题的可见文字；有时另渲染一遍清理后的源码，渲染器的计数原样恢复（不影响统计）。"""
    if not TOC_SPECIAL.search(title):
        return text
    counts, last_char = Counter(renderer.counts), renderer.last_char
    try:
        return visible_text(renderer.inline(toc_title_source(title))).strip()
    finally:
        renderer.counts, renderer.last_char = counts, last_char


def heading_item(heading: Heading, info: dict, tokens: list) -> Item:
    item = Item(type="heading", id=heading.block_id, file=heading.file, line=heading.line, html=info["html"],
                tokens=tokens, level=heading.level, starred=heading.starred, label=heading.label,
                number=info["number"], text=info["text"], title=info.get("toc_text", info["text"]),
                anchor=info["anchor"], source=heading, native={"info": info})
    item.as_block = lambda: heading_as_block(item)
    return item


def heading_as_block(item: Item) -> Item:
    """标题按行内标题块显示（同一编号在一种语言是独立编号的标题、另一种是正文块，结构尚未同步）。"""
    info = item.native["info"]
    nodes = [Node("div", {"class": f"inline-heading {item.level}"},
                  ([Node("span", {"class": "hnum"}, [info["number"] + " "])] if info["number"] else []) + info["nodes"])]
    render = BlockRender(nodes, flags={"heading"})
    block = HeadingBlock(item.source)
    return Item(type="block", id=block.id, file=block.file, line=block.line, html=to_html(nodes), tokens=item.tokens,
                sha=block.sha, visible=True, unmarked=False, part="main", labels=render.labels, media=render.media,
                source=block, native={"render": render, "nodes": nodes})


def block_item(block: Block, rendered: BlockRender, lang: str) -> Item:
    nodes = rendered.nodes
    return Item(type="block", id=block.id, file=block.file, line=block.line, html=to_html(nodes),
                tokens=diffmod.tokens(nodes, lang), sha=block.sha, visible=has_visible_content(nodes),
                unmarked=block.unmarked, part=block.part, labels=rendered.labels, media=rendered.media,
                source=block, native={"render": rendered, "nodes": nodes})


def classify(zh: Item | None, en: Item | None) -> tuple[str, bool]:
    """一行的块类型与是否通栏：合并两侧的渲染标志，环境取先出现的一侧（中文优先）。"""
    first = zh or en
    env = first.source.env
    flags: set = set()
    for item in (zh, en):
        if item:
            flags |= item.native["render"].flags
    if "float-figure" in flags:
        kind = "figure"
    elif "float-table" in flags:
        kind = "table"
    elif "float-algorithm" in flags:
        kind = "algorithm"
    elif "float-part" in flags or any(e.name in ("table", "table*", "figure", "figure*") for e in env):
        kind = "float-part"
    elif "title" in flags:
        kind = "title"
    elif "author" in flags:
        kind = "author"
    elif "abstract" in flags or any(e.name == "abstract" for e in env):
        kind = "abstract"
    elif "keywords" in flags:
        kind = "keywords"
    elif "list" in flags:
        kind = "item"
    elif "math-display" in flags and not any(
        getattr(n, "tag", None) == "p" for item in (zh, en) if item for n in item.native["nodes"]
    ):
        kind = "equation"
    else:
        kind = "para"
    wide = "wide" in flags or any(e.name in ("table*", "figure*") for e in env)
    return kind, wide


@dataclass
class Rendered:
    """一种语言的渲染结果（核心合同见 marglot.model）。"""

    items: list[Item]
    renderer: Renderer
    supp_renderer: Renderer | None
    title: str
    aux_info: dict = field(default_factory=dict)

    def stats(self) -> dict:
        r = self.renderer
        unknown = dict(r.unknown.most_common())
        if self.supp_renderer:
            for name, count in self.supp_renderer.unknown.items():
                unknown[name] = unknown.get(name, 0) + count
        return {
            "unknown_macros": sum(r.unknown.values()),
            "unknown_macro_names": dict(r.unknown.most_common()),
            "unknown_envs": dict(r.unknown_envs),
            "unresolved_refs": sorted(r.unresolved_refs),
            "unresolved_cites": sorted(r.unresolved_cites),
            "refs_from_source": sorted(k for k, v in r.refs.source.items() if k not in r.refs.aux),
            "ref_mismatch": {k: {"aux": v[0], "source": v[1]} for k, v in r.ref_mismatch.items()},
            "table_fallbacks": len(r.table_fallbacks),
            "toc_mismatch": r.counts.get("toc_mismatch", 0),
            "refs": r.counts.get("refs", 0),
            "cites": r.counts.get("cites", 0),
            "tables": r.counts.get("tables", 0),
            "warnings": r.warnings[:50],
        }

    differ = DIFFER

    @staticmethod
    def classify(zh: Item | None, en: Item | None) -> tuple[str, bool]:
        return classify(zh, en)

    def bib_tables(self, lang: str) -> dict:
        out = {lang: self.renderer.bib.table()}
        if self.supp_renderer:
            out[lang + "-supp"] = self.supp_renderer.bib.table()
        return out


def render_language(env: LangEnv, aux: AuxData, bbl: dict, bib_titles: dict, assets,
                    supp: tuple[AuxData, dict] | None = None) -> Rendered:
    main_renderer = Renderer(env.lang, env.macros, env.tables, RefResolver(aux.labels),
                             BibResolver(aux.cites, bbl, bib_titles, env.cite_style), assets, env.names, env.doc_class,
                             env.env_aliases, env.user_envs, env.walk.rules)
    supp_renderer = None
    if supp is not None:
        supp_aux, supp_bbl = supp
        supp_env = env.supplement or env
        supp_renderer = Renderer(env.lang, supp_env.macros, supp_env.tables, RefResolver(supp_aux.labels),
                                 BibResolver(supp_aux.cites, supp_bbl, bib_titles, supp_env.cite_style), assets,
                                 supp_env.names, supp_env.doc_class, supp_env.env_aliases, supp_env.user_envs,
                                 env.walk.rules)
    toc_by_level: dict[str, list[tuple[str, str]]] = {}
    for level, number, title in aux.toc:
        if number:  # 不编号的目录行（\\addcontentsline 加的摘要、致谢等）不参与按序对号
            toc_by_level.setdefault(level, []).append((number, title))

    def run() -> tuple[list[Item], str]:
        out = []
        toc_pos: Counter = Counter()
        title = ""
        for item in env.walk.items:
            renderer = supp_renderer if item.part == "supp" and supp_renderer else main_renderer
            if isinstance(item, Heading):
                aux_number = None
                if not item.starred and renderer is main_renderer:
                    entries = toc_by_level.get(item.level, [])
                    index = toc_pos[item.level]
                    toc_pos[item.level] += 1
                    if index < len(entries):
                        aux_number = entries[index][0]
                        aux_title = entries[index][1]
                    else:
                        aux_title = None
                else:
                    aux_title = None
                info = renderer.render_heading(item.level, item.starred, item.title, item.label, aux_number)
                if aux_title is not None and normalize_title(aux_title) != normalize_title(info["text"]):
                    renderer.counts["toc_mismatch"] += 1
                    info["number"] = info["source_number"]
                info["toc_text"] = toc_text(renderer, item.title, info["text"])
                out.append(heading_item(item, info, diffmod.tokens(info["nodes"], env.lang)))
                continue
            rendered = renderer.render_block(item.content, item.env)
            if "title" in rendered.flags and not title:
                title = visible_text(rendered.nodes).strip()
            out.append(block_item(item, rendered, env.lang))
        return out, title

    # 第一遍收集源码推算的标签编号（供 .aux 缺失的标签使用），第二遍正式渲染。
    run()
    for renderer in filter(None, (main_renderer, supp_renderer)):
        renderer.refs.source = dict(renderer.source_labels)
        renderer.reset()
        renderer.unknown.clear()
        renderer.unknown_envs.clear()
        renderer.unresolved_refs.clear()
        renderer.unresolved_cites.clear()
        renderer.ref_mismatch.clear()
        renderer.table_fallbacks.clear()
        renderer.warnings.clear()
        renderer.counts.clear()
        renderer.bib.used.clear()
    items, title = run()
    return Rendered(items, main_renderer, supp_renderer, title)




# ---------------------------------------------------------------------------
# 文档级：源（插件 source-latex）与渲染（插件 render-latex）
# ---------------------------------------------------------------------------


def source(pipe, provider: FileProvider | None, lang: str) -> LangEnv:
    """钩子 doc.source：provider 为 None 时给该语言的空环境（文档没有这种语言）。"""
    if provider is None:
        return empty_env(lang)
    return lang_env(provider, lang, pipe.include_supp, pipe.doc, user_rules(pipe.paper.render_settings()))


def bib_titles_for(pipe) -> dict:
    if "bib_titles" not in pipe.cache:
        doc, root = pipe.doc, pipe.doc.root
        bib_files = sorted(root.glob("*.bib")) + sorted(pipe.paper.dir.glob("manuscript/*.bib"))
        for lang in doc.langs():
            if doc.lang_dir(lang) != root:
                bib_files += sorted(doc.lang_dir(lang).glob("*.bib"))
        pipe.cache["bib_titles"] = parse_bib_titles(bib_files)
    return pipe.cache["bib_titles"]


def doc_links(pipe, lang: str) -> dict[Path, str]:
    """同一篇论文里其他已登记文档的 aux 路径 → 跳转地址前缀（?paper=…&doc=…#L-<语言>-，后接标签名）。
    对方没有这种语言（如只有英文的扩展结果）时跳到它有的那种语言。"""
    links: dict[Path, str] = {}
    try:
        docs = pipe.paper.docs()[0]
    except Exception:  # noqa: BLE001 - 文档清单读不到时跨文档引用只显示编号
        return links
    for other in docs:
        target = lang if other.main(lang) else next(iter(other.langs()), None)
        if other.id == pipe.doc.id or target is None:
            continue
        path = (other.lang_dir(target) / other.build_dir / f"{other.stem(target)}.aux").resolve()
        query = {"paper": pipe.paper.id} if other.id == "main" else {"paper": pipe.paper.id, "doc": other.id}
        links[path] = "?" + urlencode(query) + "#" + anchor_id(target, "")
    return links


def doc_aux(doc: DocConfig, lang: str, env: LangEnv, links: dict[Path, str] | None = None) -> tuple[AuxData, dict]:
    aux, bbl = load_aux(doc.root, lang, doc.build_dir, doc.stem(lang), env.externals, doc.lang_dir(lang), links)
    if doc.kind == "supplement":
        # 补充材料引用正文标签（M- 前缀）时，正文 aux 以 xr 方式并入。
        parse_aux(doc.lang_dir(lang) / doc.build_dir / "main.aux", aux, prefix="M-")
    return aux, bbl


def supp_aux(doc: DocConfig, lang: str) -> tuple[AuxData, dict]:
    """旧用法（正文后接补充材料）中补充材料部分的 aux；当前稿与对比基准必须用同一套，否则补充材料
    各段在基准中按正文编号渲染、在当前稿按补充材料编号渲染，被误判为“本轮修改”。"""
    supp = load_aux(doc.root, lang, doc.build_dir, "supplementary", [], doc.lang_dir(lang))
    parse_aux(doc.lang_dir(lang) / doc.build_dir / "main.aux", supp[0], prefix="M-")
    return supp


def render(pipe, env: LangEnv, lang: str, assets=None, base: bool = False) -> Rendered:
    """钩子 doc.render：渲染一种语言（base=True 时为对比基准：文档必有此语言，aux 仍取工作区构建产物）。"""
    doc = pipe.doc
    has_lang = bool(doc.main(lang))
    if base or has_lang:
        aux, bbl = doc_aux(doc, lang, env, doc_links(pipe, lang))
    else:
        aux, bbl = AuxData(), {}
    supp = supp_aux(doc, lang) if pipe.include_supp and (base or has_lang) else None
    rendered = render_language(env, aux, bbl, bib_titles_for(pipe), assets, supp)
    rendered.aux_info = {"path": aux.paths[0] if aux.paths else None, "mtime": aux.mtime,
                         "labels": len(aux.labels), "cites": len(aux.cites)}
    return rendered


def files(env: LangEnv) -> list[str]:
    return list(env.walk.files)
