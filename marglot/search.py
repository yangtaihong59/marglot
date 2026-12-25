"""可重建的本地搜索索引。查询只读；来源与对象可见性由当前宿主决定。"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading

from fastapi import HTTPException

from .objects import ObjectCatalog


def tokens(text: str) -> str:
    """unicode61配合汉字单字/双字，支持中文子串；不把用户查询当FTS语法。"""
    terms = []
    for part in re.findall(r"[\u3400-\u9fff]+|[\w]+", text.lower()):
        if re.fullmatch(r"[\u3400-\u9fff]+", part):
            terms.extend(part)
            terms.extend(part[i : i + 2] for i in range(len(part) - 1))
        else:
            terms.append(part)
    return " ".join(dict.fromkeys(terms))


def expression(text: str) -> str:
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens(text).split())


def packed(value) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


class ReadRegistry:
    """一个查询内的文档目录快照；原件版本校验仍由每个目标的解析器执行。"""

    def __init__(self, registry):
        self.registry = registry
        self.values = {}

    def __getattr__(self, name):
        return getattr(self.registry, name)

    def memo(self, namespace, key, read):
        token = (namespace, key)
        if token not in self.values:
            self.values[token] = read()
        return self.values[token]

    def paper(self, pid):
        return self.memo("paper", pid, lambda: self.registry.paper(pid))

    def doc(self, pid, doc=None):
        return self.memo("doc", (pid, doc), lambda: self.paper(pid).doc(doc))

    def state(self, pid, doc=None):
        return self.memo("state", (pid, doc), lambda: self.registry.state(pid, doc))


class SearchIndex:
    """只写派生索引。单工作区串行重建，读连接保持一次SQLite快照。"""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.dirty = False
        self.generation = 0

    def previous(self):
        if not self.path.is_file():
            return {}, {}
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            state = json.loads(
                db.execute("SELECT value FROM meta WHERE key='state'").fetchone()[0]
            )
            entries = {}
            for item in db.execute("SELECT * FROM documents"):
                row = dict(item)
                row.setdefault("revision", "null")
                entries[row["key"]] = tuple(
                    row[k]
                    for k in (
                        "key",
                        "source",
                        "type",
                        "status",
                        "assignee",
                        "title",
                        "text",
                        "ref",
                        "revision",
                    )
                )
        return entries, state

    def rebuild(self, sources, registry, pid, progress=lambda **_k: None):
        with self.lock:
            generation = self.generation
            previous, old_state = self.previous()
            entries, unavailable, stamps = [], [], {}
            reused = []
            for number, (name, source) in enumerate(sources.items()):
                progress(completed=number, total=len(sources), source=name)
                rows = []
                try:
                    before = (
                        source.scan.stamp(registry, pid)
                        if hasattr(source.scan, "stamp")
                        else None
                    )
                    old_rows = [r for r in previous.values() if r[1] == name]
                    if (
                        hasattr(source.scan, "stamp")
                        and name in old_state.get("stamps", {})
                        and before == old_state["stamps"][name]
                        and name not in old_state.get("unavailable", [])
                    ):
                        rows = old_rows
                        reused.append(name)
                    else:
                        cached = [
                            dict(
                                type=r[2],
                                status=r[3],
                                assignee=r[4],
                                title=r[5],
                                text=r[6],
                                ref=json.loads(r[7]),
                                revision=json.loads(r[8]),
                            )
                            for r in old_rows
                        ]
                        scan = (
                            source.scan.incremental(registry, pid, cached)
                            if hasattr(source.scan, "incremental")
                            else source.scan(registry, pid)
                        )
                        for ordinal, row in enumerate(scan):
                            if (
                                ordinal >= 50000
                                or not isinstance(row, dict)
                                or not isinstance(row.get("ref"), dict)
                            ):
                                raise ValueError("来源超限或未提供对象ref")
                            title, text = row.get("title", ""), row.get("text", "")
                            fields = (
                                row.get("type", name),
                                row.get("status", ""),
                                row.get("assignee", ""),
                                title,
                                text,
                            )
                            if (
                                not all(isinstance(v, str) for v in fields)
                                or len(text) > 1_000_000
                            ):
                                raise ValueError("来源文本或筛选字段不合法")
                            key = hashlib.sha256(
                                packed([name, row.get("key", row["ref"])]).encode()
                            ).hexdigest()
                            rows.append(
                                (
                                    key,
                                    name,
                                    *fields,
                                    packed(row["ref"]),
                                    packed(row.get("revision")),
                                )
                            )
                    if len({r[0] for r in rows}) != len(rows):
                        raise ValueError("来源key必须唯一")
                    if hasattr(source.scan, "stamp"):
                        after = source.scan.stamp(registry, pid)
                        if after != before:
                            raise ValueError("来源在读取期间改变，请重建")
                        stamps[name] = after
                except Exception:
                    unavailable.append(name)
                    continue
                entries.extend(rows)
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.path.touch(mode=0o600, exist_ok=True)
            self.path.chmod(0o600)
            new = {r[0]: r for r in entries}
            changed = [r for key, r in new.items() if previous.get(key) != r]
            removed = set(previous) - set(new)
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS documents(
                      key TEXT PRIMARY KEY,source TEXT,type TEXT,status TEXT,assignee TEXT,
                      title TEXT,text TEXT,ref TEXT,revision TEXT);
                    CREATE VIRTUAL TABLE IF NOT EXISTS fulltext USING fts5(key UNINDEXED,title,text,tokenize='unicode61');
                    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
                """)
                if "revision" not in {
                    r[1] for r in db.execute("PRAGMA table_info(documents)")
                }:
                    db.execute(
                        "ALTER TABLE documents ADD COLUMN revision TEXT DEFAULT 'null'"
                    )
                # Old indexes remain readable; migrate FTS rowids only during an explicit rebuild.
                if old_state.get("schema") != 2:
                    db.execute("DELETE FROM fulltext")
                    db.execute("DELETE FROM documents")
                    changed = entries
                    removed = set()
                for key in removed | {r[0] for r in changed}:
                    row = db.execute(
                        "SELECT rowid FROM documents WHERE key=?", (key,)
                    ).fetchone()
                    if row:
                        db.execute("DELETE FROM fulltext WHERE rowid=?", row)
                        db.execute("DELETE FROM documents WHERE rowid=?", row)
                for row in changed:
                    cur = db.execute(
                        "INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?)", row
                    )
                    db.execute(
                        "INSERT INTO fulltext(rowid,key,title,text) VALUES(?,?,?,?)",
                        (cur.lastrowid, row[0], tokens(row[5]), tokens(row[6])),
                    )
                meta = dict(
                    schema=2,
                    updated=datetime.now(timezone.utc).isoformat(),
                    sources=list(sources),
                    unavailable=unavailable,
                    stamps=stamps,
                )
                db.execute(
                    "INSERT OR REPLACE INTO meta VALUES('state',?)", (packed(meta),)
                )
            self.dirty = self.generation != generation
            progress(completed=len(sources), total=len(sources), source=None)
            return dict(
                status="ready",
                count=len(entries),
                unavailable=unavailable,
                changed=len(changed),
                removed=len(removed),
                reused_sources=reused,
            )

    def query(self, query, sources, stamps, metadata=False, **filters):
        if not self.path.is_file():
            return (
                [],
                dict(status="missing", notice="尚未建立本地索引，请更新索引。"),
                {},
            )
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            state = json.loads(
                db.execute("SELECT value FROM meta WHERE key='state'").fetchone()[0]
            )
            changed = {
                name
                for name, value in stamps.items()
                if state.get("stamps", {}).get(name) != value
            }
            eligible = [name for name in sources if name not in changed and name != filters.get("exclude_source")]
            stale = (
                self.dirty
                or bool(changed)
                or sorted(state["sources"]) != sorted(sources)
            )
            state.update(status="stale" if stale else "ready")
            if stale:
                state["notice"] = "来源或内容已变化，请更新索引。"
            if not eligible:
                return [], state, {}
            clauses = ["d.source IN (" + ",".join("?" for _ in eligible) + ")"]
            args = list(eligible)
            facets = {}
            if metadata:
                for field in ("type", "status", "assignee"):
                    facets[field] = [
                        r[0]
                        for r in db.execute(
                            "SELECT DISTINCT d."
                            + field
                            + " FROM documents d WHERE "
                            + clauses[0]
                            + " AND d."
                            + field
                            + " != '' ORDER BY d."
                            + field,
                            args,
                        )
                    ]
                return [], state, facets
            if self.dirty:
                return [], state, {}
            for field in ("type", "status", "assignee", "source"):
                if filters.get(field):
                    clauses.append(f"d.{field}=?")
                    args.append(filters[field])
            match = expression(query)
            if query.strip() and not match:
                return [], state, {}
            join = (
                " JOIN fulltext f ON f.rowid=d.rowid"
                if state.get("schema") == 2
                else " JOIN fulltext f ON f.key=d.key"
            )
            if not match:
                join = ""
            if match:
                clauses.append("fulltext MATCH ?")
                args.append(match)
            order = "bm25(fulltext),d.key" if match else "d.source,d.key"
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT d.* FROM documents d"
                    + join
                    + " WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY "
                    + order
                    + " LIMIT 1001",
                    args,
                )
            ]
        return rows, state, {}


