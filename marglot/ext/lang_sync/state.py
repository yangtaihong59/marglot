"""SYNC.json 的版本识别：v1（zh-en-sync 的旧格式）与 v2（paper.lang_sync.v2，lang-sync）。"""

from __future__ import annotations

import json
from pathlib import Path

V2 = "paper.lang_sync.v2"


def sync_file(doc) -> Path:
    return doc.root / "SYNC.json"


def version(doc) -> int | None:
    """2：v2 文件；1：存在但不是 v2（含无法解析的文件，需要迁移或修复）；None：没有 SYNC.json。"""
    path = sync_file(doc)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 1
    return 2 if isinstance(data, dict) and data.get("schema") == V2 else 1


def owned(doc) -> bool:
    """这篇文档归 lang-sync：参与同步，且 SYNC.json 是 v2，或尚无 SYNC.json 而语言不少于两种。"""
    if not doc.sync:
        return False
    found = version(doc)
    return found == 2 or (found is None and len(doc.langs()) >= 2)
