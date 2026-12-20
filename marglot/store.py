"""批注库：<论文>/paper-session/review/annotations.sqlite（目录被 */paper-session/ 忽略，不入库）。

表：annotations（批注与统筹回复）、reads（逐段已读标记，记下当时的段落指纹）、rounds（批注轮次与提交时间）。
批注与已读都带 doc 维度（论文下的哪个 LaTeX 文档：main 正文、supp 补充材料、cover letter……）；
轮次按论文计：一轮提交覆盖全部文档的批注。旧库（无 doc 列）打开时先备份，再把旧行归到 main。
已提交轮次的批注在网页端只读；统筹用命令行 reply 写回状态与回复。
"""

from __future__ import annotations

from . import activity

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, runtime_checkable

CATEGORIES = ("措辞", "内容", "数字", "图表", "引用", "删改", "其他")
# 新批注不再选语言与类别：lang 记为 auto、category 记为“其他”；旧批注保留原值。
# lang 是自由文本：论文语言代码（按该论文的 langs 校验）、all（对所有语言说）或 auto。旧值 both 迁移为 all。
LANG_ALL = "all"
LANG_AUTO = "auto"
LEGACY_LANGS = ("zh", "en")  # 没有论文语言信息时（如简报库、单元测试）允许的语言代码
LANGS = (*LEGACY_LANGS, LANG_ALL, LANG_AUTO)  # 兼容旧导入；校验不再用它
DEFAULT_LANG = LANG_AUTO
SHA_LEN = 16
DEFAULT_CATEGORY = "其他"
STATUSES = ("open", "replied", "closed")  # closed：用户接受统筹的处理
NOTE_KINDS = ("note", "decision")
TAGS = ("措辞", "逻辑", "数据核对", "删减", "引用")
MAX_PARAS = 60
MAX_TEXT = 20000
MAX_QUOTE = 5000
# 幂等：客户端请求 ID 唯一；兜底：同段同引文同内容在窗口内重复提交视为网络重发。
DEDUPE_WINDOW_SECONDS = 60
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,80}")
DOC_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
DEFAULT_DOC = "main"

ANNOTATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper TEXT NOT NULL,
    doc TEXT NOT NULL DEFAULT 'main',
    para_id TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'auto',
    category TEXT NOT NULL DEFAULT '其他' CHECK (category IN ('措辞', '内容', '数字', '图表', '引用', '删改', '其他')),
    quote TEXT,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'replied', 'closed')),
    reply TEXT,
    declined INTEGER NOT NULL DEFAULT 0 CHECK (declined IN (0, 1)),
    round INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT 'user',
    shas TEXT,
    replied_at TEXT,
    client_request_id TEXT,
    parent_id INTEGER,
    tags TEXT,
    para_ids TEXT,
    reply_by TEXT,
    kind TEXT,
    meta TEXT
);
"""
COPY_COLUMNS = ("id, paper, doc, para_id, category, quote, text, reply, round, created_at, updated_at, author, "
                "replied_at, client_request_id, parent_id, tags, para_ids, reply_by, kind, meta")

SELECT_NOTES = """
SELECT note.*, CASE WHEN note.parent_id IS NULL THEN
    note.author != 'user' AND note.status = 'open' AND NOT EXISTS (
        SELECT 1 FROM annotations AS child
        WHERE child.paper = note.paper AND child.parent_id = note.id AND child.author = 'user'
    )
END AS awaiting_human
FROM annotations AS note WHERE note.paper = ?
"""

READS_TABLE = """
CREATE TABLE IF NOT EXISTS reads (
    paper TEXT NOT NULL,
    doc TEXT NOT NULL DEFAULT 'main',
    para_id TEXT NOT NULL,
    shas TEXT,
    read_at TEXT NOT NULL,
    commit_sha TEXT,
    PRIMARY KEY (paper, doc, para_id)
);
"""

SCHEMA = ANNOTATIONS_TABLE + READS_TABLE + """
CREATE INDEX IF NOT EXISTS annotations_para ON annotations (paper, doc, para_id);
CREATE UNIQUE INDEX IF NOT EXISTS annotations_client_request
    ON annotations (paper, client_request_id) WHERE client_request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS annotations_parent ON annotations (paper, parent_id);
