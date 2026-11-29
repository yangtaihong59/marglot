"""Git 只读查询（参数列表调用，不经 shell）。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


def git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} 失败")
    return result.stdout.strip() if result.returncode == 0 else ""


def resolve(repo: Path, ref: str) -> str | None:
    if not ref or ref.startswith("-") or re.search(r"\s", ref):
        return None
    out = git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}", check=False)
    return out or None


def head(repo: Path) -> dict:
    line = git(repo, "log", "-1", "--format=%H%x09%h%x09%cI%x09%s", check=False)
    parts = line.split("\t", 3) if line else ["", "", "", ""]
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    return {"commit": parts[0], "short": parts[1], "date": parts[2], "subject": parts[3] if len(parts) > 3 else "",
            "branch": branch}


def snapshot(repo: Path, prefix: str, ref: str, message: str) -> str | None:
    """把稿件目录此刻的工作区内容（含未提交改动）记成一个提交，返回其 sha。

    审阅页面渲染的是工作区，“上一轮对比”要以用户提交批注时看到的稿件为基准，不能只用 HEAD
    （HEAD 常是工具提交，稿件可能还有未提交改动）。稿件目录干净时直接返回 HEAD；否则用临时
    索引（不碰仓库的 .git/index 与 index.lock）把 prefix 下的工作区写成树，以 HEAD 为父建提交，
    并用 ref（如 refs/paper-review/<论文>/round-<n>）指住以免被 gc。失败返回 None。
    """
    head_sha = resolve(repo, "HEAD")
    if not head_sha:
        return None
    # GIT_OPTIONAL_LOCKS=0：status 不顺手刷新 .git/index（不和正在改稿、提交的进程抢 index.lock）。
    result = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all", "--", prefix],
                            capture_output=True, text=True, timeout=60, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    if result.returncode:
        return None
    if not result.stdout.strip():
        return head_sha
    fd, index = tempfile.mkstemp(prefix="paper-review-index-")
    os.close(fd)
    os.unlink(index)  # read-tree 要自己建索引文件
    env = {**os.environ, "GIT_INDEX_FILE": index, "GIT_AUTHOR_NAME": "paper-review", "GIT_COMMITTER_NAME": "paper-review",
           "GIT_AUTHOR_EMAIL": "paper-review@localhost", "GIT_COMMITTER_EMAIL": "paper-review@localhost"}

    def run(*args: str) -> str:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120, env=env)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} 失败")
        return result.stdout.strip()

    try:
        run("read-tree", head_sha)
        run("add", "-A", "--", prefix)
        tree = run("write-tree")
        commit = run("commit-tree", tree, "-p", head_sha, "-m", message)
        run("update-ref", ref, commit)
        return commit
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    finally:
        for path in (index, index + ".lock"):
            try:
                os.unlink(path)
            except OSError:
                pass


def dirty(repo: Path, prefix: str, zh_root: str = "zh") -> dict:
    """稿件目录下未提交的改动：按中文目录（默认 zh/）与其余（英文、共享）分开计数。"""
    out = git(repo, "status", "--porcelain", "--untracked-files=no", "--", prefix, check=False)
    zh, en = [], []
    for line in out.splitlines():
        path = line[3:].strip()
        rel = path[len(prefix) :].lstrip("/") if path.startswith(prefix) else path
        (zh if rel.startswith(zh_root.rstrip("/") + "/") else en).append(rel)
    return {"zh": zh, "en": en}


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
