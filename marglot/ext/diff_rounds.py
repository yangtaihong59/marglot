"""内置插件 diff-rounds：对比基准与“本轮修改”。

- 钩子 ``doc.base``：选定对比基准（config 的 ``default_base``：last-round / 显式 ref / 同步 tag / HEAD；或页面所选 ref），
  用同一组源/渲染插件渲染基准版本，供核心逐段标记新增/修改/删除并做行内 diff；
- HTTP：``GET /api/papers/{pid}/refs``（基准候选）、``GET /api/papers/{pid}/para-diff``（某段相对某基准的对比）、
  ``GET /api/papers/{pid}/read-base``（“读后有改动”的段落在标为已读时所在的版本）；
- 前端：基准下拉、“展开改动对比”、“本轮修改”、段落工具条“对比”、批注里的“改前与改后”。

轮次快照 ``refs/paper-review/<论文>/round-<n>`` 仍由核心在提交时写（批注数据的一部分），本插件只读取。
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from .. import gitinfo
from ..config import PaperConfig
from ..document import Pipeline, block_diff, changed_state, item_keys, manuscript_prefix, merge, signature
from ..gitinfo import git, resolve
from ..plugins import Plugin, PluginContext
from ..render_cache import RenderCache, compact, render_key


def default_base(paper: PaperConfig, repo: Path, state_dir: Path | None = None) -> tuple[str, str | None, str]:
    """默认对比基准（“本轮修改”相对谁）。

    1. config.toml 中该论文的 default_base：last-round 取最近已提交轮次提交时的稿件——依次用该轮的
       snapshot_sha（提交时工作区快照）、commit_sha（提交时 HEAD）、同步 tag；其他值作为显式 ref。
       同步 tag 放最后：它只在中英同步时更新，可能停在好几轮之前（连续多轮都记着
       同一个旧 tag），用它做基准会把多轮的改动都标成“本轮修改”；
    2. 否则取本稿 SYNC.md/SYNC.json 记录、且本地存在的同步 tag 中的倒数第二个，即“本轮修订前”：
       一轮修订以同步 tag 收尾，审阅时要看的是相对上一次同步的改动；
    3. 只有一个同步 tag 时用它，一个都没有时用 HEAD。
    """
    if paper.default_base == "last-round":
        # 不使用 Store：其初始化和轮次查询可能建表、迁移或创建新轮次。
        path = (state_dir if state_dir is not None else paper.state_dir()) / "annotations.sqlite"
        row = None
        if not path.is_file():
            note = "last-round：批注库不存在；退回自动规则；"
        else:
            try:
                with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(rounds)")}
                    snap = "snapshot_sha" if "snapshot_sha" in cols else "NULL"
                    row = conn.execute(
                        f"SELECT round, sync_tag, commit_sha, {snap} FROM rounds "
                        "WHERE paper = ? AND submitted_at IS NOT NULL AND submitted_at != '' "
                        "ORDER BY round DESC LIMIT 1", (paper.name,)
                    ).fetchone()
                note = "last-round：无已提交轮次；退回自动规则；"
            except sqlite3.Error as exc:
                note = f"last-round：读取批注库失败（{exc}）；退回自动规则；"
        if row is not None:
            number, tag, sha, snap_sha = row
            commit = gitinfo.resolve(repo, snap_sha) if snap_sha else None
            if commit:
                return snap_sha, commit, ""
            # 旧轮次没有快照：提交时的 HEAD 最接近当时页面上的稿件（未提交的改动除外）。
            commit = gitinfo.resolve(repo, sha) if sha else None
            if commit:
                return sha, commit, ""
            commit = gitinfo.resolve(repo, f"refs/tags/{tag}") if tag else None
            reason = f"第 {number} 轮的快照与 commit_sha {sha or '未记录'} 在本地不可用"
            if commit:
                return tag, commit, f"{reason}，改用该轮同步 tag {tag}（可能早于该轮提交）"
            note = f"last-round：{reason}，同步 tag {tag or '未记录'} 也不可用；退回自动规则；"
    elif paper.default_base:
        commit = gitinfo.resolve(repo, paper.default_base)
        if commit:
            return paper.default_base, commit, ""
        note = f"config.toml 指定的基准 {paper.default_base} 无法解析；"
    else:
        note = ""
    tags = [(tag, gitinfo.resolve(repo, tag)) for tag in sync_tags_for(paper.manuscript)]
    available = [(tag, commit) for tag, commit in tags if commit]
    missing = [tag for tag, commit in tags if not commit]
    if len(available) >= 2:
        tag, commit = available[-2]
        return tag, commit, note
    if available:
        tag, commit = available[-1]
        return tag, commit, note
    if missing:
        note += f"本稿同步点 {missing[-1]} 在本地不存在，改用 HEAD"
    return "HEAD", gitinfo.resolve(repo, "HEAD"), note


def sync_tags_for(manuscript: Path) -> list[str]:
    """本稿 SYNC.md / SYNC.json 记录过的同步 tag（tag 编号全仓共享，不能只看 tag 名）。"""
    tags: list[str] = []
    history = manuscript / "SYNC.md"
    if history.is_file():
        tags += re.findall(r"^##\s+(zh-en-sync/\d+)\s*$", history.read_text(encoding="utf-8"), re.M)
    state = manuscript / "SYNC.json"
    if state.is_file():
        try:
            tag = json.loads(state.read_text(encoding="utf-8")).get("tag")
        except ValueError:
            tag = None
        if isinstance(tag, str) and tag not in tags:
            tags.append(tag)
    return sorted(set(tags), key=lambda t: int(t.rsplit("/", 1)[1]))


def ref_options(repo: Path, manuscript_prefix: str, manuscript: Path, paper_dir_name: str) -> list[dict]:
    """供“对比基准”下拉框选择的 ref：本稿同步 tag、HEAD、近期涉及稿件的提交、其他相关 tag。"""
    options: list[dict] = []
    tags = sync_tags_for(manuscript)
    present = [tag for tag in tags if resolve(repo, tag)]
    for tag in reversed(tags):
        commit = resolve(repo, tag)
        note = ""
        if commit and present and tag == present[-1]:
            note = "（最近同步点）"
        elif commit and len(present) >= 2 and tag == present[-2]:
            note = "（本轮修订前）"
        options.append({"ref": tag, "label": tag + (note if commit else "（本地不存在）"), "group": "同步点",
                        "available": bool(commit)})
    options.append({"ref": "HEAD", "label": "HEAD（最新提交）", "group": "提交", "available": True})
    log = git(repo, "log", "-n", "15", "--format=%h%x09%cs%x09%s", "--", manuscript_prefix, check=False)
    for line in log.splitlines():
        short, date, subject = (line.split("\t", 2) + ["", ""])[:3]
        options.append({"ref": short, "label": f"{short} {date} {subject[:48]}", "group": "提交", "available": True})
    for tag in git(repo, "tag", "--list", "--sort=-creatordate", check=False).splitlines():
        if tag.startswith("zh-en-sync/"):
            continue
        if paper_dir_name in tag or tag.split("/")[0] in paper_dir_name or "submit" in tag:
            options.append({"ref": tag, "label": tag, "group": "其他 tag", "available": True})
    return options


def signature_parts(paper, repo, state_dir, ext) -> list[str]:
    """钩子 doc.signature：last-round 时提交批注后，即使稿件与 HEAD 未变，也要更新默认基准及页面版本。"""
    return [repr(default_base(paper, repo, state_dir))] if paper.default_base == "last-round" else []


@dataclass
class Current:
    signature: str
    deps: list
    rendered: dict
    differ: object


class DiffCache:
    def __init__(self, pipe, codec):
        directory = pipe.state_dir / "diff-bases" / pipe.doc.id if pipe.state_dir else None
        self.bases = RenderCache(directory, codec)
        self.lock = threading.Lock()
        self.reads = OrderedDict()
        self.diffs = OrderedDict()
        self.current: Current | None = None

    def lookup(self, table, key):
        with self.lock:
            if key in table:
                table.move_to_end(key)
                return table[key]

    def put(self, table, key, value, limit):
        with self.lock:
            table[key] = value
            if len(table) > limit:
                table.popitem(last=False)

    def remember(self, pipe):
        # 只保留最新一份工作区词元，不保留渲染器、语法树或图片对象。
        sig = current_signature(pipe, pipe.deps)
        self.current = Current(sig, pipe.deps, compact(pipe.current), next(iter(pipe.current.values())).differ)


def cache_for(pipe, codec) -> DiffCache:
    if "diff-rounds" not in pipe.ext:
        pipe.ext.setdefault("diff-rounds", DiffCache(pipe, codec))
    return pipe.ext["diff-rounds"]


def current_signature(pipe, deps):
    return signature(pipe.paper, pipe.repo, "current", pipe.state_dir, pipe.doc, pipe.host, pipe.ext, deps)


def pipeline(state):
    return Pipeline(state.paper, state.repo, state.doc, False, state.state_dir, None, state.plugins, ext=state.ext)


def base(pipe, codec) -> dict:
    cache = cache_for(pipe, codec)
    if not pipe.include_supp and pipe.current:  # 只取基准（按块编辑的预览）时没有渲染工作区
        cache.remember(pipe)
    paper, repo, base_ref = pipe.paper, pipe.repo, pipe.base_ref
    commit = gitinfo.resolve(repo, base_ref) if base_ref else None
    if commit:
        base_name, base_commit, base_note = base_ref, commit, ""
    else:
        base_name, base_commit, base_note = default_base(paper, repo, pipe.state_dir)
        if base_ref:
            base_note = f"无法解析基准 {base_ref}，改用默认基准 {base_name}"
    rendered: dict = {}
    error = ""
    if base_commit:
        try:
            rendered = cache.bases.get(pipe, base_commit, render_key(pipe))
        except Exception as exc:  # noqa: BLE001 - 基准不可用时页面仍可阅读
            rendered, error = {}, f"读取基准 {base_name} 失败：{exc}"
    return {"name": base_name, "commit": base_commit, "note": base_note, "error": error, "rendered": rendered}


READ_BASE_LIMIT = 12  # 找读时版本最多渲染的候选版本数（每个约 0.3 s，结果按提交缓存）


def para_shas(rendered, para: str) -> dict[str, str]:
    return {lang: item.sha for lang, result in rendered.items() for item in result.items
            if item.type == "block" and item.id == para and item.sha}


def by_key(rendered):
    return {lang: dict(zip(item_keys(result.items), result.items)) for lang, result in rendered.items()}


def compare_para(current, historical, differ, para):
    entries = by_key(current)
    old = by_key(historical)
    langs = list(entries)
    for key in merge(*(list(entries[lang]) for lang in langs)):
        cells = {lang: entries[lang].get(key) for lang in langs}
        first = next((item for item in cells.values() if item is not None), None)
        if ((first.id if first else None) or key) != para:
            continue
        if all(item is None or item.type == "heading" for item in cells.values()):
            changed = {lang: changed_state(key, item, lang, old, bool(old), differ) for lang, item in cells.items()}
            return {"changed": changed, "diff": None}
        return block_diff(key, cells, old, bool(old), differ)
    # 原段落已删除的批注仍可查看提交时的原文，包括没有独立编号的标题。
    for items in old.values():
        for key, item in items.items():
            if (item.id or key) == para:
                return block_diff(key, {lang: None for lang in langs}, old, True, differ)
    raise HTTPException(404, "没有这个段落")


def _when(stamp: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def read_candidates(repo: Path, prefix: str, mark: dict, rounds: list[dict]) -> list[tuple[str, float | None]]:
    """可能是读时版本的提交及其时间：先用读时记下的版本，再按与读时时间的远近（前后都算：读时的未提交改动
    常在稍后才提交）试轮次快照与涉及稿件的提交。"""
    timed: list[tuple[str, float | None]] = []
    for r in rounds:
        for ref in (r.get("snapshot_sha"), r.get("commit_sha")):
            if ref:
                timed.append((ref, _when(r.get("submitted_at"))))
    at = _when(mark.get("read_at"))
    recorded = mark.get("commit_sha")
    refs = gitinfo.resolve_many(repo, [ref for ref, _ in timed] + ([recorded] if recorded else []))
    timed = [(refs[r], t) for r, t in timed if r in refs]
    log = git(repo, "log", "-n", "200", "--format=%H%x09%cI", "--", prefix, check=False)
    for line in log.splitlines():
        sha, _, stamp = line.partition("\t")
        timed.append((sha, _when(stamp)))
    if at is not None:
        timed.sort(key=lambda x: (x[1] is None, abs((x[1] or 0) - at)))
    out: list[tuple[str, float | None]] = []
    seen: set[str] = set()
    for commit, when in [(refs.get(recorded), at)] + timed:
        if commit and commit not in seen:
            seen.add(commit)
            out.append((commit, when))
    return out


def routes(app, services, codec) -> None:
    registry, cfg = services["registry"], services["cfg"]

    @app.get("/api/papers/{pid}/diff-warm")
    def warm(pid: str, doc: str | None = None) -> dict:
        """窗口空闲时发起。只渲染历史版本，不持有 PaperState 的工作区锁。"""
        pipe = pipeline(registry.state(pid, doc))
        cache = cache_for(pipe, codec)
        sig = render_key(pipe)
        rounds = [r for r in registry.store(pid).rounds() if r.get("submitted_at")]
        refs = [r.get("snapshot_sha") or r.get("commit_sha") for r in reversed(rounds[-2:])]
        commits = [default_base(pipe.paper, pipe.repo, pipe.state_dir)[1], *gitinfo.resolve_many(pipe.repo, refs).values()]
        for commit in dict.fromkeys(filter(None, commits)):
            try:
                cache.bases.get(pipe, commit, sig)
            except Exception:  # 某一轮无法渲染，不影响其余轮次
                continue
        return {}

    @app.get("/api/papers/{pid}/refs")
    def refs(pid: str) -> dict:
        paper = registry.paper(pid)
        options = []
        submitted = [r for r in registry.store(pid).rounds() if r.get("submitted_at")]
        for r in reversed(submitted[-6:]):
            ref = r.get("snapshot_sha") or r.get("commit_sha")
            if ref and gitinfo.resolve(cfg.repo, ref):
                what = "快照" if r.get("snapshot_sha") else "HEAD"
                options.append({"ref": ref, "label": f"第 {r['round']} 轮提交时（{what} {ref[:7]}）",
                                "group": "批注轮次", "available": True})
        return {"options": options + ref_options(cfg.repo, manuscript_prefix(paper, cfg.repo),
                                                         paper.manuscript, paper.name)}

    @app.get("/api/papers/{pid}/para-diff")
    def para_diff(pid: str, para: str, base: str, doc: str | None = None) -> dict:
        """某段相对某个提交/同步点的行内对比（批注“改前与改后”）。base 不会触发整页返回，只回这一段。"""
        if len(base) > 200 or base.startswith("-") or len(para) > 200:
            raise HTTPException(400, "参数不合法")
        state = registry.state(pid, doc)
        commit = gitinfo.resolve(cfg.repo, base)
        if not commit:
            raise HTTPException(404, f"无法解析 {base}")
        pipe = pipeline(state)
        cache = cache_for(pipe, codec)
        with state.lock:
            try:
                if cache.current is None or cache.current.signature != current_signature(pipe, cache.current.deps):
                    pipe.render_current()
                    cache.remember(pipe)
                current = cache.current
            except Exception as exc:
                raise HTTPException(422, f"解析 {state.paper.name}/{state.doc_id} 失败：{type(exc).__name__}: {exc}") from None
        key = (current.signature, commit, para)
        result = cache.lookup(cache.diffs, key)
        note = ""
        if result is None:
            try:
                historical = cache.bases.get(pipe, commit, render_key(pipe))
            except Exception as exc:
                historical, note = {}, f"读取基准 {base} 失败：{exc}"
            result = compare_para(current.rendered, historical, current.differ, para)
            if not note:
                cache.put(cache.diffs, key, result, 128)
        return {"base": base, "para": para, **result, "base_note": note}

    @app.get("/api/papers/{pid}/read-base")
    def read_base(pid: str, para: str, doc: str | None = None) -> dict:
        """“读后有改动”：找该段标为已读时的版本（段落指纹与已读记录一致的提交或快照），交给 para-diff 做对比。"""
        if len(para) > 200:
            raise HTTPException(400, "参数不合法")
        state = registry.state(pid, doc)
        paper = registry.paper(pid)
        store = registry.store(pid)
        mark = store.reads(state.doc_id).get(para)
        if not mark:
            raise HTTPException(404, "这一段没有已读记录")
        pipe = pipeline(state)
        cache = cache_for(pipe, codec)
        sig = render_key(pipe)
        rounds = store.rounds()
        history = tuple((r.get("submitted_at"), r.get("snapshot_sha"), r.get("commit_sha")) for r in rounds)
        key = (para, tuple(sorted((k, json.dumps(v, sort_keys=True)) for k, v in mark.items())), gitinfo.resolve(cfg.repo, "HEAD"), history, sig)
        result = cache.lookup(cache.reads, key)
        if result is None:
            result = find_read_base(pipe, cache, sig, paper, para, mark, rounds)
            cache.put(cache.reads, key, result, 512)
        return result

    def find_read_base(pipe, cache, sig, paper, para, mark, rounds):
        want = mark.get("shas") or {}

        def matches(commit):
            try:
                got = para_shas(cache.bases.get(pipe, commit, sig), para)
            except Exception:  # 某个旧版本读不出时试下一个
                return False
            return want and all(got.get(lang) == sha for lang, sha in want.items())

        recorded = gitinfo.resolve(cfg.repo, mark.get("commit_sha"))
        if recorded and matches(recorded):
            return {"base": recorded, "para": para, "read_at": mark.get("read_at"), "exact": True}
        candidates = read_candidates(cfg.repo, manuscript_prefix(paper, cfg.repo), mark, rounds)
        for commit, _ in candidates[:READ_BASE_LIMIT]:
            if commit != recorded and want and matches(commit):
                return {"base": commit, "para": para, "read_at": mark.get("read_at"), "exact": True}
        # 读时的稿件没有提交过（当时有未提交改动，旧记录也没记版本）：退而用读时之前最近的一版，并明确说明。
        at = _when(mark.get("read_at"))
        before = [(c, t) for c, t in candidates if t is not None and at is not None and t <= at + 1]
        if before:
            commit, when = max(before, key=lambda x: x[1])
            return {"base": commit, "para": para, "read_at": mark.get("read_at"), "exact": False,
                    "base_time": datetime.fromtimestamp(when, timezone.utc).isoformat(timespec="seconds")}
        raise HTTPException(404, "找不到标为已读时的版本：当时的稿件未提交、也不在任何轮次快照里。"
                                 "可以重新标为已读（今后会同时记下版本），或在设置里选对比基准查看改动")


def _setup(ctx: PluginContext) -> None:
    codec = ctx.service("render-latex", "diff_tokens")
    ctx.add_hook("doc.base", lambda pipe: base(pipe, codec))
    ctx.add_hook("doc.signature", signature_parts)
    ctx.add_routes(lambda app, services: routes(app, services, codec))


DIFF_ROUNDS = Plugin(
    name="diff-rounds", display_name="轮次对比", category="批注与协作轮次", version="1", summary="对比基准与本轮修改：逐段新增/修改/删除标记、行内 diff、基准选择",
    setup=_setup, requires=("source-latex", "render-latex"),
    capabilities=("read:git 历史中的稿件（经核心的 git 读取）", "write:状态目录中的基准对比缓存"),
)
