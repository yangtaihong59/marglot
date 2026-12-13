"""稿件文件来源（核心）：工作区或某个 Git 提交，按稿件根目录的 POSIX 相对路径读取，只读。

文档源插件经 ``doc.source(pipe, provider, lang)`` 拿到其中之一；对比基准插件用 ``GitProvider``
读取历史版本。git 经 ``marglot.tools`` 以属主 core 执行（参数列表、不经 shell）。
"""

from __future__ import annotations

from io import BytesIO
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
    """读取某个提交中的稿件文件（git ls-tree / cat-file / show；参数列表调用，不经 shell）。"""

    def __init__(self, repo: Path, commit: str, prefix: str, *, prefetch: tuple[str, ...] = ()):
        self.repo = repo
        self.commit = commit
        self.prefix = prefix.rstrip("/") + "/" if prefix else ""
        self.label = commit
        self.cache: dict[str, str] = {}
        out = tools.run("core", ["git", "-C", str(repo), "ls-tree", "-rz", "-l" if prefetch else "--name-only",
                                 commit, "--", self.prefix or "."], check=True, timeout=120).stdout
        self.files = set()
        batch = []
        remaining = 4 * 1024 * 1024
        for line in out.rstrip("\0").split("\0"):
            if not line:
                continue
            info, _, path = line.partition("\t") if prefetch else ("", "", line)
            rel = path.removeprefix(self.prefix)
            self.files.add(rel)
            if prefetch and rel.endswith(prefetch) and len(batch) < 256:
                _, kind, oid, size = info.split()
                if kind == "blob" and int(size) <= remaining:
                    batch.append((rel, oid, int(size)))
                    remaining -= int(size)
        if batch:
            self._prefetch(batch)

    def _prefetch(self, batch: list[tuple[str, str, int]]) -> None:
        """按对象号批读小文件。未预取的文件（含无法解码的非正文文件）仍走按需读取。"""
        proc = tools.run("core", ["git", "-C", str(self.repo), "cat-file", "--batch"], text=False,
                         input_data="".join(oid + "\n" for _, oid, _ in batch).encode(), timeout=120)
        stream = BytesIO(proc.stdout)
        for rel, oid, size in batch:
            if stream.readline() != f"{oid} blob {size}\n".encode():
                break
            content = stream.read(size)
            if stream.read(1) != b"\n":
                break
            try:
                # 与 subprocess 的 text=True 相同，统一换行符。
                self.cache[rel] = content.decode().replace("\r\n", "\n").replace("\r", "\n")
            except UnicodeDecodeError:
                continue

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
