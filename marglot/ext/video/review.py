"""每篇论文的独立视频版本、批注与对话日志。"""
from __future__ import annotations

import base64
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from ...objects import reference
from . import media


def now():
    return datetime.now(timezone.utc).isoformat()


def message(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 10000:
        raise ValueError("请填写 1–10000 字的内容")
    return value.strip()


def number(value, maximum=86400):
    if type(value) not in (float, int) or not 0 <= value <= maximum or not math.isfinite(value):
        raise ValueError("时间或标记坐标越界")
    return value


def annotation(data):
    start = number(data.get("start"))
    end = data.get("end")
    if end is not None and number(end) <= start:
        raise ValueError("结束秒数应大于开始秒数")
    marks = data.get("marks", [])
    if not isinstance(marks, list) or len(marks) > 50:
        raise ValueError("每帧最多 50 个标记")
    clean = []
    for mark in marks:
        if not isinstance(mark, dict) or mark.get("kind") not in ("rect", "arrow"):
            raise ValueError("只允许矩形或箭头")
        clean.append(dict(kind=mark["kind"], **{k: number(mark.get(k), 1) for k in "xyuv"}))
    frame = data.get("frame")
    if frame is not None:
        prefix = "data:image/jpeg;base64,"
        if not isinstance(frame, str) or not frame.startswith(prefix) or len(frame) > 2_000_000:
            raise ValueError("截图须为 JPEG 且编码后不超过 2 MB")
        try:
            frame = base64.b64decode(frame[len(prefix):], validate=True)
        except ValueError:
            raise ValueError("截图编码无效") from None
        if not frame.startswith(b"\xff\xd8\xff") or not frame.endswith(b"\xff\xd9"):
            raise ValueError("截图格式无效")
    return dict(id=uuid4().hex, start=start, end=end, text=message(data.get("text")), marks=clean,
                created=now(), status="open", history=[], frame=frame is not None), frame


class Review:
    def __init__(self, root: Path, state: Path):
        self.root = root
        directory = state / "video"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = directory / "reviews.sqlite"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta(schema TEXT PRIMARY KEY);
                INSERT OR IGNORE INTO meta VALUES ('marglot.video-review.reviews.v1');
                CREATE TABLE IF NOT EXISTS versions(
                    id TEXT PRIMARY KEY, path TEXT, stamp TEXT, size INTEGER, modified REAL
                );
                CREATE TABLE IF NOT EXISTS notes(
                    id TEXT PRIMARY KEY, version TEXT, body TEXT, frame BLOB
                );
                CREATE INDEX IF NOT EXISTS by_version ON notes(version);
            """)

    def connect(self):
        db = sqlite3.connect(self.db)
        db.row_factory = sqlite3.Row
        return closing(db)

    def versions(self, add: str | None = None):
        with self.connect() as db:
            old = {row["id"]: dict(row) for row in db.execute("SELECT * FROM versions ORDER BY modified")}
            known = {row["path"]: row for row in old.values()}
            paths = set(media.discover(self.root)) | known.keys()
            if add is not None:
                media.validate(add)
                paths.add(add)
            live = {}
            for path in sorted(paths):
                try:
                    file, row = media.inspect(self.root, path, known.get(path))
                    file.close()
                except (OSError, ValueError):
                    if add == path:
                        raise ValueError("无法读取这个 MP4，请核对目录、文件格式与权限") from None
                    continue
                live[row["id"]] = row
            with db:
                db.executemany("INSERT OR REPLACE INTO versions VALUES(:id,:path,:stamp,:size,:modified)",
                               [r for i, r in live.items() if old.get(i) != r])
            versions = [dict(id=i, path=r["path"], size=r["size"], modified=r["modified"], available=i in live)
                        for i, r in (old | live).items()]
            versions.sort(key=lambda r: (r["available"], r["modified"]), reverse=True)
            return {"versions": versions, "added": next((v["id"] for v in versions if v["path"] == add), None)}

    def version(self, version):
        with self.connect() as db:
            row = db.execute("SELECT * FROM versions WHERE id=?", (version,)).fetchone()
            if not row:
                raise KeyError("没有这个视频版本")
            return dict(row)

    def open(self, version):
        row = self.version(version)
        try:
            file, current = media.inspect(self.root, row["path"], row)
        except (OSError, ValueError):
            raise ValueError("原视频已移走或不可读，请刷新版本列表") from None
        if current["id"] != version:
            file.close()
            raise ValueError("视频已被覆盖，请刷新版本列表")
        return file, current

    def notes(self, version):
        self.version(version)
        with self.connect() as db:
            items = [json.loads(r[0]) for r in db.execute("SELECT body FROM notes WHERE version=?", (version,))]
        return sorted(items, key=lambda n: (n["start"], n["created"]))

    def create(self, version, data):
        note, frame = annotation(data)
        file, _ = self.open(version)
        file.close()
        with self.connect() as db, db:
            db.execute("INSERT INTO notes VALUES(?,?,?,?)", (note["id"], version, json.dumps(note), frame))
        return note

    def frame(self, version, note):
        with self.connect() as db:
            row = db.execute("SELECT frame FROM notes WHERE version=? AND id=?", (version, note)).fetchone()
            if not row or not row[0]:
                raise KeyError("没有这张截图")
            return row[0]

    def respond(self, version, note, data, author="user"):
        action = data.get("action")
        text = data.get("text", "")
        if text or action == "reply":
            text = message(text)
        else:
            text = ""
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM notes WHERE version=? AND id=?", (version, note)).fetchone()
            if not row:
                raise KeyError("此版没有这条批注")
            item = json.loads(row[0])
            from ...activity import guard
            guard(item["history"])
            status = item["status"]
            if action == "reopen" and status == "closed":
                status = item["history"][-1]["previous"]
            elif action == "accept" and status != "closed":
                status = "closed"
            elif action == "reply" and status != "closed":
                status = "replied" if author == "agent" else "open"
            elif action == "revise" and status == "replied":
                status = "open"
            else:
                raise ValueError("当前状态不能执行此操作，请刷新批注")
            item["history"].append(dict(action=action, author=author, text=text, created=now(),
                                        previous=item["status"]))
            item["status"] = status
            db.execute("UPDATE notes SET body=? WHERE id=?", (json.dumps(item), note))
            return item

    @staticmethod
    def scan_notes(registry, pid):
        """只查已登记的版本和记录，不运行发现流程，不加载帧 BLOB。"""
        path = registry.state_dir(pid) / "video" / "reviews.sqlite"
        if not path.is_file():
            return
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for version, body in db.execute("SELECT version, body FROM notes ORDER BY rowid"):
                note = json.loads(body)
                status = note["status"]
                actions = ["reopen"] if status == "closed" else ["reply", "close"]
                if status == "replied":
                    actions.append("revise")
                location = {k: note.get(k) for k in ("start", "end", "marks", "frame")}
                tasks = [dict(item=note["id"], kind="reply", text=note["text"], status="pending")] if status == "open" else []
                ref = reference("video", dict(paper=pid), dict(note=note["id"]), version)
                yield dict(id=note["id"], ref=ref, target={"version": version}, location=location, text=note["text"],
                           history=note["history"], actions=actions, status=status, closed=status == "closed",
                           pending=bool(tasks), tasks=tasks)
