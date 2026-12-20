"""用临时 Git 仓库与只供测试写入的批注库验证自动审阅基准。"""

from __future__ import annotations

import sqlite3
import subprocess

import pytest

from marglot import document
from marglot.config import PaperConfig
from marglot.ext import diff_rounds
from marglot.ext.latex.pipeline import Rendered
from marglot.model import Item


@pytest.fixture
def review(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q")
    commits = []
    for n in range(1, 4):
        git("-c", "user.name=Review Test", "-c", "user.email=review@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", f"sync {n}")
        commits.append(git("rev-parse", "HEAD"))
        git("tag", f"zh-en-sync/{n}")
    paper_dir = repo / "test-paper"
    manuscript = paper_dir / "manuscript-ieee"
    manuscript.mkdir(parents=True)
    (manuscript / "SYNC.md").write_text("\n".join(f"## zh-en-sync/{n}" for n in range(1, 4)))
    paper = PaperConfig("test", paper_dir, manuscript, default_base="last-round")
    return paper, repo, commits


def write_rounds(paper, rows, state_dir=None):
    path = (state_dir or paper.state_dir()) / "annotations.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE rounds (paper TEXT, round INTEGER, submitted_at TEXT, "
                     "sync_tag TEXT, commit_sha TEXT)")
        conn.executemany("INSERT INTO rounds VALUES (?, ?, ?, ?, ?)", rows)
    return path


def test_latest_submitted_round_uses_its_commit_not_stale_tag_read_only(review):
    """回归（“和上一轮对比”差异点不对）：同步 tag 停在多轮之前，
    基准必须取该轮提交时的稿件（commit_sha），不能取 tag。"""
    paper, repo, commits = review
    path = write_rounds(paper, [
        (paper.name, 1, "2026-11-08", "zh-en-sync/2", commits[1]),
        (paper.name, 2, "2026-11-09", "zh-en-sync/1", commits[2]),
        (paper.name, 3, None, "zh-en-sync/3", commits[2]),
        ("other-paper", 99, "2026-11-10", "zh-en-sync/3", commits[2]),
    ])
    before = path.read_bytes()
    assert diff_rounds.default_base(paper, repo) == (commits[2], commits[2], "")
    assert path.read_bytes() == before


def test_snapshot_preferred_over_commit_and_tag(review):
    paper, repo, commits = review
    path = (paper.state_dir()) / "annotations.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE rounds (paper TEXT, round INTEGER, submitted_at TEXT, "
                     "sync_tag TEXT, commit_sha TEXT, snapshot_sha TEXT)")
        conn.execute("INSERT INTO rounds VALUES (?, 1, '2026-11-09', 'zh-en-sync/1', ?, ?)",
                     (paper.name, commits[2], commits[1]))
    assert diff_rounds.default_base(paper, repo) == (commits[1], commits[1], "")


def test_missing_commit_uses_round_tag(review):
    paper, repo, commits = review
    write_rounds(paper, [(paper.name, 1, "2026-11-09", "zh-en-sync/1", "0" * 40)])
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert (ref, commit) == ("zh-en-sync/1", commits[0])
    assert "commit_sha" in note and "zh-en-sync/1" in note


@pytest.mark.parametrize("submitted_at", [None, ""])
def test_no_submitted_round_uses_previous_sync_tag(review, submitted_at):
    paper, repo, commits = review
    write_rounds(paper, [(paper.name, 1, submitted_at, "zh-en-sync/1", commits[0])])
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert (ref, commit) == ("zh-en-sync/2", commits[1])
    assert "无已提交轮次" in note and "退回自动规则" in note


@pytest.mark.parametrize("tag,sha", [("zh-en-sync/99", "0" * 40), (None, None)])
def test_unavailable_tag_and_commit_use_old_rule(review, tag, sha):
    paper, repo, commits = review
    write_rounds(paper, [(paper.name, 1, "2026-11-09", tag, sha)])
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert (ref, commit) == ("zh-en-sync/2", commits[1])
    assert "commit_sha" in note and "退回自动规则" in note


def test_missing_database_is_not_created(review):
    paper, repo, commits = review
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert (ref, commit) == ("zh-en-sync/2", commits[1])
    assert "批注库不存在" in note
    assert not paper.state_dir().exists()


def test_unreadable_database_uses_old_rule(review):
    paper, repo, commits = review
    path = paper.state_dir() / "annotations.sqlite"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"invalid sqlite database")
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert (ref, commit) == ("zh-en-sync/2", commits[1])
    assert "读取批注库失败" in note
    assert path.read_bytes() == b"invalid sqlite database"


