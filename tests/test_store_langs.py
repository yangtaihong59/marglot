"""批注库的语言对等：lang 按论文语言校验、shas 存各语言指纹、旧库一次性迁移且可重复运行。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from marglot.store import Store, StoreError

OLD_ANNOTATIONS = """
CREATE TABLE annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper TEXT NOT NULL,
    doc TEXT NOT NULL DEFAULT 'main',
    para_id TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'auto' CHECK (lang IN ('zh', 'en', 'both', 'auto')),
    category TEXT NOT NULL DEFAULT '其他' CHECK (category IN ('措辞', '内容', '数字', '图表', '引用', '删改', '其他')),
    quote TEXT, text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'replied', 'closed')),
    reply TEXT, declined INTEGER NOT NULL DEFAULT 0 CHECK (declined IN (0, 1)),
    round INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT 'user', zh_sha TEXT, en_sha TEXT, replied_at TEXT,
    client_request_id TEXT, parent_id INTEGER, tags TEXT, para_ids TEXT, reply_by TEXT, kind TEXT, meta TEXT
);
"""
OLD_READS = """
CREATE TABLE reads (
    paper TEXT NOT NULL, doc TEXT NOT NULL DEFAULT 'main', para_id TEXT NOT NULL,
    zh_sha TEXT, en_sha TEXT, read_at TEXT NOT NULL, commit_sha TEXT,
    PRIMARY KEY (paper, doc, para_id)
);
"""


def old_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(OLD_ANNOTATIONS + OLD_READS)
    conn.execute("INSERT INTO annotations (paper, para_id, lang, text, round, created_at, updated_at, zh_sha, en_sha) "
                 "VALUES ('p', 'a-01', 'both', '两边都改', 1, 't', 't', 'zzzz', 'eeee')")
    conn.execute("INSERT INTO annotations (paper, para_id, lang, text, round, created_at, updated_at) "
                 "VALUES ('p', 'a-02', 'zh', '只改中文', 1, 't', 't')")
    conn.execute("INSERT INTO reads VALUES ('p', 'main', 'a-01', 'zzzz', NULL, 't', 'abc')")
    conn.commit()
    conn.close()


def dump(path: Path) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return {t: [dict(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2, 3")] for t in ("annotations", "reads")}
    finally:
        conn.close()


def test_migrate_old_db_and_rerun_is_noop(tmp_path):
    path = tmp_path / "annotations.sqlite"
    old_db(path)
    Store(path, "p")
    first = dump(path)
    notes = {r["para_id"]: r for r in first["annotations"]}
    assert notes["a-01"]["lang"] == "all"
    assert json.loads(notes["a-01"]["shas"]) == {"en": "eeee", "zh": "zzzz"}
    assert notes["a-02"]["lang"] == "zh" and notes["a-02"]["shas"] is None
    assert "zh_sha" not in notes["a-01"]
    assert json.loads(first["reads"][0]["shas"]) == {"zh": "zzzz"} and first["reads"][0]["commit_sha"] == "abc"
    assert list(tmp_path.glob("annotations.backup-*.sqlite"))  # 迁移前先备份
    backups = len(list(tmp_path.glob("annotations.backup-*.sqlite")))
    Store(path, "p")
    assert dump(path) == first
    assert len(list(tmp_path.glob("annotations.backup-*.sqlite"))) == backups  # 再跑不再备份


def test_lang_validated_against_paper_langs(tmp_path):
    three = Store(tmp_path / "a.sqlite", "p", langs=["zh", "en", "es"])
    note, _ = three.create_idempotent(para_id="x-01", lang="es", text="spanish", client_request_id="req-00001")
    assert note["lang"] == "es"
    note, _ = three.create_idempotent(para_id="x-01", lang="all", text="all", client_request_id="req-00002")
    assert note["lang"] == "all"
    with pytest.raises(StoreError):
        three.create_idempotent(para_id="x-01", lang="fr", text="no", client_request_id="req-00003")
    legacy = Store(tmp_path / "b.sqlite", "p")
    with pytest.raises(StoreError):
        legacy.create_idempotent(para_id="x-01", lang="es", text="no", client_request_id="req-00004")
    assert legacy.create_idempotent(para_id="x-01", lang="en", text="ok", client_request_id="req-00005")[0]["lang"] == "en"


def test_shas_roundtrip_and_legacy_aliases(tmp_path):
    store = Store(tmp_path / "a.sqlite", "p", langs=["zh", "en", "es"])
    note, _ = store.create_idempotent(para_id="x-01", text="t", shas={"es": "ssss", "zh": "zzzz"}, client_request_id="req-00001")
    assert note["shas"] == {"es": "ssss", "zh": "zzzz"} and "zh_sha" not in note
    legacy, _ = store.create_idempotent(para_id="x-02", text="t", shas={"zh": "aaaa", "en": "bbbb"}, client_request_id="req-00002")
    assert legacy["shas"] == {"en": "bbbb", "zh": "aaaa"}
    store.set_reads([{"para_id": "x-01", "shas": {"es": "ssss", "zh": "zzzz", "en": "eeee"}},
                     {"para_id": "x-02", "shas": {"zh": "aaaa", "en": "bbbb"}}], commit_sha="c1")
    reads = store.reads()
    assert reads["x-01"]["shas"] == {"en": "eeee", "es": "ssss", "zh": "zzzz"}
    assert reads["x-02"]["shas"] == {"en": "bbbb", "zh": "aaaa"}
