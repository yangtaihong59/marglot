"""P5：存储协议与访问守卫插件。临时旧批注库经存储插件读写回归；access-loopback 关闭即拒绝启动；追加守卫。"""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from marglot.builtin import BUILTIN
from marglot.plugins import Plugin, PluginError
from marglot.server import create_app
from marglot.store import AnnotationStore, Store
from conftest import tbl

H = {"X-Paper-Review": "1"}


def test_old_database_roundtrip_through_store_plugin(cfg, tmp_path):
    state = tmp_path / "state"
    db = state / "example" / "annotations.sqlite"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE annotations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT, doc TEXT, para_id TEXT, text TEXT,
            lang TEXT DEFAULT 'auto', status TEXT CHECK (status IN ('open', 'addressed', 'declined', 'closed')),
            reply TEXT, reply_by TEXT, round INTEGER, created_at TEXT, updated_at TEXT,
            client_request_id TEXT, parent_id INTEGER, tags TEXT, para_ids TEXT)""")
        conn.executemany("INSERT INTO annotations (paper, doc, para_id, text, status, reply, reply_by, round, created_at, updated_at) "
                         "VALUES (?, ?, 'p1', '旧批注', ?, ?, 'tester', 1, 't1', 't2')",
                         [(cfg.paper("example").name, doc, status, reply) for doc, status, reply in [
                             ("main", "open", None), ("main", "addressed", "已改"),
                             ("supp", "declined", "保留"), ("supp", "closed", "好")]])
    client = TestClient(create_app(cfg, "example", state), base_url="http://127.0.0.1")
    store = client.app.state.registry.store("example")
    assert isinstance(store, AnnotationStore) and isinstance(store, Store)
    assert store.get_meta("schema") == "paper_review.annotations.v3"
    listed = client.get("/api/papers/example/annotations").json()
    assert [(n["doc"], n["status"], n["declined"]) for n in listed["annotations"]] == [
        ("main", "open", False), ("main", "replied", False), ("supp", "replied", True), ("supp", "closed", False)]
    assert store.get(3)["reply_by"] == "tester" and store.get(3)["reply"] == "保留"
    assert Store(db, store.paper).list() == listed["annotations"]
    assert len(list(db.parent.glob("annotations.backup-*.sqlite"))) == 1
    with sqlite3.connect(db) as conn:
        for old in ("addressed", "declined"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE annotations SET status = ?", (old,))
    created = client.post("/api/papers/example/annotations", json={"para_id": "p-x", "text": "回归"}, headers=H).json()
    assert client.patch(f"/api/papers/example/annotations/{created['id']}", json={"text": "回归 2"}, headers=H).json()["text"] == "回归 2"
    assert len(client.get("/api/papers/example/annotations").json()["annotations"]) == 5
    assert client.get("/api/papers/example/reads").status_code == 200
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()[0] == "paper_review.annotations.v3"


def test_access_loopback_is_required(cfg, tmp_path):
    with pytest.raises(PluginError, match="access-loopback 必须启用"):
        create_app(cfg, "example", tmp_path, plugin_table=tbl(["access-loopback"]))
    with pytest.raises(PluginError, match="存储插件"):
        create_app(cfg, "example", tmp_path, plugin_table=tbl(["store-sqlite"]))


def test_guards_unchanged_and_extensible(cfg, tmp_path):
    client = TestClient(create_app(cfg, "example", tmp_path), base_url="http://127.0.0.1")
    assert client.get("/api/papers", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/papers/example/annotations", json={"para_id": "p", "text": "x"}).status_code == 403
    res = client.get("/api/papers")
    assert res.status_code == 200 and "default-src 'self'" in res.headers["content-security-policy"]

    def setup(ctx):
        ctx.add_hook("http.guard", lambda request: JSONResponse({"detail": "x-deny"}, status_code=403)
                     if request.url.path == "/api/papers" else None)

    extra = Plugin("x-deny", "1", "追加守卫", setup, requires=("access-loopback",))
    client = TestClient(create_app(cfg, "example", tmp_path, plugins=(*BUILTIN, extra)), base_url="http://127.0.0.1")
    assert client.get("/api/papers").json()["detail"] == "x-deny"
    assert client.get("/api/plugins").status_code == 200
    assert client.get("/api/papers", headers={"host": "evil.example"}).json()["detail"].startswith("只接受")  # 回环守卫在前

    before = Plugin("x-first", "1", "抢在前面的守卫", lambda ctx: ctx.add_hook("http.guard", lambda r: None))
    with pytest.raises(PluginError, match="排在最前"):
        create_app(cfg, "example", tmp_path, plugins=(before, *BUILTIN))


def test_cli_uses_store_plugin(cfg, tmp_path, capsys):
    from marglot import cli
    from marglot import store as storemod

    assert cli.main(["export", "--paper", "example", "--no-locations", "--state-dir", str(tmp_path)]) == 0
    assert storemod.CLI_OPENER is not None
    assert (tmp_path / "example" / "annotations.sqlite").is_file()