class SearchEngine:
    def __init__(self, registry):
        self.registry = registry
        self.indexes = {}
        self.lock = threading.RLock()
        self.jobs = {}
        self.build_slot = threading.Semaphore(1)

    def sources(self):
        host = self.registry.plugins
        enabled = set(host.enabled)
        return {
            k: s
            for k, s in host.search_sources.items()
            if s.owner in enabled and set(getattr(s.scan, "plugins", ())) <= enabled
        }

    def index(self, pid):
        paper = self.registry.paper(pid)
        with self.lock:
            if paper.id not in self.indexes:
                self.indexes[paper.id] = SearchIndex(
                    self.registry.state_dir(paper.id) / "search/index.sqlite"
                )
            return self.indexes[paper.id]

    def invalidate(self, pid=None):
        with self.lock:
            for key, index in self.indexes.items():
                if pid is None or key == pid:
                    index.dirty = True
                    index.generation += 1

    def rebuild(self, pid):
        pid = self.registry.paper(pid).id
        return self.index(pid).rebuild(self.sources(), self.registry, pid)

    def status(self, pid):
        pid = self.registry.paper(pid).id
        with self.lock:
            if pid in self.jobs:
                return dict(self.jobs[pid])
        return dict(
            status="ready" if self.index(pid).path.is_file() else "missing",
            completed=0,
            total=0,
        )

    def start(self, pid):
        pid = self.registry.paper(pid).id
        with self.lock:
            if self.jobs.get(pid, {}).get("status") == "building":
                return dict(self.jobs[pid])
            self.jobs[pid] = dict(
                status="building", completed=0, total=len(self.sources())
            )

        def progress(**data):
            with self.lock:
                self.jobs[pid].update(data)

        def work():
            try:
                with self.build_slot:
                    result = self.index(pid).rebuild(
                        self.sources(), self.registry, pid, progress
                    )
                progress(**result)
            except Exception:
                progress(
                    status="error",
                    reason="本地索引未完成，请重试并检查来源和目录权限。",
                )

        threading.Thread(target=work, name="local-index", daemon=True).start()
        return self.status(pid)

    def query(self, pid, q="", limit=30, metadata=False, **filters):
        registry = ReadRegistry(self.registry)
        pid = registry.paper(pid).id
        if (
            not isinstance(q, str)
            or len(q) > 512
            or type(limit) is not int
            or not 1 <= limit <= 100
        ):
            raise ValueError("查询最多512字符，limit为1到100")
        sources = self.sources()
        if filters.get("source") and filters["source"] not in sources:
            raise ValueError("来源未启用")
        stamps = {}
        for name, source in sources.items():
            if not metadata and hasattr(source.scan, "stamp"):
                try:
                    stamps[name] = source.scan.stamp(registry, pid)
                except Exception:
                    stamps[name] = {"unavailable": True}
        rows, state, facets = self.index(pid).query(
            q, sources, stamps, metadata, **filters
        )
        if metadata and self.jobs.get(pid, {}).get("status") == "building":
            state.update(self.status(pid))
        catalog = ObjectCatalog(registry)
        items = []
        for row in rows:
            ref = json.loads(row["ref"])
            if ref.get("identity", {}).get("paper", pid) != pid:
                continue
            obj = catalog.resolve(ref)
            if not obj["ok"]:
                continue
            text = row["text"]
            at = text.lower().find(q.lower()) if q else 0
            start = max(0, at - 60)
            items.append(
                dict(
                    source=row["source"],
                    type=row["type"],
                    title=row["title"],
                    snippet=text[start : start + 240],
                    ref=obj["ref"],
                    status=row["status"],
                    assignee=row["assignee"],
                )
            )
        if not metadata:
            facets = {
                k: sorted({row[k] for row in items if row[k]})
                for k in ("type", "status", "assignee")
            }
        else:
            for key in ("type", "status", "assignee"):
                facets.setdefault(key, [])
        facets["source"] = [name for name in sources if name != filters.get("exclude_source")]
        return dict(
            items=items[:limit],
            total=len(items),
            has_more=len(rows) > 1000 or len(items) > limit,
            sources=facets["source"],
            filters=facets,
            index=state,
        )


def routes(app, engine):
    @app.get("/api/papers/{pid}/search")
    def search(
        pid: str,
        q: str = "",
        type: str = "",
        status: str = "",
        assignee: str = "",
        source: str = "",
        exclude_source: str = "",
        limit: int = 30,
        metadata: bool = False,
    ):
        try:
            return engine.query(
                pid,
                q,
                limit,
                metadata=metadata,
                type=type,
                status=status,
                assignee=assignee,
                source=source,
                exclude_source=exclude_source,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except sqlite3.Error:
            raise HTTPException(409, "索引不可读取，请重建本地索引") from None

    @app.get("/api/papers/{pid}/search/status")
    def status(pid: str):
        return engine.status(pid)

    @app.post("/api/papers/{pid}/search/rebuild")
    def rebuild(pid: str, background: bool = False):
        try:
            return engine.start(pid) if background else engine.rebuild(pid)
        except sqlite3.Error:
            raise HTTPException(
                409, "本地索引不可用，请检查FTS5支持及目录权限"
            ) from None
