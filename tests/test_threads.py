"""对话串（接受 / 再改）、标签、跨段批注、closed 状态迁移、导出与事件文件。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from marglot.ext.export_md.exporting import export
from marglot.store import Store, StoreError


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "annotations.sqlite", "demo-paper")


def test_accept_closes_thread_and_keeps_reply(store):
    a = store.create(para_id="p1", text="改一下")
    store.reply(a["id"], "replied", "已改")
    closed = store.accept(a["id"])
    assert closed[0]["status"] == "closed" and closed[0]["reply"] == "已改"
    with pytest.raises(StoreError):
        store.reply(a["id"], "closed", "ok")


def test_followup_reopens_and_threads(store):
    a = store.create(para_id="p1", quote="q", text="第一问")
    store.reply(a["id"], "replied", "第一次回复")
    store.submit_round()
    child = store.followup(a["id"], "还不够，再改")
    assert child["parent_id"] == a["id"] and child["round"] == 2 and child["status"] == "open"
    assert store.get(a["id"])["status"] == "open" and store.get(a["id"])["reply"] == "第一次回复"
    # 对追问再追问仍挂在根下
    store.reply(child["id"], "replied", "第二次回复", declined=True)
    assert store.get(a["id"])["status"] == "replied"
    grandchild = store.followup(child["id"], "再来一次")
    assert grandchild["parent_id"] == a["id"]
    assert [n["id"] for n in store.thread(child["id"])] == [a["id"], child["id"], grandchild["id"]]
    with pytest.raises(StoreError):
        store.followup(a["id"], "  ")
    # 同一请求 ID 重发不重复
    again = store.followup(a["id"], "再来一次", client_request_id=None)
    assert again["id"] == grandchild["id"]  # 60 s 窗口兜底
    closed = store.accept(grandchild["id"])
    assert {n["status"] for n in closed} == {"closed"}
    assert [n["declined"] for n in closed] == [False, True, False]


def test_awaiting_human_uses_root_author_status_and_cross_round_followups(store):
    ai = store.create(para_id="p1", text="请核对数字", author="Model A")
    human = store.create(para_id="p1", text=ai["text"])
    assert human["id"] != ai["id"]
    assert store.duplicate_groups() == []
    ai_child = store.create(para_id="p1", text="再核对一次", parent_id=ai["id"], author="Model B")
    assert store.thread(ai_child["id"])[0]["awaiting_human"] is True
    assert "awaiting_human" not in store.thread(ai["id"])[1]
    assert {n["id"]: n["awaiting_human"] for n in store.list() if not n["parent_id"]} == {
        ai["id"]: True, human["id"]: False,
    }
    store.submit_round()
    assert store.doc_counts()["main"]["pending"] == 1
    child = store.followup(ai["id"], ai_child["text"])
    store.submit_round()
    assert store.doc_counts()["main"]["pending"] == 2
    assert child["author"] == "user" and child["round"] == 2
    root = store.list(round=1, status="open", doc="main", para_id="p1")[0]
    assert root["id"] == ai["id"] and root["awaiting_human"] is False

    accepted = store.create(para_id="p2", text="请确认结论", author="Model A")
    store.accept(accepted["id"])
    assert store.thread(accepted["id"])[0]["awaiting_human"] is False


def test_export_only_ai_followup_does_not_restore_awaiting_root(store):
    ai = store.create(para_id="p1", text="请核对数字", author="Model A")
    store.submit_round()
    child = store.create(para_id="p1", text="核对口径", parent_id=ai["id"], author="Model A")
    payload, md = export(store, None, "current")
    assert payload["count"] == 0 and payload["threads"] == [] and payload["context_notes"] == {}
    assert ai["text"] not in md and child["text"] not in md
    payload, md = export(store, None, "current", include_ai_notes=True)
    assert [n["id"] for n in payload["annotations"]] == [child["id"]]
    assert str(ai["id"]) in payload["context_notes"] and ai["text"] in md


def test_tags_and_cross_paragraph(store):
    n = store.create(para_id="p1", text="x", tags=["措辞", "引用", "措辞"], para_ids=["p1", "p2", "p3"])
    assert n["tags"] == ["措辞", "引用"] and n["para_ids"] == ["p1", "p2", "p3"]
    plain = store.create(para_id="p9", text="y")
    assert plain["tags"] == [] and plain["para_ids"] == ["p9"]
    with pytest.raises(StoreError):
        store.create(para_id="p1", text="z", tags=["不存在"])
    assert store.update(n["id"], tags=["删减"])["tags"] == ["删减"]


def test_migration_to_closed_keeps_data(tmp_path):
    path = tmp_path / "annotations.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE annotations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT NOT NULL, para_id TEXT NOT NULL,
            lang TEXT NOT NULL DEFAULT 'auto' CHECK (lang IN ('zh', 'en', 'both', 'auto')),
            category TEXT NOT NULL DEFAULT '其他' CHECK (category IN ('措辞', '内容', '数字', '图表', '引用', '删改', '其他')),
            quote TEXT, text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'addressed', 'declined')),
            reply TEXT, round INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            author TEXT NOT NULL DEFAULT 'user', zh_sha TEXT, en_sha TEXT, replied_at TEXT, client_request_id TEXT);
        INSERT INTO annotations (paper, para_id, text, status, reply, round, created_at, updated_at)
        VALUES ('demo-paper', 'p1', '旧', 'addressed', '好', 1, '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()
    store = Store(path, "demo-paper")
    note = store.list()[0]
    assert note["text"] == "旧" and note["reply"] == "好" and note["tags"] == [] and note["parent_id"] is None
    assert list(tmp_path.glob("annotations.backup-*.sqlite"))
    assert store.accept(note["id"])[0]["status"] == "closed"


def test_export_threads_tags_and_paragraph_list(store):
    a = store.create(para_id="p1", quote="q", text="问", tags=["逻辑"], para_ids=["p1", "p2"])
    store.reply(a["id"], "replied", "答一")
    store.submit_round()
    child = store.followup(a["id"], "再改")
    payload, md = export(store, None, "all", "open")
    assert [n["id"] for n in payload["annotations"]] == [a["id"], child["id"]]
    assert payload["threads"][0]["root"] == a["id"] and len(payload["threads"][0]["entries"]) == 2
    assert payload["tag_summary"] == {"逻辑": [a["id"]]}
    assert "涉及段落：p1、p2" in md and "追问" in md and "答一" in md and "按标签汇总" in md
    # 只导出追问所在的第 2 轮时，根批注作为上下文仍完整列出
    payload2, md2 = export(store, None, 2, None)
    assert [n["id"] for n in payload2["annotations"]] == [child["id"]]
    assert "此前往复" in md2 and "答一" in md2


def test_submit_writes_event_and_pages(cfg, tmp_path):
    from fastapi.testclient import TestClient

    from marglot.server import create_app

    pid = cfg.papers[0].id
    client = TestClient(create_app(cfg, pid, tmp_path), base_url="http://127.0.0.1")
    h = {"X-Paper-Review": "1"}
    client.post(f"/api/papers/{pid}/annotations", json={"para_id": "p1", "text": "x"}, headers=h)
    res = client.post(f"/api/papers/{pid}/rounds/submit", json={}, headers=h).json()
    files = list((tmp_path / pid / "events").glob("round-1-*.json"))
    assert len(files) == 1
    event = json.loads(files[0].read_text(encoding="utf-8"))
    assert event["event"] == "round_submitted" and event["round"] == 1 and event["count"] == 1
    assert event["paper"] == pid and event["submitted_at"] == res["submitted"]["submitted_at"]
    # accept / followup 接口
    nid = client.get(f"/api/papers/{pid}/annotations").json()["annotations"][0]["id"]
    client.post(f"/api/papers/{pid}/rounds/submit", json={}, headers=h)  # 第 2 轮无批注：409，不影响
    r = client.post(f"/api/papers/{pid}/annotations/{nid}/followup", json={"text": "追问"}, headers=h).json()
    assert r["followup"]["parent_id"] == nid
    assert client.post(f"/api/papers/{pid}/annotations/{nid}/accept", headers=h).json()["thread"][0]["status"] == "closed"


def test_reopen_restores_each_status_across_rounds_and_restarts(store):
    root = store.create(para_id="p1", quote="引文", text="说明数字", tags=["逻辑"])
    store.reply(root["id"], "replied", "已说明", "AI")
    store.submit_round()
    child = store.followup(root["id"], "给出出处")
    store.reply(child["id"], "replied", "未找到", "AI", declined=True)
    store.submit_round()
    latest = store.followup(child["id"], "再查一次")
    original = store.thread(root["id"])
    assert [n["status"] for n in original] == ["open", "replied", "open"]
    closed = store.accept(latest["id"])
    assert store.accept(root["id"]) == closed
    db = Store(store.path, store.paper)
    restored = db.reopen(child["id"])
    assert db.reopen(root["id"]) == restored
    assert [{**n, "updated_at": None} for n in restored] == [{**n, "updated_at": None} for n in original]
    with pytest.raises(StoreError, match="已提交"):
        db.update(root["id"], text="不可修改")
    db.reply(latest["id"], "replied", "已找到")
    db.accept(root["id"])
    assert [n["status"] for n in db.reopen(root["id"])] == ["replied"] * 3


def test_reopen_distinguishes_previous_closed_child_from_new_replies(store):
    root = store.create(para_id="p1", text="第一问")
    child = store.followup(root["id"], "第二问")
    store.reply(child["id"], "replied", "第二答")
    store.accept(root["id"])
    next_child = store.followup(root["id"], "第三问")
    store.reply(next_child["id"], "replied", "第三答")
    store.accept(root["id"])
    assert [n["status"] for n in store.reopen(root["id"])] == ["replied", "closed", "replied"]


@pytest.mark.parametrize("answered", [True, False])
def test_reopen_legacy_without_snapshot(store, answered):
    root = store.create(para_id="p1", text="有旧回复")
    store.reply(root["id"], "replied", "旧回复")
    child = store.followup(root["id"], "最新追问")
    if answered:
        store.reply(child["id"], "replied", "新回复")
    ai = store.create(para_id="p2", author="AI", text="等用户确认")
    with store.transaction() as conn:
        conn.execute("UPDATE annotations SET status='closed'")  # 旧版本没有保存完结前的状态
    store.accept(root["id"])  # 重试不能把 closed 保存成原状态
    result = store.reopen(root["id"])
    assert [n["status"] for n in result] == ["replied" if answered else "open"] * 2
    assert result[0]["reply"] == "旧回复"
    assert store.reopen(ai["id"])[0]["awaiting_human"] is True


def test_reopen_api_superseded_and_submitted(demo_cfg, tmp_path):
    from fastapi.testclient import TestClient

    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    root = store.create(para_id="intro-01", text="第一问")
    store.reply(root["id"], "replied", "第一答")
    store.submit_round()
    store.accept(root["id"])
    decision = {"para_id": "p2", "kind": "decision", "meta": {"decision_id": "d"}}
    old = store.create(**decision, text="方案甲")
    store.reply(old["id"], "replied", "批准")
    store.accept(old["id"])
    new = store.create(**decision, text="方案乙")
    h = {"X-Paper-Review": "1"}
    url = "/api/papers/demo/annotations"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        restore = f"{url}/{root['id']}/reopen"
        assert client.post(restore).status_code == 403
        assert client.post(restore, headers=h).json()["thread"][0]["status"] == "replied"
        assert client.patch(f"{url}/{root['id']}", headers=h, json={"text": "改写"}).status_code == 409
        assert client.post(f"{url}/{old['id']}/reopen", headers=h).status_code == 409
        assert store.get(old["id"])["status"] == "closed"
        assert store.get(old["id"])["meta"]["superseded_by"] == new["id"]
        assert store.get(new["id"]) == new
        assert client.post(f"{url}/999/reopen", headers=h).status_code == 404


def test_reopen_rolls_back_with_snapshot_on_write_failure(store):
    root = store.create(para_id="p1", text="根")
    first = store.followup(root["id"], "历史追问")
    store.reply(first["id"], "replied", "答复")
    store.accept(root["id"])
    store.followup(root["id"], "新追问")
    closed = store.accept(root["id"])
    with store.transaction() as conn:
        conn.execute("""
            CREATE TRIGGER abort_child BEFORE UPDATE OF status ON annotations
            WHEN OLD.parent_id IS NOT NULL
            BEGIN SELECT RAISE(ABORT, '模拟写入中断'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="模拟写入中断"):
        store.reopen(root["id"])
    assert store.thread(root["id"]) == closed
    with store.transaction() as conn:
        conn.execute("DROP TRIGGER abort_child")
    assert [n["status"] for n in store.reopen(root["id"])] == ["open", "closed", "open"]
