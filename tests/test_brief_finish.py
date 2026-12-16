"""用户收尾是受限状态转换，不能编辑会话内容或借此作决策。"""
import pytest
from fastapi.testclient import TestClient

from marglot.briefs import BriefError, BriefsStore
from marglot.server import create_app


@pytest.fixture
def case(demo_cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.briefs
    assert tmp_path in store.root.parents
    store.set("a", {"title": "方案", "state": "waiting", "paths": ["example"], "next": "再讨论",
                    "detail": "![原图](assets/image.png)", "summary": "[原文](marglot:brief/a)",
                    "decisions": [{"id": "plan", "type": "text", "question": "意见？"}]}, session="owner")
    client = TestClient(app, base_url="http://127.0.0.1", headers={"X-Paper-Review": "1"})
    return store, client


def test_finish_restore(case):
    store, client = case
    original = store.get("a")
    for action, version, state in [("complete", 1, "done"), ("restore", 2, "waiting")]:
        response = client.post(f"/api/briefs/a/{action}", json={"if_version": version})
        assert response.json() == dict(id="a", version=version + 1, state=state, can_restore=state == "done")
        saved = store.get("a")
        assert saved == dict(original, state=state, version=version + 1, updated=saved["updated"])
        row, = client.get("/api/briefs").json()["briefs"]
        assert row["can_restore"] == (state == "done")
        assert client.get("/api/briefs?state=waiting").json()["briefs"] == ([row] if state == "waiting" else [])
        assert client.get("/api/papers/_briefs/annotations").json()["annotations"] == []
        assert client.post(f"/api/briefs/a/{action}", json={"if_version": version}).status_code == 409


def test_invalid_or_stale(case):
    store, client = case
    original = store.get("a")
    url = "/api/briefs/a/complete"
    assert client.post(url, json={"if_version": 1}, headers={"X-Paper-Review": ""}).status_code == 403
    for body in [{}, {"session": "owner", "if_version": 1}, {"if_version": 1, "title": "overwrite"},
                 {"if_version": True}, {"if_version": "1"}, {"if_version": 0}]:
        assert client.post(url, json=body).status_code == 400
    assert client.post("/api/briefs/missing/complete", json={"if_version": 1}).status_code == 404
    with pytest.raises(BriefError) as denied:
        store.update("a", {"state": "done"}, session="other", if_version=1)
    assert denied.value.status == 403 and store.get("a") == original
    assert client.post(url, json={"if_version": 1}).status_code == 200
    with pytest.raises(BriefError) as expired:
        BriefsStore(store.root).user_complete("a", if_version=2, restore=True)
    assert expired.value.status == 409
    newer = store.update("a", {"next": "下一轮"}, session="owner", if_version=2)
    for v in [2, 3]:
        assert client.post("/api/briefs/a/restore", json={"if_version": v}).status_code == 409
    assert store.get("a") == newer
    store.update("a", {"state": "waiting"}, session="owner", if_version=3)
    assert client.get("/api/briefs?state=waiting").json()["briefs"][0]["version"] == 4


@pytest.mark.parametrize("state", ["running", "paused", "blocked", "done"])
def test_no_other_state_changes(case, state):
    store, client = case
    original = store.update("a", {"state": state}, session="owner", if_version=1)
    for action in ("complete", "restore"):
        assert client.post("/api/briefs/a/" + action, json={"if_version": 2}).status_code == 409
    assert store.get("a") == original
