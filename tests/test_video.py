"""只用临时 demo 与伪造头测试容器传输，真实播放另见浏览器测试。"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.server import create_app

BASE = "/api/papers/demo/video"
DATA = b"\0\0\0\x18ftypisom" + bytes(range(256)) * 2
HEADERS = {"X-Paper-Review": "1"}


@pytest.fixture
def video(demo_cfg, tmp_path):
    folder = demo_cfg.paper("demo").dir / "video/out"
    folder.mkdir(parents=True)
    path = folder / "sample.mp4"
    path.write_bytes(DATA)
    app = create_app(demo_cfg, "demo", tmp_path, plugin_table={"enable": ["video-review"]})
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, path


def test_opt_in(demo_cfg, tmp_path):
    client = TestClient(create_app(demo_cfg, "demo", tmp_path), base_url="http://127.0.0.1")
    assert client.get(BASE).status_code == 404
    assert "video.js" not in client.get("/").text
    assert not (tmp_path / "demo/video").exists()


def test_limits(video, tmp_path):
    client, path = video
    (tmp_path / "outside.mp4").write_bytes(DATA)
    (path.parent / "hidden.mp4").symlink_to(tmp_path / "outside.mp4")
    (path.parent.parent / "bad").symlink_to(tmp_path)
    (path.parent / "invalid.mp4").write_text("not video")
    assert len(client.get(BASE).json()["versions"]) == 1
    assert client.get("/api/papers/_briefs/video").status_code == 404
    assert client.post(BASE, json={"path": "video/out/sample.mp4"}).status_code == 403
    for bad in ("https://test/video.mp4", str(path), "video/../outside.mp4", "video/out/hidden.mp4",
                "video/bad/outside.mp4", "video/out/invalid.mp4", "video/.hidden/a.mp4", "video/a.webm"):
        assert client.post(BASE, json={"path": bad}, headers=HEADERS).status_code == 400
    (path.parent.parent / "custom.mp4").write_bytes(DATA)
    added = client.post(BASE, json={"path": "video/custom.mp4"}, headers=HEADERS).json()
    assert added["added"] and len(client.get(BASE).json()["versions"]) == 2


def test_range(video):
    client, _ = video
    url = BASE + "/" + client.get(BASE).json()["versions"][0]["id"] + "/media"
    assert client.get(url).content == DATA
    assert int(client.head(url).headers["content-length"]) == len(DATA)
    for value, expected in [("0-0", DATA[:1]), ("12-", DATA[12:]), ("-3", DATA[-3:]), ("44-999", DATA[44:])]:
        res = client.get(url, headers={"Range": "bytes=" + value})
        assert res.status_code == 206 and res.content == expected
        assert res.headers["accept-ranges"] == "bytes"
        assert res.headers["content-range"].endswith("/" + str(len(DATA)))
    for value in ("999-", "9-5", "-0", "1-3,6-10", "-", "abc"):
        res = client.get(url, headers={"Range": "bytes=" + value})
        assert res.status_code == 416 and res.headers["content-range"] == f"bytes */{len(DATA)}"


def test_threads_and_versions(video, tmp_path, capsys):
    client, path = video
    config = tmp_path / "config.toml"
    with config.open("a") as f:
        f.write('\n[plugins]\nenable=["video-review"]\n')

    def command(*args):
        code = cli.main(["video", "--config", str(config), "--state-dir", str(tmp_path), "--paper", "demo", *args])
        assert code == 0
        return json.loads(capsys.readouterr().out)

    version = command("list")["versions"][0]["id"]
    url = BASE + "/" + version
    data = {"start": 1.25, "end": 2.3, "text": "调整画面",
            "marks": [{"kind": "rect", "x": 0, "y": .1, "u": .3, "v": 1}]}
    for bad in ({"start": -1}, {"start": True}, {"end": 1}, {"text": " "}, {"marks": [{}]},
                {"frame": "invalid"}, {"marks": [{**data["marks"][0], "v": 1.1}]}):
        assert client.post(url + "/notes", headers=HEADERS, json=data | bad).status_code == 400
    note = client.post(url + "/notes", headers=HEADERS, json=data).json()
    assert command("list", "--version", version)["notes"] == [note]
    args = ("reply", "--version", version, "--note", note["id"], "--text", "调整完成")
    assert command(*args)["status"] == "replied"
    thread = url + "/notes/" + note["id"]

    def respond(action):
        return client.post(thread, headers=HEADERS, json={"action": action}).json()["status"]

    assert respond("revise") == "open"
    assert command(*args)["status"] == "replied"
    assert respond("accept") == "closed"
    assert respond("reopen") == "replied"
    path.write_bytes(DATA[:-1] + b"x")
    assert client.get(url + "/media").status_code == 400
    assert client.post(url + "/notes", headers=HEADERS, json=data).status_code == 400
    new, old = client.get(BASE).json()["versions"]
    assert new["available"] and not old["available"] and old["id"] == version
    assert client.get(BASE + "/" + new["id"] + "/notes").json()["notes"] == []
    assert client.post(BASE + "/" + new["id"] + "/notes/" + note["id"], headers=HEADERS,
                       json={"action": "accept"}).status_code == 404
    assert len(client.get(url + "/notes").json()["notes"][0]["history"]) == 5
