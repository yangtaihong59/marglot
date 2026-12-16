from datetime import timedelta

from marglot import activity
from marglot.plugins import Plugin
from marglot.store import Store
from test_pdf_evidence import HEADERS, client

API = "/api/papers/demo/notifications"
TASK = "/api/papers/demo/tasks"


def test_notifications(demo_cfg, tmp_path, monkeypatch):
    state = tmp_path / "state"
    changed = []
    plugin = Plugin(
        "listener",
        "1",
        "",
        lambda ctx: ctx.on(
            "activity.changed",
            lambda pid, change: changed.append((pid, change["action"])),
        ),
    )
    with client(demo_cfg, state, (), plugin) as c:
        assert not c.get(API).json()["items"] and not state.exists()
        assert c.post(API, json={"action": "read_all"}).status_code == 403
        c.headers.update(HEADERS)
        paper = demo_cfg.paper("demo")
        store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
        note = store.create(para_id="intro-01", text="查一下")
        store.submit_round()
        for ws in ("default", 5):
            response = c.post(
                API,
                json=dict(action="settings", settings={"reply": True}, workspace=ws),
            )
            assert response.json()["settings"]["reply"]
        store.reply(note["id"], "replied", "已查")
        (reply,) = c.get(API).json()["items"]
        assert reply["text"] == "已查"

        def send(action, **args):
            r = c.post(API, json=dict(action=action, **args))
            assert r.status_code == 200, r.text
            return r.json()

        assert send("read", id=reply["id"], workspace=5)["unread"] == 0
        assert c.get(API).json()["unread"] == 1
        assert send("later", id=reply["id"], seconds=30)["unread"] == 0
        now = activity.clock()
        monkeypatch.setattr(activity, "clock", lambda: now + timedelta(seconds=40))
        assert c.get(API).json()["unread"] == 1
        row = {}

        def step(op, **args):
            values = {k: row[k] for k in ("id", "revision") if k in row}
            r = c.post(TASK, json=dict(action=op, **values, **args))
            assert r.status_code == 200, r.text
            row.update(r.json())

        step("create", title="检查")
        step("claim", assignee="qa")
        step("progress", progress=10)
        assert len(c.get(API).json()["items"]) == 1
        step("block", text="需要材料")
        first = c.get(API).json()["items"][0]
        assert first["category"] == "blocked" and changed[-1] == ("demo", "block")
        step("resume")
        step("claim", assignee="qa")
        step("submit", text="已交")
        items = c.get(API).json()["items"]
        assert len(items) == 2 and items[0]["category"] == "review"
        assert c.post(API, json=dict(action="read", id=first["id"])).status_code == 409
        assert send("settings", settings={"reply": False})["unread"] == 1
        assert send("read_all")["unread"] == 0
    with client(demo_cfg, state, ()) as c:
        assert c.get(API).json()["unread"] == 0
        assert len(c.get(API + "?workspace=5").json()["items"]) == 2


def test_quiet_defaults_and_storage(demo_cfg, tmp_path, monkeypatch):
    from marglot import notes

    state = tmp_path / "state"
    paper = demo_cfg.paper("demo")
    store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
    old = store.create(para_id="intro-01", text="普通请求")
    store.submit_round()
    store.reply(old["id"], "replied", "旧回复")
    with client(demo_cfg, state, ()) as c:
        c.headers.update(HEADERS)
        with monkeypatch.context() as patch:
            patch.setattr(notes, "index", lambda *_: 1 / 0)
            info = c.get(API).json()
            assert info["settings"] == dict(
                reply=False, task=False, decision=True, review=True, blocked=True
            )
            assert not info["items"] and info["unread"] == 0
            ai = store.create(para_id="intro-02", text="请确认取值", author="Model A")
            (event,) = c.get(API).json()["items"]
            assert event["category"] == "decision" and event["text"] == "请确认取值"
            c.post(API, json=dict(action="read", id=event["id"]))
            assert not c.get(API).json()["unread"]
            assert c.get(API + "?workspace=3").json()["unread"] == 1
            store.followup(ai["id"], "同意")
            assert not c.get(API).json()["items"]
            assert not c.get(API + "?workspace=3").json()["items"]

        def toggle(value):
            return c.post(
                API, json=dict(action="settings", settings=dict(reply=value))
            ).json()

        assert not toggle(True)["items"]
        new = store.create(para_id="intro-03", text="新请求")
        store.submit_round()
        store.reply(new["id"], "replied", "新答复")
        (hit,) = c.get(API).json()["items"]
        assert hit["category"] == "reply" and hit["text"] == "新答复"
        assert not c.get(API + "?workspace=3").json()["items"]
        c.post(API, json=dict(action="later", id=hit["id"], seconds=60))
        assert not toggle(False)["items"]
        after = toggle(True)
        assert after["unread"] == 0 and after["items"][0]["later"]
        store.accept(new["id"])
        assert c.get(API).json()["items"][0]["id"] == hit["id"]


def test_old_preferences_and_duplicate_assignment(demo_cfg, tmp_path):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:
        reg = c.app.state.registry
        c.headers.update(HEADERS)
        legacy = dict(reply=True, task=True, review=False, blocked=True)
        with activity.edit(reg, "demo") as data:
            data["inboxes"] = {
                "default": {"settings": legacy},
                "1": {"settings": {"reply": True}},
            }
        assert c.get(API).json()["settings"] == dict(
            reply=False, task=False, decision=True, blocked=True, review=False
        )
        assert c.get(API + "?workspace=1").json()["settings"]["reply"]
        c.post(API, json=dict(action="settings", settings={"task": True}))
        assert (
            activity.snapshot(reg, "demo")["inboxes"]["default"]["settings"] == legacy
        )
        task = {}

        def step(action, **kw):
            fields = {k: task[k] for k in ("id", "revision") if k in task}
            res = c.post(TASK, json=dict(action=action, **fields, **kw))
            assert res.status_code == 200, res.text
            task.update(res.json())

        step("create", title="核查")
        step("claim", assignee="worker")
        step("progress", progress=20)
        assert not c.get(API).json()["items"]
        step("block", text="缺数据")
        (event,) = c.get(API).json()["items"]
        assert event["category"] == "blocked"
        c.post(API, json=dict(action="read", id=event["id"]))
        step("assign", assignee="other")
        assert c.get(API).json()["unread"] == 0
        assert c.get(API).json()["items"][0]["id"] == event["id"]
        step("resume")
        assert c.get(API).json()["items"][0]["category"] == "task"
        assert not c.get(API + "?workspace=1").json()["items"]
        response = c.post(
            API, json=dict(action="settings", workspace=1, settings={"task": True})
        )
        assert not response.json()["items"]
        step("pause")
        assert c.get(API + "?workspace=1").json()["unread"] == 1
        assert not c.get(API + "?workspace=2").json()["items"]
