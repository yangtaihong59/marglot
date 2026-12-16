"""个人批注连续创建、原位编辑与历史回放。"""
import json

import pytest

from marglot import cli
from test_pdf_annotations import builds  # noqa: F401
from test_pdf_evidence import HEADERS, QUOTE, client, literature  # noqa: F401

BASE = "/api/papers/demo"
NOTES = BASE + "/notes"
HISTORY = BASE + "/history"


@pytest.mark.parametrize("ref", [False, True])
def test_personal_edit(demo_cfg, tmp_path, builds, literature, ref, capsys):
    state = tmp_path / "state"
    route = BASE + ("/pdf/reference/evidence?bib=sample" if ref else "/pdf/en/annotations")
    with client(demo_cfg, state) as c:
        initial = c.get(route).json()
        fp = initial["fingerprint"]
        target = dict(bib="sample", fingerprint=fp) if ref else dict(lang="en", doc="main", fingerprint=fp)
        body = dict(action="edit", source="pdf", text="修改后", target=target)
        assert c.post(NOTES, json=dict(body, id="a")).status_code == 403
        c.headers.update(HEADERS)
        if ref:
            projected = initial["items"][0]
            assert "edit" not in projected["actions"]
            assert c.post(NOTES, json=dict(body, id=projected["id"], revision="x")).status_code == 403
        create = dict(action="create", original=QUOTE, page=1, kind="note", fingerprint=fp)
        item = c.post(route, json=dict(create, text="原文留言")).json()["items"][-1]
        second = c.post(route, json=dict(create, text="第二条")).json()["items"][-1]
        key = item["id"]
        assert second["id"] != key and "edit" in item["actions"]
        body.update(id=key, revision=item["revision"])
        assert c.post(NOTES, json=dict(body, text="   ")).status_code == 400
        assert c.post(NOTES, json=dict(body, target=dict(target, fingerprint="bad"))).status_code == 409
        assert c.post(route, json=dict(body, fingerprint=fp)).status_code == 400
        args = ["pdf-evidence", "reply", "--paper", "demo", "--config", str(demo_cfg.path),
                "--state-dir", str(state), "--fingerprint", fp, "--data", json.dumps(dict(id=key, text="已有回复"))]
        assert cli.main(args + (["--bib", "sample"] if ref else ["--lang", "en"])) == 0
        capsys.readouterr()
        assert c.post(NOTES, json=body).status_code == 409
        before = c.get(route).json()
        old = before["items"][-2]
        body.update(revision=old["revision"])
        response = c.post(NOTES, json=dict(body, original="禁止替换", author="agent", page=2))
        assert response.status_code == 200, response.text
        after = response.json()
        changed = after["items"][-2]
        assert after["items"][-1] == second
        assert after["tasks"] == before["tasks"]
        assert changed == dict(old, revision=changed["revision"], history=[
            dict(old["history"][0], text="修改后"), old["history"][1]])
        assert changed["revision"] != old["revision"]
        assert c.post(NOTES, json=body).status_code == 409
        assert c.post(NOTES, json=dict(body, action="delete")).status_code == 409
        assert "history_event" not in c.post(NOTES, json=dict(body, revision=changed["revision"])).json()
        undo = c.post(HISTORY, json=dict(id=after["history_event"]["id"], action="undo"))
        assert undo.status_code == 200, undo.text
        restored = c.get(route).json()["items"][-2]
        assert restored["history"] == old["history"] and restored["revision"] != old["revision"]
        assert c.post(HISTORY, json=dict(id=undo.json()["id"], action="redo")).status_code == 200
        latest = c.get(route).json()["items"][-2]
        assert latest["history"] == changed["history"]
        assert c.post(NOTES, json=dict(body, revision=latest["revision"], action="delete")).status_code == 200
        assert c.get(route).json()["items"] == [*initial["items"], second]


@pytest.mark.usefixtures("builds")
def test_reject_nonpersonal(demo_cfg, tmp_path):
    route = BASE + "/pdf/en/annotations"
    with client(demo_cfg, tmp_path / "state") as c:
        c.headers.update(HEADERS)
        fp = c.get(route).json()["fingerprint"]
        target = dict(doc="main", lang="en", fingerprint=fp)
        for kind in ("judge", "translate", "note"):
            row = c.post(route, json=dict(action="create", fingerprint=fp, original=QUOTE, kind=kind)).json()["items"][-1]
            if kind == "note":
                row = c.post(route, json=dict(action="close", fingerprint=fp, id=row["id"])).json()["items"][-1]
            assert "edit" not in row["actions"]
            body = dict(source="pdf", action="edit", target=target, id=row["id"], revision=row["revision"], text="修改")
            assert c.post(NOTES, json=body).status_code == 403
            assert c.get(route).json()["items"][-1] == row
