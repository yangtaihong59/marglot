"""合成论文构建文件，验证两类 PDF 共用批注、任务和定位，隔离文档与版本。"""
from __future__ import annotations

import json
import os

import pytest

from marglot import cli
from test_pdf_evidence import HEADERS, QUOTE, client, pdf

BASE = "/api/papers/demo/pdf"
API = BASE + "/en/annotations"
RECT = dict(x=.1, y=.1, w=.6, h=.025, page=1)


@pytest.fixture
def builds(demo_cfg):
    root = demo_cfg.paper("demo").manuscript
    (root / "supplementary.tex").write_text("\\documentclass{article}\n\\begin{document}S\\end{document}")
    for name in ("build/main.pdf", "zh/build/main.pdf", "build/supplementary.pdf"):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(pdf([[QUOTE]]))
    return root / "build/main.pdf"


def test_isolate_language_and_doc(demo_cfg, tmp_path, builds):
    with client(demo_cfg, tmp_path / "state", (), disable=("evidence",)) as http:
        files = http.get(BASE).json()
        assert files["annotations"] is True
        data = http.get(API).json()
        assert data["version"] == next(f["version"] for f in files["files"] if f["lang"] == "en" and f["doc"] == "main")
        assert data["items"] == data["tasks"] == [] and "summary" not in data and "bib" not in data
        create = dict(action="create", original=QUOTE, text="这里是否妥当？", fingerprint=data["fingerprint"])
        assert http.post(API, json=create).status_code == 403
        assert http.post(API, json=dict(create, kind="evidence"), headers=HEADERS).status_code == 400
        note = http.post(API, json=create, headers=HEADERS).json()
        item, = note["items"]
        assert item["kind"] == "note" and item["history"][0]["text"] == create["text"]
        assert item["source"] == dict(doc="main", lang="en", page=None) and not note["tasks"]
        for url in (BASE + "/zh/annotations", API + "?doc=supp"):
            other = http.get(url).json()
            assert other["fingerprint"] == data["fingerprint"] and other["items"] == []
            assert http.post(url, json=dict(create, action="agree", id=item["id"]), headers=HEADERS).status_code == 400
        assert http.get(API, params={"doc": "../../main"}).status_code == 404
        assert http.get(BASE + "/fr/annotations").status_code == 422
        assert http.get(BASE + "/zh/annotations?doc=supp").status_code == 404
        builds.rename(tmp_path / "outside.pdf")
        builds.symlink_to(tmp_path / "outside.pdf")
        assert http.get(API).status_code == 404


def test_rebuild(demo_cfg, tmp_path, builds):
    with client(demo_cfg, tmp_path / "state", ()) as http:
        before = http.get(API).json()
        create = dict(action="create", original=QUOTE, fingerprint=before["fingerprint"], page=1, rects=[RECT])
        item, = http.post(API, json=create, headers=HEADERS).json()["items"]
        assert item["location"] == "manual"
        stat = builds.stat()
        old = builds.read_bytes()
        builds.write_bytes(old.replace(b"samples", b"objects"))
        os.utime(builds, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        missing = http.get(API).json()
        assert missing["version"] != before["version"]
        changed, = missing["items"]
        assert not changed["rects"] and changed["location"] == "missing" and changed["from_previous_build"]
        assert http.post(API, json=create, headers=HEADERS).status_code == 409
        builds.write_bytes(pdf([["A new page."], ["Our method compares", "multiple samples."]]))
        moved, = http.get(API).json()["items"]
        assert moved["id"] == item["id"] and moved["page"] == 2 and len(moved["rects"]) == 2
        assert moved["location"] == "matched" and moved["source"]["page"] == 1
        builds.write_bytes(pdf([[QUOTE], [QUOTE]]))
        repeated = http.get(API).json()
        stale, = repeated["items"]
        assert stale["location"] == "ambiguous" and not stale["rects"]
        locate = dict(action="locate", fingerprint=repeated["fingerprint"], id=item["id"], rects=[dict(RECT, page=2)])
        fixed, = http.post(API, json=locate, headers=HEADERS).json()["items"]
        assert fixed["page"] == 2 and fixed["location"] == "manual" and not fixed.get("from_previous_build")
        assert http.get(API).json()["items"] == [fixed]


def test_agent(demo_cfg, tmp_path, builds, capsys):
    state = tmp_path / "state"

    def command(action, *args, code=0):
        result = cli.main(["pdf-evidence", action, "--config", str(demo_cfg.path), "--paper", "demo",
                           "--state-dir", str(state), *args])
        logs = capsys.readouterr()
        assert result == code, logs.err
        return json.loads(logs.out) if code == 0 else logs.err

    with client(demo_cfg, state, ()) as http:
        fp = http.get(API).json()["fingerprint"]
        create = dict(action="create", original=QUOTE, fingerprint=fp, kind="translate")
        item, = http.post(API, json=create, headers=HEADERS).json()["items"]
        for kind in ("judge", "explain"):
            req = dict(action="request", id=item["id"], fingerprint=fp, kind=kind)
            assert http.post(API, json=req, headers=HEADERS).status_code == 200
    target = ("--lang", "en", "--doc", "main")
    assert command("tasks", "--lang", "zh") == command("tasks", "--bib", "sample") == {"tasks": []}
    assert command("tasks") == command("tasks", *target)
    builds.write_bytes(pdf([["New first page."], [QUOTE]]))
    tasks = command("tasks")["tasks"]
    assert {t["kind"] for t in tasks} == {"translate", "judge", "explain"}
    assert all(t["doc"] == "main" and t["lang"] == "en" and "bib" not in t for t in tasks)
    new = command("show", *target, "--page", "2")
    assert new["page_text"] == QUOTE and new["fingerprint"] == tasks[0]["fingerprint"] != fp
    reply = dict(id=item["id"], translation="比较不同样本。", verdict="partial", reason="有限定", text="请说明样本。")
    assert "版本" in command("reply", *target, "--fingerprint", fp, "--data", json.dumps(reply), code=2)
    write = (*target, "--fingerprint", new["fingerprint"], "--data")
    assert "task" in command("reply", *write, json.dumps(reply), code=2)
    for task in tasks:
        command("reply", *write, json.dumps(dict(reply, task=task["id"])))
    assert command("tasks") == {"tasks": []}
    assert "摘要" in command("summary", *write, "{}", code=2)
    command("annotate", *write, json.dumps({"original": QUOTE, "page": 2, "text": "已核对"}))
    with client(demo_cfg, state, ()) as http:
        first, second = http.get(API).json()["items"]
        assert first["translation"] == reply["translation"] and first["verdict"] == "partial"
        assert second["kind"] == "note" and second["history"][0]["author"] == "agent"