def test_state_override_and_submission_invalidate_cached_default(review, tmp_path, monkeypatch):
    paper, repo, commits = review
    write_rounds(paper, [(paper.name, 1, "2026-11-08", "zh-en-sync/3", commits[2])])
    state_dir = tmp_path / "isolated-state"
    path = write_rounds(paper, [(paper.name, 1, "2026-11-08", "zh-en-sync/1", commits[0])], state_dir)
    calls = []

    def build(paper, repo, base_ref, include_supp, state_dir, doc=None, plugins=None, ext=None):
        base = diff_rounds.default_base(paper, repo, state_dir)
        calls.append(base)
        return document.Built({"base": base}, "", 0, {})

    monkeypatch.setattr(document, "build", build)
    state = document.PaperState(paper, repo, state_dir)
    first = state.get()
    assert first.doc["base"] == (commits[0], commits[0], "")
    assert state.get() is first
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO rounds VALUES (?, 2, ?, ?, ?)",
                     (paper.name, "2026-11-09", "zh-en-sync/2", commits[1]))
    assert state.current_signature() != first.signature
    second = state.get()
    assert second.doc["base"] == (commits[1], commits[1], "")
    assert second.signature != first.signature
    assert len(calls) == 2


@pytest.mark.parametrize("configured,expected", [(None, "zh-en-sync/2"), ("zh-en-sync/1", "zh-en-sync/1")])
def test_existing_default_modes_are_unchanged(review, configured, expected):
    paper, repo, commits = review
    paper.default_base = configured
    ref, commit, note = diff_rounds.default_base(paper, repo)
    assert ref == expected and commit == commits[int(expected.rsplit("/", 1)[1]) - 1]
    assert note == ""


def test_snapshot_records_worktree_without_touching_index(tmp_path):
    """提交轮次时的稿件快照：干净时就是 HEAD；有未提交改动时记下工作区内容，用 ref 保住，不动 .git/index。"""
    from marglot import gitinfo

    repo = tmp_path / "repo"
    (repo / "paper" / "ms").mkdir(parents=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q")
    (repo / "paper" / "ms" / "a.tex").write_text("v1\n")
    (repo / "other.txt").write_text("x\n")
    git("add", "-A")
    git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "c1")
    head = git("rev-parse", "HEAD")
    assert gitinfo.snapshot(repo, "paper/ms", "refs/paper-review/t/round-1", "snap") == head
    (repo / "paper" / "ms" / "a.tex").write_text("v2\n")
    (repo / "paper" / "ms" / "new.tex").write_text("new\n")
    (repo / "other.txt").write_text("changed outside\n")
    index_before = (repo / ".git" / "index").read_bytes()
    snap = gitinfo.snapshot(repo, "paper/ms", "refs/paper-review/t/round-2", "snap")
    assert snap and snap != head
    assert git("show", f"{snap}:paper/ms/a.tex") == "v2"
    assert git("show", f"{snap}:paper/ms/new.tex") == "new"
    assert git("show", f"{snap}:other.txt") == "x"  # 稿件目录之外按 HEAD
    assert git("rev-parse", "refs/paper-review/t/round-2") == snap
    assert (repo / ".git" / "index").read_bytes() == index_before
    assert git("rev-parse", "HEAD") == head


def _entry(pid: str, text: str) -> Item:
    from types import SimpleNamespace

    toks = [(ch, ch) for ch in text]
    return Item(type="block", id=pid, file="sections/x.tex", line=1, sha="s", html=text, tokens=toks,
                source=SimpleNamespace(env=[]), native={"render": SimpleNamespace(flags=set()), "nodes": []})


def test_paragraph_deleted_in_one_language_is_marked():
    """回归：中文删掉、英文还在的段（尚未同步）原先不标改动，属于漏报。"""
    base = {"zh": {"b:ana-05": _entry("ana-05", "冲击响应")}, "en": {"b:ana-05": _entry("ana-05", "Shock")}}
    row = document.block_row("b:ana-05", {"zh": None, "en": _entry("ana-05", "Shock")}, base, True, {}, Rendered)
    assert row["changed"] == {"zh": "deleted", "en": None}
    assert row["diff"]["zh"] == '<del class="d">冲击响应</del>' and "en" not in row["diff"]
    # 两侧都没有基准（新段）或基准也没有该语言时不误标删除
    row = document.block_row("b:new", {"zh": None, "en": _entry("new", "x")}, {"zh": {}, "en": {}}, True, {}, Rendered)
    assert row["changed"] == {"zh": None, "en": "added"}
