from test_pdf_evidence import client, HEADERS, QUOTE
from test_pdf_annotations import builds  # noqa: F401
from test_video import DATA
from marglot.store import Store
from marglot.plugins import PluginHost, Plugin, PluginError
import pytest

BASE = "/api/papers/demo"
API = BASE + "/history"


def test_timeline(demo_cfg, tmp_path):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:
        assert c.get(API).json()["events"] == [] and not state.exists()
        c.headers.update(HEADERS)
        path = BASE + "/annotations"
        note = c.post(path, json=dict(para_id="intro-01", text="初稿")).json()
        url = path + "/" + str(note["id"])

        def update(text):
            assert c.patch(url, json=dict(text=text)).status_code == 200
            return next(
                e
                for e in c.get(API, params=dict(url="marglot:note/demo/1")).json()[
                    "events"
                ]
                if e["actions"]
            )

        def perform(action, e, status=200):
            r = c.post(API, json=dict(action=action, id=e["id"]))
            assert r.status_code == status, r.text
            return r.json()

        def view():
            return c.get(path).json()["annotations"]

        first = update("更新")
        rev = perform("undo", first)
        assert view()[0]["text"] == "初稿"
        perform("redo", rev)
        assert view()[0]["text"] == "更新"
        old = update("再改")
        new = update("又改")
        perform("undo", old, 409)
        assert c.delete(url).json()["history_event"]["actions"] == ["restore"]
        assert not view()
        deleted = next(e for e in c.get(API).json()["events"] if e["actions"])
        perform("undo", new, 409)
        r = perform("restore", deleted)
        assert view()[0]["text"] == "又改" and view()[0]["id"] == note["id"]
        r = perform("redo", r)
        assert not view()
        perform("restore", r)
        e = update("竞争")
        paper = demo_cfg.paper("demo")
        store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
        store.update(note["id"], text="来自另一窗口")
        perform("undo", e, 409)
        assert view()[0]["text"] == "来自另一窗口"
        assert c.delete(url).json()["history_event"]["actions"] == ["restore"]
        deleted = next(e for e in c.get(API).json()["events"] if e["actions"])
        store.create(para_id="intro-02", text="另一个批注")
        store.submit_round()
        perform("restore", deleted, 409)


@pytest.mark.usefixtures("builds")
def test_cross_source(demo_cfg, tmp_path):
    folder = demo_cfg.paper("demo").dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "sample.mp4").write_bytes(DATA)
    state = tmp_path / "state"
    with client(demo_cfg, state, ("video-review",)) as c:
        c.headers.update(HEADERS)

        def post(s, a, **kw):
            r = c.post(BASE + "/notes", json=dict(source=s, action=a, **kw))
            assert r.status_code == 200, r.text
            if a == "close":
                assert r.json()["history_event"]["actions"] == ["undo"]

        version = c.get(BASE + "/video").json()["versions"][0]["id"]
        post("video", "create", target=dict(version=version), start=2, text="视频")
        target = dict(
            lang="en",
            doc="main",
            fingerprint=c.get(BASE + "/pdf/en/annotations").json()["fingerprint"],
        )
        post("pdf", "create", target=target, original=QUOTE, kind="judge", text="验证")
        post("doc", "create", para_id="intro-01", text="正文")
        rows = c.get(BASE + "/notes").json()["items"]
        assert len(rows) == 3
        for row in rows:
            post(row["source"], "close", id=row["id"], target=row["target"])
        events = [e for e in c.get(API).json()["events"] if e["actions"]]
        assert len(events) == 3
        for e in events:
            resp = c.post(API, json=dict(action="undo", id=e["id"]))
            assert resp.status_code == 200, resp.text
        assert not c.get(BASE + "/notes?closed=true").json()["items"]
    with client(demo_cfg, state, (), disable=("pdf-view",)) as c:
        assert {e["source"] for e in c.get(API).json()["events"]} == {"doc"}


def test_history_provider():
    def setup(ctx):
        ctx.add_history_source("extra", scan=lambda *_: [])

    with pytest.raises(PluginError):
        PluginHost([Plugin("one", "1", "", setup), Plugin("two", "1", "", setup)])
