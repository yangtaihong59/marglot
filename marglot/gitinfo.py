"""Git 只读查询（参数列表调用，不经 shell）。"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from . import tools


def git(repo: Path, *args: str, check: bool = True) -> str:
    result = tools.run("core", ["git", "-C", str(repo), *args], timeout=60)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} 失败")
    return result.stdout.strip() if result.returncode == 0 else ""


def blob_sha256(repo: Path, commit: str, path: str) -> str | None:
    """从固定版本读取脚本原始字节，保留行尾和空白，不切换工作树。"""
    result = tools.run("core", ["git", "-C", str(repo), "cat-file", "blob", f"{commit}:{path}"],
                       timeout=60, text=False)
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None


def resolve(repo: Path, ref: str) -> str | None:
    if not ref or ref.startswith("-") or re.search(r"\s", ref):
        return None
    out = git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}", check=False)
    return out or None


def resolve_many(repo: Path, refs: list[str]) -> dict[str, str]:
    """一次解析所有候选，以输入顺序配对；缺失、歧义和非提交均忽略。"""
    names = list(dict.fromkeys(r for r in refs if r and not r.startswith("-") and not re.search(r"[\s\x00]", r)))
    if not names:
        return {}
    result = tools.run("core", ["git", "-C", str(repo), "cat-file", "--batch-check=%(objectname) %(objecttype)"],
                       input_data="".join(r + "^{commit}\n" for r in names), timeout=60)
    return {ref: line.split()[0] for ref, line in zip(names, result.stdout.splitlines()) if line.endswith(" commit")}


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
    result = tools.run("core", ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all", "--", prefix],
                       timeout=60, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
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
        result = tools.run("core", ["git", "-C", str(repo), *args], timeout=120, env=env)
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
    except (RuntimeError, OSError, tools.SubprocessError):
        return None
    finally:
        for path in (index, index + ".lock"):
            try:
                os.unlink(path)
            except OSError:
                pass


def read_snapshot(repo: Path, prefix: str, refdir: str) -> str | None:
    """标为已读时的稿件版本：稿件目录干净时为 HEAD；有未提交改动时把工作区记成快照提交（同 snapshot），
    按树去重——同样内容的工作区只留一个提交，指在 <refdir>/<树前 12 位> 上以免被 gc。失败返回 None。"""
    pending = f"{refdir}/pending"
    commit = snapshot(repo, prefix, pending, "paper-review: 标为已读时的稿件快照")
    if not commit or commit == resolve(repo, "HEAD"):
        return commit
    tree = git(repo, "rev-parse", commit + "^{tree}", check=False)
    ref = f"{refdir}/{tree[:12]}"
    existing = resolve(repo, ref)
    if existing:
        commit = existing
    else:
        git(repo, "update-ref", ref, commit, check=False)
    git(repo, "update-ref", "-d", pending, check=False)
    return commit


def dirty_by_lang(repo: Path, prefix: str, roots: dict[str, str]) -> dict:
    """含任意语言的稿件：按各语言目录（roots：语言 → 相对稿件根的目录）分开计数，目录之外的归入 shared。"""
    out = git(repo, "status", "--porcelain", "--untracked-files=no", "--", prefix, check=False)
    result: dict[str, list] = {lang: [] for lang in roots}
    result["shared"] = []
    for line in out.splitlines():
        path = line[3:].strip()
        rel = path[len(prefix) :].lstrip("/") if path.startswith(prefix) else path
        for lang, root in roots.items():
            if root and rel.startswith(root.rstrip("/") + "/"):
                result[lang].append(rel)
                break
        else:
            result["shared"].append(rel)
    return result
