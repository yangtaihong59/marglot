"""手动领取和独立任务，旧请求不能覆盖新版本。"""

import json

from marglot import cli, mcp
from test_pdf_evidence import client, HEADERS

API = "/api/papers/demo/tasks"


def test_lifecycle(demo_cfg, tmp_path):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:
        assert c.get(API).json()["tasks"] == [] and not state.exists()
        c.headers.update(HEADERS)

        def post(op, row=None, code=200, **params):
            fields = {k: row[k] for k in ("id", "revision")} if row else {}
            r = c.post(API, json=dict(action=op, **fields, **params))
            assert r.status_code == code, r.text
            return r.json()

        post("route", type="review", assignee="agent1")
        t = post("create", title="补写", type="review", priority=3)
        assert t["assignee"] == "agent1" and t["status"] == "open"
        post("claim", t, assignee="other", code=409)
        w = post("claim", t, assignee="agent1")
        post("claim", t, assignee="agent1", code=409)
        w = post("progress", w, progress=30)
        w = post("block", w, text="缺原件")
        w = post("resume", w)
        w = post("pause", w)
        w = post("resume", w)
        w = post("claim", w, assignee="agent1")
        w = post("submit", w, text="待检查", artifacts=[w["ref"]])
        assert w["status"] == "review" and w["artifacts"]
        w = post("revise", w, text="再改")
        w = post("claim", w, assignee="agent1")
        w = post("submit", w, text="改完")
        w = post("confirm", w)
        assert w["status"] == "done"
        w = post("cancel", post("reopen", w))
        assert w["status"] == "cancelled" and len(w["history"]) == w["revision"]


def test_cli_and_mcp(demo_cfg, tmp_path, capsys):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:
        t = c.post(
            API, headers=HEADERS, json={"action": "create", "title": "翻译"}
        ).json()
    args = [
        "--config",
        str(demo_cfg.path),
        "--paper",
        "demo",
        "--state-dir",
        str(state),
    ]
    assert (
        cli.main(
            [
                "tasks",
                "claim",
                *args,
                "--id",
                t["id"],
                "--assignee",
                "qa",
                "--revision",
                "1",
            ]
        )
        == 0
    )
    claimed = json.loads(capsys.readouterr().out)
    assert claimed["status"] == "claimed"
    box = mcp.Toolbox(demo_cfg.path, state_dir=state)

    def call(op):
        data = dict(action=op, id=t["id"], assignee="qa", revision=2, text="已提交")
        return box.call(
            "system", dict(action="tasks", paper="demo", data=json.dumps(data))
        )

    assert call("confirm")["isError"]
    result = call("submit")
    assert not result["isError"], result
    assert json.loads(result["content"][0]["text"])["status"] == "review"


def test_expiry_and_notes(demo_cfg, tmp_path, monkeypatch):
    from datetime import timedelta
    from marglot import activity
    from marglot.store import Store

    state = tmp_path / "state"
    paper = demo_cfg.paper("demo")
    store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
    note = store.create(para_id="intro-01", text="请解释")
    store.submit_round()
    with client(demo_cfg, state, ()) as c:
        c.headers.update(HEADERS)
        (t,) = c.get(API).json()["tasks"]
        req = dict(
            action="claim", id=t["id"], revision=0, assignee="a", lease_seconds=30
        )
        assert c.post(API, json=req).status_code == 200
        store.accept(note["id"])
        (row,) = c.get(API).json()["tasks"]
        assert row["status"] == "claimed" and not row["expired"]
        now = activity.clock()
        monkeypatch.setattr(activity, "clock", lambda: now + timedelta(seconds=31))
        assert c.get(API).json()["tasks"][0]["expired"]
        assert (
            c.post(API, json=dict(req, revision=1, assignee="b")).json()["assignee"]
            == "b"
        )
        assert (
            c.post(API, json=dict(req, action="progress", revision=1)).status_code
            == 409
        )


def test_formal_board(demo_cfg, tmp_path, monkeypatch):
    """只看正式记录，任务和简报不互抄，不跨论文。"""
    from dataclasses import replace
    from marglot import notes
    from marglot.store import Store
    from marglot.briefs import BriefsStore, briefs_dir

    state = tmp_path / "state"
    paper = demo_cfg.paper("demo")
    second = tmp_path / "second"
    second.mkdir()
    demo_cfg.configured.append(replace(paper, id="second", dir=second))
    brief = BriefsStore(briefs_dir(demo_cfg))
    original = brief.set(
        "check", dict(title="核查", summary="报告结果"), session="agent-a"
    )
    path = API + "?formal=true"
    with client(demo_cfg, state, ()) as c:
        c.headers.update(HEADERS)
        assert c.get(path).json()["tasks"] == [] and not state.exists()
        store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
        store.create(para_id="intro-01", text="核查")
        store.submit_round()
        (candidate,) = c.get(API).json()["tasks"]
        assert candidate["revision"] == 0
        assert c.get(path).json()["tasks"] == []
        task = c.post(
            API,
            json=dict(
                action="create", title="核查", url="marglot:brief/check#field-summary"
            ),
        ).json()

        def apply(op, row, **kw):
            r = c.post(
                API, json=dict(action=op, id=row["id"], revision=row["revision"], **kw)
            )
            assert r.status_code == 200, r.text
            return r.json()

        before = {f: f.read_bytes() for f in state.rglob("*") if f.is_file()}
        with monkeypatch.context() as patch:
            patch.setattr(notes, "index", lambda *_a, **_k: 1 / 0)
            (current,) = c.get(path).json()["tasks"]
            assert (
                current["id"] == task["id"]
                and current["ref"]["identity"]["brief"] == "check"
            )
            assert current["ref"]["anchor"]["para"] == "field-summary"
            assert not c.get(path.replace("/demo/", "/second/")).json()["tasks"]
            assert c.get(path.replace("/demo/", "/unknown/")).status_code == 404
            assert {
                f: f.read_bytes() for f in state.rglob("*") if f.is_file()
            } == before
        claim = apply("claim", candidate, assignee="qa")
        assert {t["id"] for t in c.get(path).json()["tasks"]} == {
            claim["id"],
            task["id"],
        }
        review = apply("submit", apply("claim", task, assignee="qa"), text="初审")
        assert c.get(path + "&status=review").json()["tasks"] == [review]
        revised = apply("revise", review, text="请复验")
        again = apply("submit", apply("claim", revised, assignee="qa"), text="复验完成")
        done = apply("confirm", again)
        assert c.get(path + "&status=done").json()["tasks"] == [done]
        assert brief.get("check") == original
        assert not (state / "second").exists()