CREATE INDEX IF NOT EXISTS annotations_round ON annotations (paper, round, status);
CREATE TABLE IF NOT EXISTS rounds (
    paper TEXT NOT NULL,
    round INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    submitted_at TEXT,
    commit_sha TEXT,
    sync_tag TEXT,
    note TEXT,
    snapshot_sha TEXT,
    PRIMARY KEY (paper, round)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class StoreError(ValueError):
    """请求不合法（字段取值、已提交轮次的修改等）；服务端映射为 4xx。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def parse_shas(raw) -> dict[str, str]:
    """shas 列（JSON 文本 {语言: 指纹}）→ 字典；坏值当作空。"""
    if isinstance(raw, dict):
        value = raw
    else:
        try:
            value = json.loads(raw or "{}")
        except ValueError:
            value = {}
    return {str(k): str(v) for k, v in value.items() if v} if isinstance(value, dict) else {}


def dump_shas(shas: dict | None) -> str | None:
    clean = {str(k): str(v)[:SHA_LEN] for k, v in (shas or {}).items() if v}
    return json.dumps(clean, ensure_ascii=False, sort_keys=True) if clean else None


def shas_from_fields(fields: dict) -> dict[str, str] | None:
    """请求或调用方给的指纹字典 shas；没给返回 None。"""
    if "shas" not in fields:
        return None
    return {k: str(v)[:SHA_LEN] for k, v in parse_shas(fields.get("shas")).items()}


def note_from_row(row) -> dict:
    """行 → 批注字典：tags / para_ids 存成 JSON 文本，读出时还原成列表（para_ids 含 para_id 自己）。"""
    note = dict(row)
    note["declined"] = bool(note["declined"])
    awaiting_human = note.pop("awaiting_human", None)
    if awaiting_human is not None:
        note["awaiting_human"] = bool(awaiting_human)
    for key in ("tags", "para_ids"):
        try:
            value = json.loads(note.get(key) or "[]")
        except ValueError:
            value = []
        note[key] = value if isinstance(value, list) else []
    if note["para_id"] not in note["para_ids"]:
        note["para_ids"] = [note["para_id"], *note["para_ids"]]
    note["kind"] = note.get("kind") or "note"
    note["shas"] = parse_shas(note.get("shas"))
    raw_meta = note.get("meta")
    if isinstance(raw_meta, str) and raw_meta:
        try:
            parsed_meta = json.loads(raw_meta)
        except ValueError:
            parsed_meta = None
        note["meta"] = parsed_meta if isinstance(parsed_meta, dict) else None
    elif not isinstance(raw_meta, dict):
        note["meta"] = None
    return note


def _read_record(row) -> dict:
    """已读记录：shas = {语言: 读时指纹}。"""
    shas = parse_shas(row["shas"])
    record = {"shas": shas, "read_at": row["read_at"], "commit_sha": row["commit_sha"]}
    return record


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_columns(old_cols: set[str]) -> str:
    """旧表的 zh_sha / en_sha 列 → shas 列的 SQL 表达式（缺列按空）。"""
    return f"marglot_shas({'zh_sha' if 'zh_sha' in old_cols else 'NULL'}, {'en_sha' if 'en_sha' in old_cols else 'NULL'})"


class Store:
    def __init__(self, path: Path, paper: str, langs=None):
        """langs：该论文的语言代码（序列，或返回序列的函数，每次写入时取，声明文件改了无需重启）；缺省只认 zh / en。"""
        self.path = path
        self.paper = paper
        self.langs = langs
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            self._migrate(conn)
            conn.executescript(SCHEMA)
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema', 'paper_review.annotations.v3') "
                         "ON CONFLICT (key) DO UPDATE SET value = excluded.value")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=15000")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """旧库先备份再迁移：缺列（含 doc、shas）、带 lang 约束或 status 约束不含 replied 的，在一个事务内重建表
        （旧回复归入 replied，未采纳单独标记；缺 doc 时记为 main；lang=both 记为 all；zh_sha / en_sha 合并为 shas JSON）；
        reads 缺 doc 或 shas 列的同样重建，主键为 (paper, doc, para_id)。迁移完成后再跑一遍不做任何改动。"""
        def table_sql(name: str) -> str | None:
            row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
            return row[0] if row else None

        def annotations_outdated() -> bool:
            sql = table_sql("annotations")
            if not sql:
                return False
            return "CHECK (lang" in sql or "'replied'" not in sql or any(
                col not in sql for col in ("client_request_id", "parent_id", "tags", "para_ids", "doc TEXT", "declined INTEGER",
                                           "shas TEXT"))

        def reads_outdated() -> bool:
            sql = table_sql("reads")
            return bool(sql) and ("doc TEXT" not in sql or "shas TEXT" not in sql)

        def outdated() -> bool:
            return annotations_outdated() or reads_outdated()

        # annotations 补 reply_by / kind / meta 列：只加列、不重建，旧记录留空。
        ann_sql = table_sql("annotations")
        if ann_sql and not annotations_outdated():
            cols = {r[1] for r in conn.execute("PRAGMA table_info(annotations)")}
            for col in ("reply_by", "kind", "meta"):
                if col not in cols:
                    conn.execute(f"ALTER TABLE annotations ADD COLUMN {col} TEXT")
        # reads 补 commit_sha 列（标为已读时稿件所在的提交或工作区快照，“读后有改动”据此复原读时版本）：只加列，旧记录留空。
        reads_sql = table_sql("reads")
        if reads_sql and "doc TEXT" in reads_sql and "commit_sha" not in {r[1] for r in conn.execute("PRAGMA table_info(reads)")}:
            conn.execute("ALTER TABLE reads ADD COLUMN commit_sha TEXT")
        # rounds 补 snapshot_sha 列（提交时稿件内容的快照提交）：只加列、不重建，旧轮次留空。
        rounds_sql = table_sql("rounds")
        if rounds_sql and "snapshot_sha" not in {r[1] for r in conn.execute("PRAGMA table_info(rounds)")}:
            conn.execute("ALTER TABLE rounds ADD COLUMN snapshot_sha TEXT")

        if not outdated():
            return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup = self.path.with_name(f"{self.path.stem}.backup-{stamp}.sqlite")
        dest = sqlite3.connect(backup)
        try:
            conn.backup(dest)
        finally:
            dest.close()
        conn.create_function("marglot_shas", 2, lambda zh, en: dump_shas({"zh": zh, "en": en}), deterministic=True)
        conn.execute("BEGIN IMMEDIATE")
        try:
            if annotations_outdated():  # 其他进程可能已经迁移过
                old_cols = {r[1] for r in conn.execute("PRAGMA table_info(annotations)")}
                common = ", ".join(c for c in COPY_COLUMNS.split(", ") if c in old_cols)
                conn.execute("ALTER TABLE annotations RENAME TO annotations_old")
                conn.execute(ANNOTATIONS_TABLE)
                declined = "declined" if "declined" in old_cols else "status = 'declined'"
                shas = "shas" if "shas" in old_cols else sha_columns(old_cols)
                conn.execute(f"INSERT INTO annotations ({common}, lang, shas, status, declined) "
                             f"SELECT {common}, CASE WHEN lang = 'both' THEN 'all' ELSE lang END, {shas}, "
                             f"CASE WHEN status IN ('addressed', 'declined') THEN 'replied' ELSE status END, "
                             f"{declined} FROM annotations_old")
                conn.execute("DROP TABLE annotations_old")
            if reads_outdated():
                old_cols = {r[1] for r in conn.execute("PRAGMA table_info(reads)")}
                shas = "shas" if "shas" in old_cols else sha_columns(old_cols)
                doc = "doc" if "doc" in old_cols else "'main'"
                commit = "commit_sha" if "commit_sha" in old_cols else "NULL"
                conn.execute("ALTER TABLE reads RENAME TO reads_old")
                conn.execute(READS_TABLE)
                conn.execute("INSERT INTO reads (paper, doc, para_id, shas, read_at, commit_sha) "
                             f"SELECT paper, {doc}, para_id, {shas}, read_at, {commit} FROM reads_old")
                conn.execute("DROP TABLE reads_old")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    # -- 轮次 ----------------------------------------------------------------
    def _current_round(self, conn: sqlite3.Connection) -> dict:
        row = conn.execute(
            "SELECT * FROM rounds WHERE paper = ? AND submitted_at IS NULL ORDER BY round DESC LIMIT 1", (self.paper,)
        ).fetchone()
        if row is not None:
            return dict(row)
        last = conn.execute("SELECT MAX(round) FROM rounds WHERE paper = ?", (self.paper,)).fetchone()[0] or 0
        conn.execute(
            "INSERT INTO rounds (paper, round, started_at) VALUES (?, ?, ?)", (self.paper, last + 1, now())
        )
        return dict(conn.execute("SELECT * FROM rounds WHERE paper = ? AND round = ?", (self.paper, last + 1)).fetchone())

    def current_round(self) -> dict:
        with self.transaction() as conn:
            return self._current_round(conn)

    def rounds(self) -> list[dict]:
        with self.transaction() as conn:
            self._current_round(conn)
            rows = conn.execute(
                """SELECT r.*, (SELECT COUNT(*) FROM annotations a WHERE a.paper = r.paper AND a.round = r.round) AS count,
                          (SELECT COUNT(*) FROM annotations a WHERE a.paper = r.paper AND a.round = r.round
                             AND a.status = 'open') AS open_count
                   FROM rounds r WHERE r.paper = ? ORDER BY r.round""",
                (self.paper,),
            ).fetchall()
            return [dict(row) for row in rows]

    @staticmethod
    def waiting_notes(registry, pid):
        """只投影等待作者确认的根批注，每串取最新一条。条件与 SELECT_NOTES 一致。"""
        from .objects import reference

        path = registry.state_dir(pid) / "annotations.sqlite"
        if not path.is_file():
            return
        options = "?mode=ro" if path.with_name(path.name + "-wal").exists() else "?mode=ro&immutable=1"
        with closing(sqlite3.connect(path.resolve().as_uri() + options, uri=True)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(annotations)")}
            if not {"author", "parent_id", "created_at"} <= columns:
                return
            sql = """SELECT n.id, n.text, h.id, h.text, h.created_at
                     FROM annotations n JOIN annotations h ON h.id = COALESCE(
                        (SELECT MAX(c.id) FROM annotations c WHERE c.paper=n.paper AND c.parent_id=n.id), n.id)
                     WHERE n.paper=? AND n.parent_id IS NULL AND n.status='open' AND n.author!='user'
                       AND NOT EXISTS (SELECT 1 FROM annotations c WHERE c.paper=n.paper AND c.parent_id=n.id
                                       AND c.author='user')"""
            for root, title, latest, text, created in db.execute(sql, (registry.paper(pid).name,)):
                ref = reference("note", dict(paper=pid, note=root), {"reply": latest} if latest != root else {})
                yield dict(ref=ref, title=title[:120], text=text, created=created)

    @staticmethod
    def scan_notes(registry, pid):
        """每条对话只列一次。避免 Store 构造、当前轮次创建和旧库迁移。"""
        path = registry.state_dir(pid) / "annotations.sqlite"
        if not path.is_file():
            return
        name = registry.paper(pid).name
        options = "?mode=ro" if path.with_name(path.name + "-wal").exists() else "?mode=ro&immutable=1"
        with closing(sqlite3.connect(path.resolve().as_uri() + options, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            submitted = set()
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rounds'").fetchone():
                submitted = {r[0] for r in db.execute(
                    "SELECT round FROM rounds WHERE paper=? AND submitted_at IS NOT NULL", (name,))}
            # 早期库没有 parent_id、doc、declined；查询时仅在内存里补齐这些字段。
            threads = {}
            for row in db.execute("SELECT * FROM annotations WHERE paper=? ORDER BY id", (name,)):
                raw = {"parent_id": None, "doc": "main", "declined": row["status"] == "declined", **dict(row)}
                if raw["status"] in ("declined", "addressed"):
                    raw["status"] = "replied"
                note = note_from_row(raw)
                threads.setdefault(note["parent_id"] or note["id"], []).append(note)
        for key, history in threads.items():
            root = history[0]
            if root["id"] != key:
                continue
            closed = root["status"] == "closed"
            root["awaiting_human"] = root["status"] == "open" and not any(
                n.get("author", "user") == "user" for n in history)
            superseded = root["kind"] == "decision" and (root["meta"] or {}).get("superseded_by")
            actions = ([] if superseded else ["reopen"]) if closed else ["followup", "close"]
            if not closed and root["round"] not in submitted:
                actions.append("edit")
            pending = root["status"] == "open" and root["round"] in submitted and not root.get("awaiting_human")
            location = {k: root[k] for k in ("para_id", "para_ids", "lang", "quote")}
            tasks = [dict(item=key, text=history[-1]["text"], kind="reply", status="pending")] if pending else []
            from .objects import reference
            ref = reference("note", dict(paper=pid, note=key))
            yield dict(id=key, ref=ref, target={"doc": root["doc"]}, location=location, text=root["text"], history=history,
                       status=root["status"], closed=closed, pending=pending, actions=actions, tasks=tasks)

    @staticmethod
    def lookup(paper, path: Path, kind: str, number: int) -> dict | None:
        """仅解析链接所需的标识，不建库、不运行迁移或创建当前轮次。"""
        if not path.is_file():
            return None
        # 已关闭的 WAL 库以不可变方式读取，避免打开时创建 -wal/-shm。仍有活跃写入时必须读取其 WAL。
        options = "?mode=ro" if path.with_name(path.name + "-wal").exists() else "?mode=ro&immutable=1"
        sql = ("SELECT id, parent_id, doc FROM annotations WHERE paper = ? AND id = ?" if kind == "note"
               else "SELECT round FROM rounds WHERE paper = ? AND round = ?")
        with closing(sqlite3.connect(path.resolve().as_uri() + options, uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(sql, (paper.name, number)).fetchone()
            return dict(row) if row else None

    @staticmethod
    def submitted_rounds(path: Path, paper: str) -> list[dict]:
        """只读检查用：从现有批注库读取已提交轮次。"""
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM rounds WHERE paper = ? AND submitted_at != '' ORDER BY round", (paper,))
                return [dict(row) for row in rows]
        except sqlite3.Error:
            return []

    def submit_round(self, commit: str | None = None, sync_tag: str | None = None, note: str | None = None,
                     snapshot: str | None = None) -> dict:
        """提交当前轮。commit 是提交时的 HEAD；snapshot 是提交时稿件目录（含未提交改动）的快照提交，
        “上一轮对比”以它为基准（见 document.default_base）。"""
        with self.transaction() as conn:
            current = self._current_round(conn)
            count = conn.execute(
                "SELECT COUNT(*) FROM annotations WHERE paper = ? AND round = ?", (self.paper, current["round"])
            ).fetchone()[0]
            if count == 0:
                raise StoreError(f"第 {current['round']} 轮还没有批注，无需提交", 409)
            conn.execute(
                "UPDATE rounds SET submitted_at = ?, commit_sha = ?, sync_tag = ?, note = ?, snapshot_sha = ? "
                "WHERE paper = ? AND round = ?",
                (now(), commit, sync_tag, note, snapshot, self.paper, current["round"]),
            )
            submitted = dict(
                conn.execute("SELECT * FROM rounds WHERE paper = ? AND round = ?", (self.paper, current["round"])).fetchone()
            )
            submitted["count"] = count
            return submitted

    def get_meta(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None

    @staticmethod
    def _set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                     (key, value))

    def set_meta(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            self._set_meta(conn, key, value)

    def round_submitted(self, conn: sqlite3.Connection, number: int) -> bool:
        row = conn.execute("SELECT submitted_at FROM rounds WHERE paper = ? AND round = ?", (self.paper, number)).fetchone()
        return bool(row and row["submitted_at"])

    def latest_submitted(self) -> int | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT MAX(round) FROM rounds WHERE paper = ? AND submitted_at IS NOT NULL", (self.paper,)
            ).fetchone()
            return row[0]

    # -- 批注 ----------------------------------------------------------------
    def lang_choices(self) -> tuple[str, ...]:
        """lang 字段允许的取值：论文语言代码 + all + auto。没有论文语言信息时只认 zh / en。"""
        langs = self.langs() if callable(self.langs) else self.langs
        return (*(langs or LEGACY_LANGS), LANG_ALL, LANG_AUTO)

    def _validate(self, fields: dict, partial: bool = False) -> dict:
        clean = {}
        if "doc" in fields or not partial:
            doc = str(fields.get("doc") or DEFAULT_DOC).strip()
            if not DOC_RE.fullmatch(doc):
                raise StoreError("doc 不合法（字母、数字、_ 与 -，不超过 80 字符）")
            clean["doc"] = doc
            pid = str(fields.get("para_id") or "").strip()
            if not pid or len(pid) > 200:
                raise StoreError("para_id 不能为空，且不超过 200 字符")
            clean["para_id"] = pid
        if "lang" in fields or not partial:
            lang = fields.get("lang") or DEFAULT_LANG
            choices = self.lang_choices()
            if lang not in choices:
                raise StoreError(f"lang 必须是 {'/'.join(choices)}")
            clean["lang"] = lang
        if "category" in fields or not partial:
            category = fields.get("category") or DEFAULT_CATEGORY
            if category not in CATEGORIES:
                raise StoreError(f"category 必须是 {'/'.join(CATEGORIES)}")
            clean["category"] = category
        if "text" in fields or not partial:
            text = str(fields.get("text") or "").strip()
            if not text:
                raise StoreError("批注内容不能为空")
            if len(text) > MAX_TEXT:
                raise StoreError(f"批注内容超过 {MAX_TEXT} 字符")
            clean["text"] = text
        if "quote" in fields:
            quote = fields.get("quote")
            quote = str(quote).strip() if quote is not None else None
            if quote and len(quote) > MAX_QUOTE:
                raise StoreError(f"引文超过 {MAX_QUOTE} 字符")
            clean["quote"] = quote or None
        if "tags" in fields:
            tags = fields.get("tags") or []
            if not isinstance(tags, list) or any(t not in TAGS for t in tags):
                raise StoreError(f"tags 必须是 {'/'.join(TAGS)} 中的若干个")
            clean["tags"] = json.dumps(list(dict.fromkeys(tags)), ensure_ascii=False)
        if "para_ids" in fields:
            extra = fields.get("para_ids") or []
            if not isinstance(extra, list) or len(extra) > MAX_PARAS or any(
                    not isinstance(p, str) or not p.strip() or len(p) > 200 for p in extra):
                raise StoreError("para_ids 必须是段落编号列表（不超过 %d 个）" % MAX_PARAS)
            clean["para_ids"] = json.dumps(list(dict.fromkeys(p.strip() for p in extra)), ensure_ascii=False)
        shas = shas_from_fields(fields)
        if shas is not None:
            clean["shas"] = dump_shas(shas)
        if "kind" in fields:
            kind = fields.get("kind") or "note"
            if kind not in NOTE_KINDS:
                raise StoreError(f"kind 必须是 {'/'.join(NOTE_KINDS)}")
            clean["kind"] = kind
        elif not partial:
            clean["kind"] = "note"
        if "meta" in fields:
            meta = fields.get("meta")
            if meta is not None:
                if not isinstance(meta, dict):
                    raise StoreError("meta 必须是 JSON 对象")
                if clean.get("kind") == "decision":
                    did = str(meta.get("decision_id") or "").strip()
                    if not did or len(did) > 80:
                        raise StoreError("决策答复缺少合法的 decision_id")
                    choices = meta.get("choices")
                    if choices is None:
                        choices = []
                    if not isinstance(choices, list) or not all(isinstance(c, str) for c in choices):
                        raise StoreError("决策答复的 choices 必须是字符串数组")
                    comment = meta.get("comment")
                    if comment is not None and not isinstance(comment, str):
                        raise StoreError("决策答复的 comment 必须是字符串")
                    question = meta.get("question")
                    if question is not None and not isinstance(question, str):
                        raise StoreError("决策答复的 question 必须是字符串")
                    norm_meta: dict = {"decision_id": did, "choices": list(choices)}
                    if question:
                        norm_meta["question"] = question
                    if comment:
                        norm_meta["comment"] = comment
                    meta = norm_meta
                clean["meta"] = json.dumps(meta, ensure_ascii=False)
            else:
                clean["meta"] = None
        elif not partial:
            if clean.get("kind") == "decision":
                raise StoreError("决策答复缺少 meta")
            clean["meta"] = None
        return clean

    def create(self, **fields) -> dict:
        return self.create_idempotent(**fields)[0]

    def create_idempotent(self, **fields) -> tuple[dict, bool]:
        """新建批注，返回 (批注, 是否新建)。

        1. 带 client_request_id 且 (paper, id) 已存在：返回已有那条；
        2. 否则同轮、同段、同引文、同内容、同作者、同父批注且创建不到 DEDUPE_WINDOW_SECONDS 秒：视为重发。
        """
        clean = self._validate(fields)
        author = str(fields.get("author", "user"))[:40]
        parent_id = fields.get("parent_id")
        rid = fields.get("client_request_id")
        if rid is not None and rid != "":
            rid = str(rid)
            if not REQUEST_ID_RE.fullmatch(rid):
                raise StoreError("client_request_id 须为 8–80 位字母、数字、下划线或连字符")
        else:
            rid = None
        with self.transaction() as conn:
            if rid:
                row = conn.execute("SELECT * FROM annotations WHERE paper = ? AND client_request_id = ?",
                                   (self.paper, rid)).fetchone()
                if row is not None:
                    return note_from_row(row), False
            current = self._current_round(conn)
            quote = clean.get("quote")
            now_dt = datetime.now(timezone.utc)
            for row in conn.execute(
                "SELECT * FROM annotations WHERE paper = ? AND doc = ? AND round = ? AND para_id = ? AND text = ? "
                "AND COALESCE(quote, '') = ? AND author = ? AND parent_id IS ? ORDER BY id DESC",
                (self.paper, clean["doc"], current["round"], clean["para_id"], clean["text"], quote or "", author, parent_id),
            ).fetchall():
                if clean["kind"] == "decision" and row["status"] == "closed":
                    continue
                try:
                    age = (now_dt - datetime.fromisoformat(row["created_at"])).total_seconds()
                except ValueError:
                    continue
                if -5 <= age <= DEDUPE_WINDOW_SECONDS:
                    return note_from_row(row), False
            stamp = now()
            cur = conn.execute(
                """INSERT INTO annotations (paper, doc, para_id, lang, category, quote, text, status, round, created_at,
                                            updated_at, author, shas, client_request_id, parent_id,
                                            tags, para_ids, kind, meta)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (self.paper, clean["doc"], clean["para_id"], clean["lang"], clean["category"], quote, clean["text"],
                 current["round"], stamp, stamp, author, clean.get("shas"), rid, parent_id, clean.get("tags"), clean.get("para_ids"),
                 clean["kind"], clean.get("meta")),
            )
            new_id = cur.lastrowid
            if clean["kind"] == "decision" and parent_id is None:
                for prev in conn.execute(
                    "SELECT id, meta FROM annotations WHERE paper = ? AND doc = ? AND para_id = ? "
                    "AND kind = 'decision' AND parent_id IS NULL AND id != ?",
                    (self.paper, clean["doc"], clean["para_id"], new_id),
                ).fetchall():
                    try:
                        prev_meta = json.loads(prev["meta"]) if prev["meta"] else {}
                    except ValueError:
                        prev_meta = {}
                    if not isinstance(prev_meta, dict):
                        prev_meta = {}
                    if prev_meta.get("superseded_by"):
                        continue
                    prev_meta["superseded_by"] = new_id
                    conn.execute(
                        "UPDATE annotations SET status = 'closed', meta = ?, updated_at = ? WHERE paper = ? AND id = ?",
                        (json.dumps(prev_meta, ensure_ascii=False), stamp, self.paper, prev["id"]),
                    )
            return self._get(conn, new_id), True

    def backup(self) -> Path:
        """在库同目录留一份 annotations.backup-<UTC>.sqlite。"""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = self.path.with_name(f"{self.path.stem}.backup-{stamp}.sqlite")
        with self.connect() as conn:
            dest = sqlite3.connect(target)
            try:
                conn.backup(dest)
            finally:
                dest.close()
        return target

    def duplicate_groups(self) -> list[list[dict]]:
        """同轮、同段、同引文、同内容、同作者、同父批注的重复批注，按 id 升序成组。"""
        groups: dict[tuple, list[dict]] = {}
        for note in self.list():
            key = (note["round"], note["doc"], note["para_id"], note.get("quote") or "", note["text"], note["author"],
                   note["parent_id"])
            groups.setdefault(key, []).append(note)
        return [g for g in groups.values() if len(g) > 1]

    def merge_duplicates(self) -> list[dict]:
        """合并疑似重复：每组保留最小 id，其余删除（须先备份；仅由 CLI 在用户确认后调用）。返回被删除的批注。"""
        removed: list[dict] = []
        with self.transaction() as conn:
            for group in self.duplicate_groups():
                for note in group[1:]:
                    conn.execute("DELETE FROM annotations WHERE paper = ? AND id = ?", (self.paper, note["id"]))
                    removed.append(note)
        return removed

    def _get(self, conn: sqlite3.Connection, annotation_id: int) -> dict:
        row = conn.execute("SELECT * FROM annotations WHERE paper = ? AND id = ?", (self.paper, annotation_id)).fetchone()
        if row is None:
            raise StoreError(f"批注 #{annotation_id} 不存在", 404)
        return note_from_row(row)

    def get(self, annotation_id: int) -> dict:
        with self.connect() as conn:
            return self._get(conn, annotation_id)

    def list(self, round: int | None = None, status: str | None = None, para_id: str | None = None,
             doc: str | None = None) -> list[dict]:
        sql = SELECT_NOTES
        args: list = [self.paper]
        if doc:
            sql += " AND note.doc = ?"
            args.append(doc)
        if round is not None:
            sql += " AND note.round = ?"
            args.append(round)
        if status:
            if status not in STATUSES:
                raise StoreError(f"status 必须是 {'/'.join(STATUSES)}")
            sql += " AND note.status = ?"
            args.append(status)
        if para_id:
            sql += " AND note.para_id = ?"
            args.append(para_id)
        sql += " ORDER BY note.id"
        with self.connect() as conn:
            return [note_from_row(row) for row in conn.execute(sql, args).fetchall()]

    def update(self, annotation_id: int, **fields) -> dict:
        allowed = {k: v for k, v in fields.items() if k in ("lang", "category", "quote", "text", "tags")}
        if not allowed:
            raise StoreError("没有可修改的字段（lang/category/quote/text/tags）")
        clean = self._validate(allowed, partial=True)
        with self.transaction() as conn:
            activity.guard(self._thread(conn, annotation_id))
            current = self._get(conn, annotation_id)
            if self.round_submitted(conn, current["round"]):
                raise StoreError(f"第 {current['round']} 轮已提交，批注 #{annotation_id} 不能再修改；可另加新批注", 409)
            sets = ", ".join(f"{key} = ?" for key in clean)
            conn.execute(
                f"UPDATE annotations SET {sets}, updated_at = ? WHERE paper = ? AND id = ?",
                (*clean.values(), now(), self.paper, annotation_id),
            )
            return self._get(conn, annotation_id)

    def delete(self, annotation_id: int) -> None:
        with self.transaction() as conn:
            activity.guard(self._thread(conn, annotation_id))
            current = self._get(conn, annotation_id)
            if self.round_submitted(conn, current["round"]):
                raise StoreError(f"第 {current['round']} 轮已提交，批注 #{annotation_id} 不能删除", 409)
            if conn.execute("SELECT 1 FROM annotations WHERE paper=? AND parent_id=?", (self.paper, annotation_id)).fetchone():
                raise StoreError("请先处理该批注下的追问", 409)
            conn.execute("DELETE FROM annotations WHERE paper = ? AND id = ?", (self.paper, annotation_id))

    def restore_deleted(self, note):
        """只接收服务端保管的删除前快照，不能替换已占用的 ID 或改写已提交轮次。"""
        with self.transaction() as conn:
            if (note["paper"] != self.paper or self.round_submitted(conn, note["round"])
                    or note["kind"] == "decision"):
                raise StoreError("无法恢复此批注", 409)
            if note["parent_id"]:
                activity.guard(self._thread(conn, note["parent_id"]))
            columns = COPY_COLUMNS + ", status, declined"
            data = dict(note)
            for key in ("meta", "tags", "para_ids"):
                if data[key] is not None:
                    data[key] = json.dumps(data[key], ensure_ascii=False)
            values = [data[k] for k in columns.split(", ")]
            try:
                conn.execute(f"INSERT INTO annotations ({columns}) VALUES ({','.join('?' for _ in values)})", values)
            except sqlite3.IntegrityError:
                raise StoreError("原编号或请求已被占用", 409) from None

    def _root(self, conn: sqlite3.Connection, note: dict) -> dict:
        return self._get(conn, note["parent_id"]) if note.get("parent_id") else note

    def _thread(self, conn: sqlite3.Connection, annotation_id: int) -> list[dict]:
        root = self._root(conn, self._get(conn, annotation_id))
        rows = conn.execute(SELECT_NOTES + " AND (note.id = ? OR note.parent_id = ?) ORDER BY note.parent_id, note.id",
                            (self.paper, root["id"], root["id"])).fetchall()
        return [note_from_row(r) for r in rows]

    def thread(self, annotation_id: int) -> list[dict]:
        """一条批注所在对话串：根批注在前，追问按编号升序。"""
        with self.connect() as conn:
            return self._thread(conn, annotation_id)

    def _accept_key(self, root: dict) -> str:
        # 使用库内 meta 表，不改批注自身的 meta、回复和已提交内容。
        return f"before_accept:{self.paper}:{root['id']}"

    def accept(self, annotation_id: int) -> list[dict]:
        """完结整串。只保留本次接受前的逐条状态，重复点击不覆盖。"""
        with self.transaction() as conn:
            activity.guard(self._thread(conn, annotation_id))
            thread = self._thread(conn, annotation_id)
            root = thread[0]
            if all(n["status"] == "closed" for n in thread):
                return thread
            states = {n["id"]: n["status"] for n in thread}
            self._set_meta(conn, self._accept_key(root), json.dumps(states))
            conn.execute("UPDATE annotations SET status = 'closed', updated_at = ? WHERE paper = ? "
                         "AND (id = ? OR parent_id = ?)", (now(), self.paper, root["id"], root["id"]))
            return self._thread(conn, root["id"])

    @staticmethod
    def _legacy_status(note: dict) -> str:
        """早期完结没有快照，只能根据保留下来的回复痕迹推断。"""
        return "replied" if note["reply"] or note["replied_at"] or note["declined"] else "open"

    def reopen(self, annotation_id: int) -> list[dict]:
        """撤回整串完结。已提交轮次仍然只读，决策改选产生的历史答复不可复活。"""
        with self.transaction() as conn:
            activity.guard(self._thread(conn, annotation_id))
            thread = self._thread(conn, annotation_id)
            root = thread[0]
            if root["kind"] == "decision" and (root["meta"] or {}).get("superseded_by"):
                raise StoreError("该答复已被新答复替代，不能撤回完结", 409)
            if root["status"] != "closed":
                return thread
            key = self._accept_key(root)
            saved = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            states = json.loads(saved[0]) if saved else {}
            stamp = now()
            for note in thread:
                if note["status"] != "closed":
                    continue
                # 旧库根批注可能仍留着前一轮的回复。以最新追问判断本轮是否已答。
                source = thread[-1] if note is root else note
                status = states.get(str(note["id"]), self._legacy_status(source))
                if status == "closed":
                    continue  # 上次接受前已完结的历史追问
                conn.execute("UPDATE annotations SET status = ?, updated_at = ? WHERE paper = ? AND id = ?",
                             (status, stamp, self.paper, note["id"]))
            conn.execute("DELETE FROM meta WHERE key = ?", (key,))
            return self._thread(conn, root["id"])

    def followup(self, annotation_id: int, text: str, client_request_id: str | None = None) -> dict:
        """“再改”：把追问作为原批注的子回复（挂在根批注下），根批注回到 open；返回新建的追问。"""
        text = str(text or "").strip()
        if not text:
            raise StoreError("追问内容不能为空")
        with self.connect() as conn:
            root = self._root(conn, self._get(conn, annotation_id))
        note, created = self.create_idempotent(doc=root["doc"], para_id=root["para_id"], text=text, parent_id=root["id"],
                                               client_request_id=client_request_id, shas=root.get("shas"))
        if created:
            with self.transaction() as conn:
                conn.execute("UPDATE annotations SET status = 'open', updated_at = ? WHERE paper = ? AND id = ?",
                             (now(), self.paper, root["id"]))
        return note

    def reply(self, annotation_id: int, status: str, reply: str, reply_by: str | None = None, *, declined: bool = False) -> dict:
        if status != "replied":
            raise StoreError("回复状态必须是 replied")
        return self.reply_many([{"id": annotation_id, "reply": reply, "declined": declined}], default_by=reply_by)[0]

    def reply_many(self, items: list[dict], default_by: str | None = None) -> list[dict]:
        """批量回复：先全部校验，再在一个事务内写入（全有或全无）。条目里的 by 优先于 default_by。"""
        fallback = (str(default_by).strip() if default_by else None) or None
        parsed = []
        for index, item in enumerate(items, 1):
            try:
                annotation_id = int(item["id"])
            except (KeyError, TypeError, ValueError):
                raise StoreError(f"第 {index} 条缺少整数 id") from None
            if "status" in item:
                raise StoreError(f"第 {index} 条不接受 status，未采纳请用 declined")
            reply = item.get("reply")
            if not isinstance(reply, str) or not reply.strip():
                raise StoreError(f"第 {index} 条缺少回复内容")
            declined = item.get("declined", False)
            if not isinstance(declined, bool):
                raise StoreError(f"第 {index} 条的 declined 必须是布尔值")
            by = str(item.get("by") or "").strip() or fallback
            parsed.append((annotation_id, reply.strip(), declined, by))
        results = []
        with self.transaction() as conn:
            stamp = now()
            for annotation_id, reply, declined, by in parsed:
                conn.execute(
                    "UPDATE annotations SET status = 'replied', reply = ?, declined = ?, reply_by = ?, replied_at = ?, "
                    "updated_at = ? WHERE paper = ? AND id = ?",
                    (reply, declined, by, stamp, stamp, self.paper, annotation_id),
                )
                note = self._get(conn, annotation_id)
                # 网页按根批注筛选整串。回复最新追问时更新根状态，保留原回复和未采纳标记。
                if note["parent_id"]:
                    conn.execute("UPDATE annotations SET status = 'replied', updated_at = ? WHERE paper = ? AND id = ? "
                                 "AND NOT EXISTS (SELECT 1 FROM annotations WHERE parent_id = ? AND id > ?)",
                                 (stamp, self.paper, note["parent_id"], note["parent_id"], annotation_id))
                results.append(note)
        return results

    # -- 已读 ----------------------------------------------------------------
    def reads(self, doc: str = DEFAULT_DOC) -> dict[str, dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM reads WHERE paper = ? AND doc = ?", (self.paper, doc)).fetchall()
            return {row["para_id"]: _read_record(row) for row in rows}

    def set_read(self, para_id: str, read: bool, doc: str = DEFAULT_DOC, commit_sha: str | None = None,
                 shas: dict | None = None) -> None:
        self.set_reads([dict(para_id=para_id, read=read, shas=shas)], doc, commit_sha)

    def set_reads(self, items: list[dict], doc: str = DEFAULT_DOC, commit_sha: str | None = None) -> dict:
        """整批在同一事务写入，返回标记前被覆盖的记录，供撤销恢复读时版本。"""
        if not DOC_RE.fullmatch(doc or ""):
            raise StoreError("doc 不合法")
        previous = {}
        stamp = now()
        with self.transaction() as conn:
            for item in items:
                para_id = str(item.get("para_id", "")).strip()
                if not para_id or len(para_id) > 200:
                    raise StoreError("para_id 不合法")
                key = (self.paper, doc, para_id)
                if not item.get("read", True):
                    conn.execute("DELETE FROM reads WHERE paper = ? AND doc = ? AND para_id = ?", key)
                    continue
                if "restore" in item:
                    mark = item["restore"]
                    if not isinstance(mark, dict) or not isinstance(mark.get("read_at"), str) or not mark["read_at"]:
                        raise StoreError("缺少原已读记录的 read_at")
                    read_at, commit = mark["read_at"], mark.get("commit_sha")
                else:
                    old = conn.execute("SELECT shas, read_at, commit_sha FROM reads "
                                       "WHERE paper = ? AND doc = ? AND para_id = ?", key).fetchone()
                    if old:
                        previous[para_id] = _read_record(old)
                    mark, read_at, commit = item, stamp, commit_sha
                conn.execute(
                    "INSERT INTO reads (paper, doc, para_id, shas, read_at, commit_sha) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (paper, doc, para_id) DO UPDATE SET shas = excluded.shas, "
                    "read_at = excluded.read_at, commit_sha = excluded.commit_sha",
                    (*key, dump_shas(shas_from_fields(mark)), read_at, commit or None),
                )
        return previous

    # -- 按文档统计 ------------------------------------------------------------
    def doc_counts(self) -> dict[str, dict]:
        """总数、本轮和 open 按条计。网页的 pending 只数已提交且待处理的对话串。"""
        with self.transaction() as conn:
            current = self._current_round(conn)["round"]
            rows = conn.execute(
                "SELECT doc, COUNT(*) AS total, SUM(round = ?) AS current, SUM(status = 'open') AS open, "
                "SUM(status = 'open' AND round != ? AND parent_id IS NULL AND NOT awaiting_human) AS pending "
                f"FROM ({SELECT_NOTES}) GROUP BY doc",
                (current, current, self.paper)).fetchall()
            return {row["doc"]: {"total": row["total"], "current": row["current"] or 0, "open": row["open"] or 0,
                                 "pending": row["pending"] or 0} for row in rows}


# 命令行用的存储插件入口（cli.main 按 config.toml 的 [plugins] 设好；没有设置时用 SQLite）。
CLI_OPENER = None


def paper_langs(paper) -> list[str]:
    """论文各文档语言的并集（按出现顺序）；读不到文档声明时返回空，Store 退回只认 zh / en。"""
    try:
        docs, _ = paper.docs()
    except Exception:
        return []
    found: list[str] = []
    for doc in docs:
        for lang in doc.langs():
            if lang not in found:
                found.append(lang)
    return found


def open_store(paper, state_dir: Path | None) -> "AnnotationStore":
    """命令行用：打开某篇论文的批注库（<state>/annotations.sqlite），经存储插件（钩子 store.open）。"""
    path = paper.state_dir(state_dir) / "annotations.sqlite"
    return CLI_OPENER(paper, path) if CLI_OPENER else Store(path, paper.name, langs=lambda: paper_langs(paper))


@runtime_checkable
class AnnotationStore(Protocol):
    """批注库协议（存储插件经钩子 store.open 提供）。默认实现是本模块的 SQLite ``Store``。

    任何实现都必须读写同一 schema ``paper_review.annotations.v3``（或自带迁移），批注 id、轮次、已读、
    meta 键（如 ``pages_r<n>[:doc]``）的语义与 SQLite 实现相同。
    """

    path: Path

    def current_round(self) -> dict: ...
    def rounds(self) -> list[dict]: ...
    def submit_round(self, commit=None, sync_tag=None, note=None, snapshot=None) -> dict: ...
    def latest_submitted(self) -> int | None: ...
    def get_meta(self, key: str) -> str | None: ...
    def set_meta(self, key: str, value: str) -> None: ...
    def create_idempotent(self, **fields) -> tuple[dict, bool]: ...
    def get(self, annotation_id: int) -> dict: ...
    def list(self, round=None, status=None, para_id=None, doc=None) -> list[dict]: ...
    def update(self, annotation_id: int, **fields) -> dict: ...
    def delete(self, annotation_id: int) -> None: ...
    def thread(self, annotation_id: int) -> list[dict]: ...
    def accept(self, annotation_id: int) -> list[dict]: ...
    def reopen(self, annotation_id: int) -> list[dict]: ...
    def followup(self, annotation_id: int, text: str, client_request_id=None) -> dict: ...
    def reply(self, annotation_id: int, status: str, reply, reply_by=None, *, declined: bool = False) -> dict: ...
    def reply_many(self, items: list[dict], default_by=None) -> list[dict]: ...
    def reads(self, doc: str = DEFAULT_DOC) -> dict: ...
    def set_reads(self, items: list[dict], doc: str = DEFAULT_DOC, commit_sha=None) -> dict: ...
    def set_read(self, para_id: str, read: bool, doc: str = DEFAULT_DOC,
                 commit_sha=None, shas=None) -> None: ...
    def doc_counts(self) -> dict: ...
    def backup(self) -> Path: ...
    def duplicate_groups(self) -> list[list[dict]]: ...
    def merge_duplicates(self) -> list[dict]: ...
