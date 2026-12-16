"""真实双来源批注、并发保护和可逆删除。"""
import json

import pytest

from marglot import cli
from test_pdf_annotations import builds  # noqa: F401
from test_pdf_evidence import client, literature, QUOTE, HEADERS  # noqa: F401

BASE = "/api/papers/demo"
API = BASE + "/notes"


@pytest.mark.parametrize("ref", [False, True])
def test_pdf_delete(demo_cfg, tmp_path, builds, literature, ref, capsys):
    state = tmp_path / "state"
    route = BASE + ("/pdf/reference/evidence?bib=sample" if ref else "/pdf/en/annotations")
    with client(demo_cfg, state) as c:
        original = c.get(route).json()
        fp = original["fingerprint"]
        target = dict(bib="sample", fingerprint=fp) if ref else dict(lang="en", doc="main", fingerprint=fp)
        payload = dict(source="pdf", action="delete", target=target)
        c.headers.update(HEADERS)
        if ref:
            evidence = original["items"][0]
            assert "delete" not in evidence["actions"]
            assert c.post(API, json=dict(payload, id=evidence["id"], revision="x")).status_code == 403
        create = dict(action="create", original=QUOTE, page=1, kind="translate", text="请翻译", fingerprint=fp)
        item = c.post(route, json=create).json()["items"][-1]
        key = item["id"]
        payload.update(id=key, revision=item["revision"])
        assert c.post(API, json=payload, headers={"X-Paper-Review": ""}).status_code == 403
        assert c.post(route, json=dict(payload, fingerprint=fp)).status_code == 400
        args = ["pdf-evidence", "reply", "--paper", "demo", "--config", str(demo_cfg.path),
                "--state-dir", str(state), "--fingerprint", fp, "--data", json.dumps(dict(id=key, translation="译文"))]
        assert cli.main(args + (["--bib", "sample"] if ref else ["--lang", "en"])) == 0
        capsys.readouterr()
        assert c.post(API, json=payload).status_code == 409
        data = c.post(route, json=dict(action="request", kind="judge", id=key, fingerprint=fp, text="请核查")).json()
        snapshot = data["items"][-1]
        payload.update(revision=snapshot["revision"])
        assert c.post(API, json=dict(payload, target=dict(target, fingerprint="0"*64))).status_code == 409
        response = c.post(API, json=payload)
        assert response.status_code == 200, response.text
        deleted = response.json()
        assert deleted["items"] == original["items"]
        assert all(t["item"] != key for t in deleted["tasks"])
        assert all(r["id"] != key for r in c.get(API).json()["items"])
        assert c.post(API, json=payload).status_code == 409
        assert c.post(API, json=dict(payload, action="restore")).status_code == 400
        history = BASE + "/history"
        undo = dict(id=deleted["history_event"]["id"], action="restore")
        result = c.post(history, json=undo)
        assert result.status_code == 200, result.text
        assert c.post(history, json=undo).status_code == 409
        restored = c.get(route).json()
        row = restored["items"][-1]
        assert snapshot == dict(row, revision=snapshot["revision"])
        assert restored["tasks"] == data["tasks"]
        assert c.post(API, json=payload).status_code == 409
        redo = dict(id=result.json()["id"], action="redo")
        assert c.post(history, json=redo).status_code == 200
        assert c.get(route).json()["items"] == original["items"]


def test_claimed_task_visibility(demo_cfg, tmp_path, builds):
    state = tmp_path / "state"
    search = BASE + "/search"
    tasks = BASE + "/tasks"
    inbox = BASE + "/notifications"
    with client(demo_cfg, state, ("search",)) as c:
        c.headers.update(HEADERS)
        route = BASE + "/pdf/en/annotations"
        fp = c.get(route).json()["fingerprint"]
        create = dict(action="create", original=QUOTE, page=1, kind="judge", text="独特旁注请求", fingerprint=fp)
        row = c.post(route, json=create).json()["items"][0]
        note, = c.get(API).json()["items"]
        task, = c.get(tasks).json()["tasks"]
        def change(action, task):
            result = c.post(tasks, json=dict(id=task["id"], revision=task["revision"], assignee="agent1",
                                             action=action, text="请补材料"))
            assert result.status_code == 200, result.text
            return result.json()
        blocked = change("block", change("claim", task))
        assert c.get(inbox).json()["items"]
        def search_count():
            assert c.post(search + "/rebuild").status_code == 200
            return c.get(search, params={"q": "独特旁注请求"}).json()["total"]
        assert search_count() > 0
        payload = dict(source="pdf", action="delete", target=note["target"], id=row["id"], revision=row["revision"])
        response = c.post(API, json=payload).json()
        assert not c.get(tasks).json()["tasks"] and not c.get(tasks+"?formal=true").json()["tasks"]
        assert not c.get(inbox).json()["items"]
        assert c.post(tasks, json=dict(id=blocked["id"], action="resume", revision=blocked["revision"])).status_code == 404
        assert not search_count()
        undo = dict(id=response["history_event"]["id"], action="restore")
        assert c.post(BASE+"/history", json=undo).status_code == 200
        assert c.get(tasks).json()["tasks"][0]["status"] == "blocked"
        assert c.get(inbox).json()["items"] and search_count() > 0


def test_restore_requires_original_version(demo_cfg, tmp_path, builds):
    api = BASE + "/pdf/en/annotations"
    state = tmp_path / "state"
    with client(demo_cfg, state) as c:
        c.headers.update(HEADERS)
        fp = c.get(api).json()["fingerprint"]
        key = c.post(api, json=dict(action="create", original=QUOTE, text="示例", fingerprint=fp)).json()["items"][0]["id"]
        item = c.post(api, json=dict(action="close", id=key, fingerprint=fp)).json()["items"][0]
        target = dict(lang="en", doc="main", fingerprint=fp)
        payload = dict(source="pdf", action="delete", target=target, id=key, revision=item["revision"])
        event = c.post(API, json=payload).json()["history_event"]
    raw = builds.read_bytes()
    builds.write_bytes(raw.replace(b"samples", b"objects"))
    with client(demo_cfg, state) as c:
        c.headers.update(HEADERS)
        undo = dict(id=event["id"], action="restore")
        assert c.post(BASE+"/history", json=undo).status_code == 409
        assert not c.get(api).json()["items"]
        builds.write_bytes(raw)
        assert c.post(BASE+"/history", json=undo).status_code == 200
        assert c.get(api).json()["items"][0]["closed"] is True
