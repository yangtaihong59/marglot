"""幂等与防重复：客户端请求 ID、时间窗口兜底、迁移兼容、dedupe 命令。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from marglot import cli
from marglot.store import Store, StoreError

RID = "11111111-2222-4333-8444-555555555555"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "annotations.sqlite", "demo-paper")


def age(store, note_id, seconds):
    stamp = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")
    with store.transaction() as conn:
        conn.execute("UPDATE annotations SET created_at = ? WHERE id = ?", (stamp, note_id))


def test_same_request_id_creates_one(store):
    a, created_a = store.create_idempotent(para_id="p1", text="第一条", client_request_id=RID)
    # 重发时即使内容变了，也按请求 ID 返回已有那条
    b, created_b = store.create_idempotent(para_id="p2", text="别的内容", client_request_id=RID)
    assert created_a and not created_b and a["id"] == b["id"]
    assert len(store.list()) == 1 and store.list()[0]["client_request_id"] == RID
    other, created = store.create_idempotent(para_id="p1", text="第二条", client_request_id="aaaaaaaa-bbbb")
    assert created and other["id"] != a["id"]


def test_invalid_request_id_rejected(store):
    with pytest.raises(StoreError):
        store.create_idempotent(para_id="p1", text="x", client_request_id="短")


def test_same_content_within_window_is_deduplicated(store):
    a = store.create(para_id="p1", quote="引文", text="同一内容")
    b, created = store.create_idempotent(para_id="p1", quote="引文", text="同一内容", client_request_id=RID)
    assert not created and b["id"] == a["id"] and len(store.list()) == 1


def test_outside_window_or_different_content_creates(store):
    a = store.create(para_id="p1", quote="引文", text="同一内容")
    age(store, a["id"], 61)  # 窗口外
    assert store.create_idempotent(para_id="p1", quote="引文", text="同一内容")[1]
    # 内容、引文、段落任一不同都正常新建
    assert store.create_idempotent(para_id="p1", quote="引文", text="另一内容")[1]
    assert store.create_idempotent(para_id="p1", quote="别的引文", text="另一内容")[1]
    assert store.create_idempotent(para_id="p2", quote="引文", text="同一内容")[1]
    assert store.create_idempotent(para_id="p1", text="无引文")[1]
    assert not store.create_idempotent(para_id="p1", text="无引文")[1]
    assert len(store.list()) == 6


def test_new_round_does_not_dedupe(store):
    store.create(para_id="p1", text="内容")
    store.submit_round()
    _, created = store.create_idempotent(para_id="p1", text="内容")
    assert created


def test_migration_adds_column_and_keeps_data(tmp_path):
    path = tmp_path / "annotations.sqlite"
    old = Store(path, "demo-paper")
    old.create(para_id="p1", quote="q", text="旧批注")
    old.reply(1, "addressed", "好")
    with sqlite3.connect(path) as conn:  # 退回到没有 client_request_id 的旧结构
        conn.execute("DROP INDEX annotations_client_request")
        conn.execute("ALTER TABLE annotations DROP COLUMN client_request_id")
    for f in tmp_path.glob("annotations.backup-*"):
        f.unlink()
    store = Store(path, "demo-paper")
    notes = store.list()
    assert len(notes) == 1 and notes[0]["text"] == "旧批注" and notes[0]["reply"] == "好"
    assert notes[0]["client_request_id"] is None
    assert len(list(tmp_path.glob("annotations.backup-*.sqlite"))) == 1
    assert store.create_idempotent(para_id="p1", text="新", client_request_id=RID)[1]
    assert not store.create_idempotent(para_id="p1", text="新", client_request_id=RID)[1]
    Store(path, "demo-paper")  # 再开不再备份
    assert len(list(tmp_path.glob("annotations.backup-*.sqlite"))) == 1


def test_unique_index_enforced(store):
    store.create_idempotent(para_id="p1", text="a", client_request_id=RID)
    with pytest.raises(sqlite3.IntegrityError):
        with store.transaction() as conn:
            conn.execute("INSERT INTO annotations (paper, para_id, text, round, created_at, updated_at, client_request_id)"
                         " VALUES ('demo-paper', 'p', 't', 1, 'x', 'x', ?)", (RID,))


def test_duplicate_groups_and_cli_dedupe(store, tmp_path, cfg, capsys):
    ids = []
    for _ in range(3):
        ids.append(store.create(para_id="p1", quote="q", text="重复")["id"])
        # 模拟历史重复：绕过窗口去重直接插入
        with store.transaction() as conn:
            conn.execute("INSERT INTO annotations (paper, para_id, quote, text, round, created_at, updated_at) "
                         "SELECT paper, para_id, quote, text, round, created_at, updated_at FROM annotations "
                         "WHERE id = ?", (ids[-1],))
        break
    store.create(para_id="p2", text="独立")
    groups = store.duplicate_groups()
    assert len(groups) == 1 and [n["id"] for n in groups[0]] == [1, 2]

    paper = cfg.papers[0]
    from marglot import store as storemod

    cli_store = storemod.open_store
    storemod.open_store = lambda p, d: store
    try:
        assert cli.main(["dedupe", "--paper", paper.id, "--dry-run"]) == 0
        assert len(store.list()) == 3  # 只读
        assert cli.main(["dedupe", "--paper", paper.id, "--apply"]) == 2  # 缺 --yes 不执行
        assert len(store.list()) == 3
        assert cli.main(["dedupe", "--paper", paper.id, "--apply", "--yes"]) == 0
    finally:
        storemod.open_store = cli_store
    assert [n["id"] for n in store.list()] == [1, 3]
    assert list(store.path.parent.glob("annotations.backup-*.sqlite"))
