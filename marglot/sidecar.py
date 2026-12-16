"""按对象与版本隔离的插件 JSON 状态。每个调用者提供自己声明的固定数据库路径。"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator


class VersionedRecords:
    """小型旁路记录。跨进程串行读改写，异常回滚，读列表不创建数据库。"""

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def edit(self, key: str, version: str) -> Iterator[dict]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS records (key TEXT, version TEXT, body TEXT, PRIMARY KEY(key,version))")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM records WHERE key=? AND version=?", (key, version)).fetchone()
            item = json.loads(row[0]) if row else {}
            yield item
            body = json.dumps(item, ensure_ascii=False, allow_nan=False)
            if not row or body != row[0]:
                db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (key, version, body))

    def all(self, key: str | None = None) -> Iterator[tuple[str, str, dict]]:
        if not self.path.is_file():
            return
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for name, version, body in db.execute("SELECT key,version,body FROM records WHERE ? IS NULL OR key=?", (key, key)):
                yield name, version, json.loads(body)
