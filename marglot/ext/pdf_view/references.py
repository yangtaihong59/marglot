"""按论文与文献键只读查找原件。窗口状态不保存路径，发送文件前再解析一次。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import HTTPException

from ...config import PaperConfig

BIB_KEY = re.compile(r"[\w:+-][\w.:+@-]{0,199}")


def _local(root: Path, path: Path, suffix: str) -> Path | None:
    try:
        resolved = path.resolve(strict=True)
        if resolved.is_relative_to(root) and resolved.suffix.lower() == suffix and resolved.is_file():
            return resolved
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _entries(root: Path):
    directory = root / "materials" / "references"
    path = _local(root, directory / "manifest.json", ".json")
    if path is None:
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    entries = data.get("entries") if isinstance(data, dict) else data
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        names = [item.get(k) for k in ("key", "manuscript_key", "alias")]
        yield [n for group in names for n in (group if isinstance(group, list) else [group])
               if isinstance(n, str) and BIB_KEY.fullmatch(n) and ".." not in n], item.get("local_file")


def _manifest(root: Path, key: str) -> Path | None:
    for names, name in _entries(root):
        if key in names:
            if isinstance(name, str) and not Path(name).is_absolute():
                return _local(root, root / "materials" / "references" / name, ".pdf")
            break
    return


def registered_keys(paper: PaperConfig, providers):
    """仅枚举公开清单、约定文献目录和提供者声明。实际原件另用 lookup 核对。"""
    root = paper.dir.resolve()
    for names, _ in _entries(root):
        yield from names
    directory = root / "paper-session" / "evidence" / "pdfs"
    try:
        if directory.resolve(strict=True) == directory and directory.is_dir():
            for path in sorted(directory.glob("*.pdf")):
                if BIB_KEY.fullmatch(path.stem) and ".." not in path.stem:
                    yield path.stem
    except (OSError, RuntimeError):
        pass
    for _, provider in providers:
        try:
            for key in provider(paper):
                if isinstance(key, str) and BIB_KEY.fullmatch(key) and ".." not in key:
                    yield key
        except Exception:
            continue


def reference_pdf(registry, pid: str, key: str) -> Path | None:
    """清单、约定的本地文献目录、可选插件登记的来源。仅接受论文内的 PDF。"""
    return lookup(registry.paper(pid), key, registry.plugins.hooks("doc.reference_pdf"))


def lookup(paper: PaperConfig, key: str, providers) -> Path | None:
    """HTTP 与命令行共用安全的本地查找边界。"""
    if not isinstance(paper, PaperConfig):
        raise HTTPException(404, "文献仅适用于论文")
    if not BIB_KEY.fullmatch(key) or ".." in key:
        raise HTTPException(400, "文献键不合法")
    root = paper.dir.resolve()
    path = _manifest(root, key)
    if path:
        return path
    directory = root / "paper-session" / "evidence" / "pdfs"
    path = _local(directory, directory / f"{key}.pdf", ".pdf")
    if path:
        return path
    for provider in providers:
        for rel in provider(paper, key):
            if isinstance(rel, str) and not Path(rel).is_absolute():
                path = _local(root, root / rel, ".pdf")
                if path:
                    return path
    return None
