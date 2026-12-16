"""文档流水线（核心）：调度源 → 渲染 → 同步 → 基准 → 组装 → 收尾，按编号对齐两种语言、标出相对基准的改动、统计。

核心只认 ``marglot.model`` 的条目合同，不解析标记语言；源、渲染、同步状态、对比基准、行变换都由插件经钩子提供。
一切只读：稿件源文件、构建产物与 Git 都不写；页面缓存在内存，插件可在指定的状态目录缓存基准。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import gitinfo, plugin_settings
from .config import DECLARATION, DocConfig, PaperConfig
from .model import SECTION_LEVELS, Item
from .outline import language_outlines
from .providers import WorktreeProvider

LANGS = ("zh", "en")


# ---------------------------------------------------------------------------
# 对齐
# ---------------------------------------------------------------------------


def item_keys(items: list[Item]) -> list[str]:
    """块按编号；标题按其后第一个编号块（中英标签名可能不同）；独立编号的标题按编号。"""
    keys: list[str | None] = [None] * len(items)
    next_block: str | None = None
    for index in range(len(items) - 1, -1, -1):
        item = items[index]
        if item.type == "block":
            keys[index] = "b:" + item.id
            next_block = item.id
        elif item.id:
            keys[index] = "b:" + item.id
            next_block = item.id
        else:
            anchor = next_block or (item.label or f"end{index}")
            keys[index] = f"h:{item.level}:{anchor}"
    seen: Counter = Counter()
    result = []
    for key in keys:
        seen[key] += 1
        result.append(key if seen[key] == 1 else f"{key}#{seen[key]}")
    return result


def merge(zh_keys: list[str], en_keys: list[str]) -> list[str]:
    """以中文顺序为主；仅英文的条目插在其前一个共同条目之后。"""
    zh_set = set(zh_keys)
    anchored: dict[str | None, list[str]] = {}
    previous: str | None = None
    for key in en_keys:
        if key in zh_set:
            previous = key
        else:
            anchored.setdefault(previous, []).append(key)
    order = list(anchored.get(None, []))
    for key in zh_keys:
        order.append(key)
        order.extend(anchored.get(key, []))
    return order


# ---------------------------------------------------------------------------
# 文档
# ---------------------------------------------------------------------------


@dataclass
class Built:
    doc: dict
    signature: str
    built_at: float
    stats: dict
    files: dict = field(default_factory=dict)  # 语言 → 本次解析读到的源文件（判断 PDF 是否过期）
    deps: list = field(default_factory=list)  # 本次解析经工作区读过的全部文件（\input 的章节、类文件等），缓存按其 stat 失效


def manuscript_prefix(paper: PaperConfig, repo: Path) -> str:
    return paper.manuscript.relative_to(repo).as_posix()


NO_SYNC = {"ok": False, "result": None, "error": "本文档未参与同步检查", "exit": None, "disabled": True}
# 没有插件提供对比基准（钩子 doc.base）时的 header.base（字段齐全，页面不显示基准）。
NO_BASE = {"ref": "", "commit": None, "short": "", "note": "", "requested": None, "disabled": True}
# /document 响应的字段顺序：核心字段在前（PAYLOAD_HEAD），插件在 doc.finish 里补的字段按插件顺序跟在其后，
# 最后是 PAYLOAD_TAIL。默认集合下与插件化之前的响应逐字节相同。
PAYLOAD_HEAD = ("paper", "document", "header", "rows", "toc", "toc_langs", "bib")
PAYLOAD_TAIL = ("sync_global", "stats", "options")


class PipelineError(RuntimeError):
    """文档流水线缺少必需的插件（源或渲染）。"""


@dataclass
class Pipeline:
    """一次构建的上下文，传给文档流水线的各个钩子（见 plugins.CORE_HOOKS 的 doc.*）。"""

    paper: PaperConfig
    repo: Path
    doc: DocConfig
    include_supp: bool
    state_dir: Path | None
    base_ref: str | None
    host: object
    cache: dict = field(default_factory=dict)  # 插件在一次构建内共享的缓存（如参考文献标题表）
    ext: dict = field(default_factory=dict)    # 插件跨构建保留的文档级状态（PaperState.ext，按插件名分键）

    current: dict = field(default_factory=dict, init=False)
    deps: list = field(default_factory=list, init=False)

    def render_current(self) -> tuple[dict, dict]:
        """工作区源与渲染，整页和单段对比共用（含图片登记）。"""
        doc = self.doc
        source, render = self.hook("doc.source"), self.hook("doc.render")
        if source is None or render is None:
            raise PipelineError("没有启用文档源与渲染插件（钩子 doc.source / doc.render），无法解析稿件")

        # 1. 源。
        provider = WorktreeProvider(doc.root)
        envs = {lang: source(self, provider if doc.main(lang) else None, lang) for lang in LANGS}
        # 2. 渲染（渲染前由钩子 doc.assets 准备图片等资源；没有提供者时不登记资源）。
        attach = self.hook("doc.assets")
        assets = attach(self, envs) if attach else None
        rendered = {lang: render(self, envs[lang], lang, assets) for lang in LANGS}
        self.current = rendered
        self.deps = sorted(map(str, provider.reads))
        return envs, rendered

    def hook(self, name: str):
        return self.host.hook(name)

    def hooks(self, name: str) -> list:
        return self.host.hooks(name)

    def render_at(self, provider) -> dict:
        """对比基准：用同一组源/渲染插件渲染另一个版本（如某个提交）中文档拥有的各语言；读不到的语言跳过。"""
        source, render = self.hook("doc.source"), self.hook("doc.render")
        out = {}
        for lang in self.doc.langs():
            try:
                env = source(self, provider, lang)
            except FileNotFoundError:
                continue
            out[lang] = render(self, env, lang, None, base=True)
        return out


_DEFAULT_HOST = None


def default_host():
    """未显式给插件宿主时用的默认宿主：全部内置插件按默认集合启用（与 config.toml 无 [plugins] 时相同）。"""
    global _DEFAULT_HOST
    if _DEFAULT_HOST is None:
        from . import config as configmod
        from .builtin import BUILTIN
        from .plugins import PluginHost, available_plugins

        try:  # 本工具目录的 config.toml 的 [plugins]；读不到时用内置默认集合
            table = plugin_settings.table_for(configmod.load())
        except (OSError, ValueError, KeyError):
            table = {}
        _DEFAULT_HOST = PluginHost(available_plugins(BUILTIN, table), table)
    return _DEFAULT_HOST


def build(paper: PaperConfig, repo: Path, base_ref: str | None = None, include_supp: bool = False,
          state_dir: Path | None = None, doc: DocConfig | None = None, plugins=None, ext: dict | None = None) -> Built:
    """文档流水线：源 → 渲染 → 同步 → 基准 → 组装（含行变换）→ 收尾。除组装外每一步都由插件提供。

    ext：插件跨构建保留的文档级状态（PaperState.ext）；不给时每次新建。"""
    started = time.time()
    host = plugins or default_host()
    doc = doc or paper.doc()
    root = doc.root
    include_supp = include_supp and doc.id == "main"  # 旧用法：正文后接补充材料
    pipe = Pipeline(paper, repo, doc, include_supp, state_dir, base_ref, host, ext=ext if ext is not None else {})
    envs, rendered = pipe.render_current()
    aux_info = {lang: rendered[lang].aux_info for lang in LANGS}

    # 3. 同步状态（钩子 doc.sync；没有提供者时各行不带同步状态）。
    syncer = host.hook("doc.sync")
    sync = syncer(pipe) if syncer else None
    check = sync["check"] if sync else dict(NO_SYNC)

    # 4. 对比基准（钩子 doc.base；没有提供者时不标改动）。
    based = host.hook("doc.base")
    base = based(pipe) if based else None
    base_rendered = base["rendered"] if base else {}

    # 5. 组装（核心：按编号对齐、改动标记、行变换、统计）。
    doc_payload = assemble(paper, repo, envs, rendered, base_rendered, sync, check, doc, pipe)
    doc_payload["header"]["base"] = {
        "ref": base["name"],
        "commit": base["commit"],
        "short": (base["commit"] or "")[:7],
        "note": base["note"] or base["error"],
        "requested": base_ref,
    } if base else dict(NO_BASE, requested=base_ref)
    doc_payload["header"]["build"]["aux"] = aux_info
    doc_payload["header"]["build"]["seconds"] = round(time.time() - started, 2)
    doc_payload["options"] = {"supp": include_supp}
    # 6. 收尾（钩子 doc.finish：插件给响应补字段，如公式宏表）。
    for finish in host.hooks("doc.finish"):
        finish(pipe, envs, doc_payload)
    head = {k: doc_payload[k] for k in PAYLOAD_HEAD if k in doc_payload}
    tail = {k: doc_payload[k] for k in PAYLOAD_TAIL if k in doc_payload}
    doc_payload = head | {k: v for k, v in doc_payload.items() if k not in head and k not in tail} | tail
    files = {lang: [str(root / rel) for rel in envs[lang].files] for lang in doc.langs()}
    return Built(doc_payload, "", started, doc_payload["stats"], files, pipe.deps)


def block_payload(item: Item, lang: str) -> dict:
    return {
        "html": item.html,
        "file": ("zh/" if lang == "zh" else "") + item.file if not item.file.startswith("zh/") else item.file,
        "line": item.line,
        "sha": item.sha,
        "labels": item.labels,
        "visible": item.visible,
    }


def assemble(paper, repo, envs, rendered, base_rendered, sync, check, doc: DocConfig | None = None, pipe=None) -> dict:
    """sync：钩子 doc.sync 的结果（{"per_id", "global", "header"}）；为 None 时各行不带同步状态。

    rendered 的 classify 与 differ 决定块类型与改动对比（合同见 marglot.model）。"""
    doc = doc or paper.doc()
    per_id = sync["per_id"] if sync else None
    global_sync = sync["global"] if sync else []
    model = rendered[LANGS[0]]
    entries = {lang: rendered[lang].items for lang in LANGS}
    keys = {lang: item_keys(entries[lang]) for lang in LANGS}
    by_key = {lang: dict(zip(keys[lang], entries[lang])) for lang in LANGS}
    order = merge(keys["zh"], keys["en"])

    base_by_key: dict[str, dict] = {}
    base_order: list[str] = []
    for lang in LANGS:
        if lang in base_rendered:
            bkeys = item_keys(base_rendered[lang].items)
            base_by_key[lang] = dict(zip(bkeys, base_rendered[lang].items))
            for key in bkeys:
                if key not in base_order:
                    base_order.append(key)
    has_base = bool(base_rendered)

    rows: list[dict] = []
    section_index = -1
    for key in order:
        zh = by_key["zh"].get(key)
        en = by_key["en"].get(key)
        if zh and en and zh.type != en.type:
            # 同一编号在一种语言是独立编号的标题、另一种是正文块（结构尚未同步）：标题按行内标题块显示。
            zh, en = [e.as_block() if e.type == "heading" else e for e in (zh, en)]
        first = zh or en
        if first.type == "heading":
            row = heading_row(key, zh, en, base_by_key, has_base, per_id or {}, model.differ)
            if per_id is None:
                row.pop("sync", None)
            elif len(doc.langs()) < 2 and "sync" in row:
                row["sync"] = {"state": "monolingual", "warnings": []}
            if row["level"] in SECTION_LEVELS:
                section_index = len(rows)
            rows.append(row)
            continue
        row = block_row(key, zh, en, base_by_key, has_base, per_id or {}, model)
        if per_id is None:
            del row["sync"]
        elif len(doc.langs()) < 2:
            row["sync"] = {"state": "monolingual", "warnings": []}
        row["section"] = section_index
        rows.append(row)

    # 基准中有、当前已删除的段落：放在其前一个仍存在的条目之后。
    ghosts: list[tuple[str, dict]] = []  # 按语言的标题序列也要知道它们的位置：(key, {语言: 其前一个该语言仍有的条目})
    if has_base:
        present = set(order)
        positions = {row["key"]: i for i, row in enumerate(rows)}
        inserts: dict[int, list[dict]] = {}
        previous_present = None
        lang_keys = {lang: set(keys[lang]) for lang in LANGS}
        previous_in: dict[str, str | None] = {lang: None for lang in LANGS}
        for key in base_order:
            if key in present:
                previous_present = key
                for lang in LANGS:
                    if key in lang_keys[lang]:
                        previous_in[lang] = key
                continue
            if not key.startswith("b:"):
                continue
            ghosts.append((key, dict(previous_in)))
            ghost = {"type": "block", "key": key, "id": key[2:], "deleted": True, "kind": "deleted",
                     "zh": None, "en": None, "diff": {}, "changed": {}, "sync": {"state": "deleted", "warnings": []},
                     "media": [], "media_shared": False, "wide": False, "unmarked": key.startswith("b:~")}
            if per_id is None:
                del ghost["sync"]
            for lang in LANGS:
                old = base_by_key.get(lang, {}).get(key)
                if old:
                    ghost["diff"][lang] = model.differ.whole(old.tokens, "deleted")
            anchor_index = positions.get(previous_present, -1)
            inserts.setdefault(anchor_index, []).append(ghost)
        if inserts:
            new_rows = list(inserts.get(-1, []))
            for index, row in enumerate(rows):
                new_rows.append(row)
                new_rows.extend(inserts.get(index, []))
            rows = new_rows
            # 重新计算 section 索引。
            section_index = -1
            for index, row in enumerate(rows):
                if row["type"] == "heading" and row["level"] in SECTION_LEVELS:
                    section_index = index
                elif row["type"] == "block":
                    row["section"] = section_index

    # 行变换（钩子 doc.rows，如图表浮动体移到段落逻辑位置；LaTeX/PDF 不变）。没有行变换时各行按源码顺序。
    # item_of(row, lang) 给出该行在某语言的文档源原始条目（Item.source）。
    def item_of(row: dict, lang: str):
        item = by_key[lang].get(row["key"])
        return item.source if item else None

    float_warnings: list[dict] = []
    transforms = pipe.hooks("doc.rows") if pipe is not None else []
    for transform in transforms:
        rows, warnings = transform(pipe, rows, item_of)
        float_warnings += warnings
    if not transforms:
        for index, row in enumerate(rows):
            row["source_order"] = index

    # 统计。
    ids = {lang: [e.id for e in entries[lang] if e.type == "block" and not e.unmarked]
           + [e.id for e in entries[lang] if e.type == "heading" and e.id]
           for lang in LANGS}
    zh_ids, en_ids = set(ids["zh"]), set(ids["en"])
    renderer_stats = {lang: rendered[lang].stats() for lang in LANGS}
    block_rows = [r for r in rows if r["type"] == "block" and not r.get("deleted")]
    doc_stats = {
        "zh_blocks": len(zh_ids),
        "en_blocks": len(en_ids),
        "aligned": len(zh_ids & en_ids),
        "zh_only": sorted(zh_ids - en_ids),
        "en_only": sorted(en_ids - zh_ids),
        "unmarked": {lang: sum(1 for e in entries[lang] if e.type == "block" and e.unmarked
                               and e.part == "main") for lang in LANGS},
        "supplement_blocks": {lang: sum(1 for e in entries[lang] if e.type == "block" and e.part == "supp")
                              for lang in LANGS},
        "headings": {lang: sum(1 for e in entries[lang] if e.type == "heading") for lang in LANGS},
        "figures": sum(1 for r in block_rows if r["kind"] == "figure"),
        "tables": sum(1 for r in block_rows if r["kind"] == "table"),
        "changed": sum(1 for r in rows if r.get("changed") and any(r["changed"].values())),
        "deleted": sum(1 for r in rows if r.get("deleted")),
        "floats_relocated": [{"id": r.get("id"), **r["relocated"]} for r in rows if r.get("relocated")],
        "float_warnings": float_warnings,
        "render": renderer_stats,
        "walk_warnings": {lang: envs[lang].warnings[:50] for lang in LANGS},
        "sync_check": {
            "ok": check.get("ok"),
            "exit": check.get("exit"),
            "error": check.get("error"),
            "zh_paragraphs": (check.get("result") or {}).get("zh_paragraphs"),
            "en_paragraphs": (check.get("result") or {}).get("en_paragraphs"),
            "warnings": Counter(w.get("code") for w in (check.get("result") or {}).get("warnings", [])),
        },
    }
    header = header_info(paper, repo, rendered, sync, doc)
    outline = [  # 目录：节级标题
        {"index": i, "key": r["key"], "level": r["level"], "starred": r.get("starred", False),
         "number": (r["zh"] or r["en"] or {}).get("number", ""),
         "zh": (r["zh"] or {}).get("text", ""), "en": (r["en"] or {}).get("text", "")}
        for i, r in enumerate(rows)
        if r["type"] == "heading" and r["level"] in SECTION_LEVELS
    ]
    # 按语言的标题序列（目录按一种语言的标题建；上面的 outline 字段保持不变，向后兼容）。
    by_lang = language_outlines(entries, keys, ghosts)
    bib = {}
    for lang in LANGS:
        bib.update(rendered[lang].bib_tables(lang))
    return {
        "paper": {"id": paper.id, "dir": paper.name, "name": paper.display_name},
        "document": {**doc.as_dict(paper.dir), "monolingual": doc.langs()[0] if len(doc.langs()) == 1 else None},
        "header": header,
        "rows": rows,
        "toc": outline,
        "toc_langs": by_lang,
        "bib": bib,
        "sync_global": global_sync,
        "stats": doc_stats,
    }


def changed_state(key: str, entry: Item | None, lang: str, base_by_key: dict, has_base: bool, differ) -> str | None:
    if not has_base:
        return None
    base = base_by_key.get(lang, {}).get(key)
    if entry is None:
        # 只在一种语言里删掉的段（另一种语言还在，行仍存在）：标为该语言“本轮删除”。
        return "deleted" if base is not None else None
    if base is None:
        return "added"
    return None if differ.same(base.tokens, entry.tokens) else "modified"


def sync_for(pid: str | None, zh: dict | None, en: dict | None, per_id: dict, unmarked: bool, part: str) -> dict:
    """逐段同步状态：取自 zh_en_sync check --json；本视图（正文）中只有一侧时以单侧为准。

    同步工具在建立了中文补充材料的稿件上会把补充材料一并检查，某编号可能只在正文的一侧、
    却在另一语言的补充材料里出现；此时状态记为仅中文/仅英文，工具给出的告警码保留在 codes 中。
    """
    if part == "supp":
        return {"state": "monolingual", "warnings": []}
    if unmarked or not pid:
        return {"state": "unmarked", "warnings": []}
    entry = per_id.get(pid) or {}
    state = entry.get("state", "aligned")
    if zh is None:
        state = "en-only"
    elif en is None:
        state = "zh-only"
    elif state in ("zh-only", "en-only"):
        state = "aligned"
    return {"state": state, "warnings": entry.get("warnings", []), "codes": entry.get("codes", [])}


def heading_row(key, zh: Item | None, en: Item | None, base_by_key, has_base, per_id, differ) -> dict:
    first = zh or en
    out = {"type": "heading", "key": key, "id": first.id, "level": first.level, "starred": first.starred}
    for lang, entry in (("zh", zh), ("en", en)):
        if entry is None:
            out[lang] = None
            continue
        out[lang] = {"html": entry.html, "text": entry.text, "number": entry.number,
                     "anchor": entry.anchor, "file": ("zh/" if lang == "zh" else "") + entry.file, "line": entry.line}
    out["changed"] = {lang: changed_state(key, e, lang, base_by_key, has_base, differ)
                      for lang, e in (("zh", zh), ("en", en))}
    if first.id:
        out["sync"] = sync_for(first.id, zh, en, per_id, False, "main")
    return out


def block_row(key, zh: Item | None, en: Item | None, base_by_key, has_base, per_id, model) -> dict:
    """model：渲染结果（classify 给出块类型与是否通栏，differ 做改动对比）。"""
    item = zh or en
    kind, wide = model.classify(zh, en)
    differ = model.differ
    row = {"type": "block", "key": key, "id": item.id, "kind": kind, "wide": wide, "unmarked": item.unmarked,
           "part": item.part}
    media: dict[str, list] = {}
    for lang, entry in (("zh", zh), ("en", en)):
        row[lang] = block_payload(entry, lang) if entry else None
        media[lang] = entry.media if entry else []
    zh_media = [m["id"] for m in media["zh"]]
    en_media = [m["id"] for m in media["en"]]
    row["media"] = media["en"] or media["zh"]
    row["media_shared"] = bool(row["media"]) and (zh_media == en_media or not zh_media or not en_media)
    if not row["media_shared"]:
        row["media"] = []
    row.update(block_diff(key, zh, en, base_by_key, has_base, differ))
    row["sync"] = sync_for(item.id, zh, en, per_id, item.unmarked, item.part)
    return row


def block_diff(key, zh, en, base_by_key, has_base, differ) -> dict:
    """整页与单段接口共用，含单侧语言新增和删除。"""
    row = {}
    row["changed"] = {lang: changed_state(key, e, lang, base_by_key, has_base, differ)
                      for lang, e in (("zh", zh), ("en", en))}
    row["diff"] = {}
    for lang, entry in (("zh", zh), ("en", en)):
        state = row["changed"][lang]
        base = base_by_key.get(lang, {}).get(key)
        if state == "deleted" and base is not None:
            row["diff"][lang] = differ.whole(base.tokens, "deleted")
            continue
        if not state or entry is None:
            continue
        if state == "added" or base is None:
            row["diff"][lang] = differ.whole(entry.tokens, "added")
        else:
            row["diff"][lang] = differ.html(base.tokens, entry.tokens, lang)
    return row


def header_info(paper: PaperConfig, repo: Path, rendered: dict, sync: dict | None, doc: DocConfig | None = None) -> dict:
    """sync 为 None（没有插件提供同步状态）时 header 不带 sync 字段。"""
    doc = doc or paper.doc()
    prefix = doc.root.relative_to(repo).as_posix()
    pdfs = {}
    for lang in LANGS:
        pdf = doc.pdf(lang)
        pdfs[lang] = pdf.stat().st_mtime if pdf and pdf.is_file() else None
    header = {
        "title": {lang: rendered[lang].title for lang in LANGS},
        "commit": gitinfo.head(repo),
        "dirty": gitinfo.dirty(repo, prefix, doc.lang_root("zh") or "zh"),
    }
    if sync is not None:
        header["sync"] = sync["header"]
    header["build"] = {"rendered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "pdf": pdfs}
    return header


# ---------------------------------------------------------------------------
# 缓存
# ---------------------------------------------------------------------------


def signature(paper: PaperConfig, repo: Path, extra: str, state_dir: Path | None = None,
              doc: DocConfig | None = None, host=None, ext: dict | None = None, deps: list | None = None) -> str:
    """稿件文件 stat 与 Git HEAD 的变化指纹，加上各插件（钩子 doc.signature）给出的部分（如图片源文件、默认基准）。

    稿件文件：常用子目录里的源文件，加上上次解析实际读过的文件 deps（\\input 到任意子目录的章节、类文件等）。"""
    parts = [extra, gitinfo.git(repo, "rev-parse", "HEAD", check=False)]
    if host is not None:
        parts.append(host.signature)
    parts.append(file_signature(paper, doc, deps))
    for extra_parts in (host.hooks("doc.signature") if host is not None else []):
        parts += extra_parts(paper, repo, state_dir, ext if ext is not None else {})
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def file_signature(paper: PaperConfig, doc: DocConfig | None, deps: list | None = None) -> str:
    """工作区源、配置和渲染所需的构建产物。历史提交的渲染也读取当前 aux/bbl。"""
    parts = [repr(paper.settings)]
    if doc is None:
        try:
            doc = paper.doc()
        except KeyError:  # 稿件尚无可识别的主文件：只看稿件目录
            doc = DocConfig("main", "正文", "manuscript", paper.manuscript, build_dir=paper.build_dir)
    root = doc.root
    dirs = [paper.dir / "manuscript", root, root / "sections", root / "supp", root / "shared", root / "shared" / "tables", root / "zh",
            root / "zh" / "sections", root / "zh" / "supp", root / doc.build_dir, root / "zh" / doc.build_dir]
    for lang in doc.langs():
        base = doc.lang_dir(lang)
        dirs += [base, base / "sections", base / "supp", base / doc.build_dir]
    dirs = list(dict.fromkeys(dirs))
    parts.append(repr(doc.as_dict()))
    try:  # [render] 改了要重新渲染
        st = (paper.dir / DECLARATION).stat()
        parts.append(f"{DECLARATION}:{st.st_mtime_ns}:{st.st_size}")
    except OSError:
        pass
    for directory in dirs:
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    if entry.is_file() and entry.name.endswith((".tex", ".aux", ".bbl", ".json", ".tsv", ".bib", ".md", ".cls", ".sty", ".cfg")):
                        st = entry.stat()
                        parts.append(f"{entry.path}:{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            continue
    for path in deps or []:
        try:
            st = os.stat(path)
            parts.append(f"{path}:{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            parts.append(f"{path}:missing")
    return hashlib.sha1("\n".join(sorted(set(parts))).encode("utf-8")).hexdigest()


class PaperState:
    """一篇论文中一个文档的渲染缓存（按 基准提交 × 是否含补充材料 分别缓存）。

    文档配置每次取用时重新读取（paper-review.toml 改动无需重启）；最近一次解析的时间与结果记在 last。
    """

    def __init__(self, paper: PaperConfig, repo: Path, state_dir: Path, doc_id: str | None = None, plugins=None):
        self.paper = paper
        self.plugins = plugins or default_host()  # 插件宿主（文档流水线的各步）
        self.repo = repo
        self.state_dir = state_dir
        if doc_id is None:
            try:
                doc_id = paper.doc().id
            except KeyError:
                doc_id = "main"
        self.doc_id = doc_id
        self.ext: dict = {}  # 插件跨构建保留的文档级状态（按插件名分键，如图片登记表）
        self.cache: dict[tuple, Built] = {}
        self._anchors = None
        self.lock = threading.Lock()
        self.last: dict = {}

    @property
    def doc(self) -> DocConfig:
        return self.paper.doc(self.doc_id)

    def _doc_or_none(self) -> DocConfig | None:
        try:
            return self.doc
        except KeyError:
            return None

    def link_anchors(self) -> tuple[dict[str, str], dict[str, set[str]]]:
        """从当前稿件读取段号和跨语言标签。仅缓存索引，不加载或写入对比基准。"""
        with self.lock:
            doc = self.doc
            if self._anchors:
                sig, deps, index = self._anchors
                if sig == file_signature(self.paper, doc, deps):
                    return index
            pipe = Pipeline(self.paper, self.repo, doc, False, None, None, self.plugins)
            _, rendered = pipe.render_current()
            ids, labels = {}, {}
            import html
            import re
            self.link_previews = {}
            for lang, data in rendered.items():
                for key, item in zip(item_keys(data.items), data.items):
                    ids[key] = item.id or key
                    preview = item.title or item.text or html.unescape(re.sub(r"<[^>]*>", "", item.html))
                    for anchor in (item.id or key, *item.labels, item.anchor):
                        if anchor:
                            self.link_previews[lang, anchor] = " ".join(preview.split())[:320]
                    if item.id:
                        ids[item.id] = item.id
                    for label in (*item.labels, item.anchor):
                        if label:
                            labels.setdefault(label, set()).add(lang)
            index = ids, labels
            self._anchors = (file_signature(self.paper, doc, pipe.deps), pipe.deps, index)
            return index

    def get(self, base_ref: str | None = None, include_supp: bool = False, force: bool = False) -> Built:
        with self.lock:
            doc = self._doc_or_none()
            commit = gitinfo.resolve(self.repo, base_ref) if base_ref else None
            key = (commit or base_ref or "", include_supp)
            cached = self.cache.get(key)
            sig = self.signature(key, doc, cached.deps if cached else None)
            if cached is not None and cached.signature == sig and not force:
                return cached
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                if doc is None and self.doc_id != "main":
                    doc = self.doc  # 文档已从清单中移除：抛 KeyError
                built = build(self.paper, self.repo, base_ref, include_supp, self.state_dir, doc=doc,
                              plugins=self.plugins, ext=self.ext)
            except Exception as exc:
                self.last = {"parsed_at": stamp, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:2000]}
                raise
            built.signature = self.signature(key, doc, built.deps)
            self.cache[key] = built
            self.last = {"parsed_at": stamp, "ok": True, "error": "",
                         "seconds": built.doc.get("header", {}).get("build", {}).get("seconds"), "files": built.files}
            return built

    def signature(self, key: tuple, doc: DocConfig | None, deps: list | None = None) -> str:
        return signature(self.paper, self.repo, f"{key}", self.state_dir, doc, self.plugins, self.ext, deps)

    def content_signature(self) -> str:
        """当前工作副本的只读内容指纹，不进行 Git 历史比较。

        覆盖本地源依赖、工作区、配置和构建产物变化，且不依赖已渲染缓存。
        """
        # 包含任意深度的本地源依赖；不依赖进程内解析缓存，重启前后保持一致。
        # 只读 stat，不扫描 PDF 文字层或 Git 历史。
        deps = []
        for root, dirs, names in os.walk(self.paper.dir):
            dirs[:] = [name for name in dirs if not name.startswith(".")
                       and name not in ("node_modules", "__pycache__")]
            for name in names:
                if name.endswith((".tex", ".bib", ".cls", ".sty", ".cfg")):
                    deps.append(str(Path(root) / name))
        parts = [file_signature(self.paper, self._doc_or_none(), deps), self.plugins.signature]
        return hashlib.sha1(repr(parts).encode()).hexdigest()

    def current_signature(self, base_ref: str | None = None, include_supp: bool = False) -> str:
        commit = gitinfo.resolve(self.repo, base_ref) if base_ref else None
        key = (commit or base_ref or "", include_supp)
        cached = self.cache.get(key)
        return self.signature(key, self._doc_or_none(), cached.deps if cached else None)


def build_doc(cfg, paper, state_dir: Path | None, base: str | None = None, supp: bool = False,
              doc: str | None = None):
    """命令行与插件用：构建某篇论文某个文档的渲染结果（返回 (PaperState, Built)）。"""
    from .builtin import BUILTIN
    from .plugins import PluginHost, available_plugins

    table = plugin_settings.table_for(cfg)
    host = PluginHost(available_plugins(BUILTIN, table), table)  # 按 config.toml 的 [plugins]
    state = PaperState(paper, cfg.repo, paper.state_dir(state_dir), paper.doc(doc).id, plugins=host)
    return state, state.get(base_ref=base, include_supp=supp)
