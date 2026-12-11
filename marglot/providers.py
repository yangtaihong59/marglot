"""稿件文件来源（核心）：工作区或某个 Git 提交，按稿件根目录的 POSIX 相对路径读取，只读。

文档源插件经 ``doc.source(pipe, provider, lang)`` 拿到其中之一；对比基准插件用 ``GitProvider``
读取历史版本。git 经 ``marglot.tools`` 以属主 core 执行（参数列表、不经 shell）。
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from . import tools


class PathEscape(ValueError):
    """相对路径越出稿件根目录。"""




class FileProvider:
    """以稿件根目录（manuscript-ieee/）为基准读取文件，路径为 POSIX 相对路径。"""

    label = "worktree"

    def exists(self, rel: str) -> bool:  # pragma: no cover - 接口
        raise NotImplementedError

    def read(self, rel: str) -> str:  # pragma: no cover - 接口
        raise NotImplementedError

    def mtime(self, rel: str) -> float | None:
        return None


class WorktreeProvider(FileProvider):
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.reads: set[Path] = set()  # 读过的文件（渲染缓存按它们的 stat 判断失效）

    def _path(self, rel: str) -> Path:
        path = (self.root / rel).resolve()
        if not path.is_relative_to(self.root):
            raise PathEscape(f"路径越界：{rel}")
        return path

    def exists(self, rel: str) -> bool:
        try:
            return self._path(rel).is_file()
        except PathEscape:
            return False

    def read(self, rel: str) -> str:
        path = self._path(rel)
        self.reads.add(path)
        return path.read_text(encoding="utf-8")

    def mtime(self, rel: str) -> float | None:
        try:
            return self._path(rel).stat().st_mtime
        except (OSError, PathEscape):
            return None


class GitProvider(FileProvider):
    """读取某个提交中的稿件文件（git ls-tree / git show；参数列表调用，不经 shell）。"""

    def __init__(self, repo: Path, commit: str, prefix: str):
        self.repo = repo
        self.commit = commit
        self.prefix = prefix.rstrip("/") + "/" if prefix else ""
        self.label = commit
        out = tools.run("core", ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", commit, "--", self.prefix or "."],
                        check=True, timeout=120).stdout
        self.files = {line.removeprefix(self.prefix) for line in out.splitlines() if line}
        self.cache: dict[str, str] = {}

    def exists(self, rel: str) -> bool:
        return str(PurePosixPath(rel)) in self.files

    def read(self, rel: str) -> str:
        rel = str(PurePosixPath(rel))
        if rel not in self.cache:
            if rel not in self.files:
                raise FileNotFoundError(rel)
            self.cache[rel] = tools.run("core", ["git", "-C", str(self.repo), "show", f"{self.commit}:{self.prefix}{rel}"],
                                        check=True, timeout=120).stdout
        return self.cache[rel]
