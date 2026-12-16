"""共用批注目录和分发，临时样稿、旧接口和只读约束。"""
from __future__ import annotations

import json

import pytest

from marglot import cli
from marglot.plugins import Plugin, PluginError, PluginHost
from test_pdf_annotations import builds  # noqa: F401
from test_pdf_evidence import HEADERS, QUOTE, client, literature  # noqa: F401
from test_video import DATA

BASE = "/api/papers/demo"
API = BASE + "/notes"


@pytest.mark.usefixtures("builds", "literature")
def test_three_sources(demo_cfg, tmp_path):
    root = demo_cfg.paper("demo").dir
    folder = root / "video/out"
    folder.mkdir(parents=True)
    (folder / "sample.mp4").write_bytes(DATA)
    state = tmp_path / "state"

    def snapshot():
        return {p.relative_to(state): p.read_bytes() for p in state.rglob("*") if p.is_file()}

    with client(demo_cfg, state, ("video-review", "evidence")) as c:
        before = snapshot()
        view = c.get(API).json()
        assert set(view["sources"]) == {"doc", "video", "pdf"}
        assert not view["items"] and not view["tasks"] and snapshot() == before
        assert c.post(API, json={"source": "doc", "action": "create"}).status_code == 403
        c.headers.update(HEADERS)

        def do(source, action, **kw):
            result = c.post(API, json=dict(source=source, action=action, **kw))
            assert result.status_code == 200, result.text
            return result.json()

        note = do("doc", "create", target={"doc": "main"}, text="正文", para_id="intro-01", author="agent")
        assert note["author"] == "user"
        aid = note["id"]
        assert do("doc", "edit", id=aid, text="正文改")["text"] == "正文改"
        assert do("doc", "followup", id=aid, text="追问")["followup"]["parent_id"] == aid
        assert c.post(BASE + "/rounds/submit", json={}).status_code == 200
        assert c.post(API, json=dict(source="doc", action="edit", id=aid, text="禁止")).status_code == 409
        version = c.get(BASE + "/video").json()["versions"][0]["id"]
        video = {"version": version}
        vid = do("video", "create", target=video, start=12.3, text="节奏")["id"]
        assert do("video", "reply", id=vid, target=video, text="再看", author="agent")["status"] == "open"
        target = dict(lang="en", doc="main", fingerprint=c.get(BASE+"/pdf/en/annotations").json()["fingerprint"])
        item = do("pdf", "create", target=target, original=QUOTE, kind="judge", text="核对")["items"][0]
        before = snapshot()
        view = c.get(API+"?pending=true").json()
        assert len(view["tasks"]) == len(view["items"]) == 3, view
        assert not view["unavailable"] and snapshot() == before
        for row in view["items"]:
            assert row["history"] and row["location"] and "close" in row["actions"]
            do(row["source"], "close", id=row["id"], target=row["target"])
        assert c.get(API+"?pending=true").json()["tasks"] == []
        assert len(c.get(API+"?closed=true").json()["items"]) == 3
        assert c.get(BASE+"/annotations").json()["annotations"][0]["status"] == "closed"
        assert c.get(BASE+"/video/"+version+"/notes").json()["notes"][0]["status"] == "closed"
        for row in view["items"]:
            do(row["source"], "reopen", id=row["id"], target=row["target"])
        assert len(c.get(API+"?pending=true").json()["tasks"]) == 3
        assert c.get(API+"?source=pdf").json()["items"][0]["id"] == item["id"]
        for source in ("doc", "pdf"):
            assert c.post(API, json=dict(source=source, action="reply", id=aid, text="禁止")).status_code == 400
    with client(demo_cfg, state, (), disable=("pdf-view",)) as c:
        assert c.get(API).json()["sources"] == ["doc"]
        assert c.get(API+"?source=pdf").status_code == 404
        assert c.post(API, json=dict(source="video", action="close", id=vid), headers=HEADERS).status_code == 404


@pytest.mark.usefixtures("literature")
def test_pdf_close(demo_cfg, tmp_path, capsys):
    state = tmp_path / "state"
    route = BASE + "/pdf/reference/evidence?bib=sample"

    def tasks():
        assert cli.main(["pdf-evidence", "tasks", "--paper", "demo", "--config", str(demo_cfg.path),
                         "--state-dir", str(state)]) == 0
        return json.loads(capsys.readouterr().out)["tasks"]

    with client(demo_cfg, state) as c:
        c.headers.update(HEADERS)
        data = c.get(route).json()
        target = dict(bib="sample", fingerprint=data["fingerprint"])
        key = data["items"][0]["id"]

        def post(action):
            r = c.post(route, json=dict(id=key, action=action, fingerprint=target["fingerprint"], text="追问"))
            assert r.status_code == 200
            return r.json()["items"][0]

        assert not post("agree")["closed"]
        assert post("question")["pending"]
        waiting = tasks()
        assert len(waiting) == 2
        closed = post("close")
        assert closed["closed"] and not closed["pending"] and post("close") == closed
        assert [t["kind"] for t in tasks()] == ["summary"]
        assert [t["kind"] for t in c.get(API).json()["tasks"]] == ["summary"]
        assert c.post(API, json=dict(source="pdf", target=target, action="question", id=key, text="不应写入")).status_code == 400
        assert post("reopen")["pending"] and tasks() == waiting


def test_source_registration():
    def setup(ctx):
        ctx.add_note_source("demo", actions=(), scan=lambda *_: [], dispatch=lambda *_: None)

    with pytest.raises(PluginError, match="重名"):
        PluginHost([Plugin("one", "1", "", setup), Plugin("two", "1", "", setup)])


def test_legacy_without_migration(demo_cfg, tmp_path):
    import sqlite3

    paper = demo_cfg.paper("demo")
    db = paper.state_dir(tmp_path) / "annotations.sqlite"
    db.parent.mkdir()
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE annotations(id, paper, para_id, lang, quote, text, status, round)")
        conn.execute("INSERT INTO annotations VALUES (1, ?, 'intro-01', 'en', 'A', 'old', 'declined', 1)", (paper.name,))
    conn.close()
    before = db.read_bytes()
    with client(demo_cfg, tmp_path, ()) as c:
        note, = c.get(API).json()["items"]
        assert note["status"] == "replied" and note["history"][0]["declined"]
        assert note["target"] == {"doc": "main"}
    assert db.read_bytes() == before and list(db.parent.iterdir()) == [db]
