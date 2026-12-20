"""服务端：只绑定本机回环地址、Host 头校验、写操作的请求头、白名单与图片编号。"""

from __future__ import annotations

import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from marglot import cli, gitinfo
from marglot.ext.diff_rounds import sync_tags_for
from marglot.server import check_host, create_app, server_config

HEADERS = {"X-Paper-Review": "1"}


@pytest.fixture(scope="module")
def client(cfg, tmp_path_factory):
    app = create_app(cfg, "example", tmp_path_factory.mktemp("server-state"))
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        yield c


def test_index_and_papers(demo_cfg, tmp_path):
    """论文清单：登记的在前、自动发现的在后（用固定的虚构稿件仓库，不受主 checkout 里新增论文目录的影响）。"""
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state"), base_url="http://127.0.0.1")
    assert client.get("/").status_code == 200
    data = client.get("/api/papers").json()
    assert data["default"] == "demo"
    assert [(p["id"], p["source"]) for p in data["papers"]] == [("demo", "config"), ("2026-demo-notes", "discovered")]


def test_host_header_must_be_loopback(client):
    assert client.get("/api/papers", headers={"Host": "evil.example.com"}).status_code == 403
    assert client.get("/api/papers", headers={"Host": "localhost:9000"}).status_code == 200
    assert client.get("/api/papers", headers={"Host": "[::1]:8790"}).status_code == 200


def test_writes_require_custom_header(client):
    body = {"para_id": "res-01", "lang": "en", "category": "措辞", "text": "x"}
    assert client.post("/api/papers/example/annotations", json=body).status_code == 403
    created = client.post("/api/papers/example/annotations", json=body, headers=HEADERS)
    assert created.status_code == 200
    aid = created.json()["id"]
    assert client.patch(f"/api/papers/example/annotations/{aid}", json={"text": "y"}, headers=HEADERS).json()["text"] == "y"
    assert client.delete(f"/api/papers/example/annotations/{aid}").status_code == 403
    assert client.delete(f"/api/papers/example/annotations/{aid}", headers=HEADERS).status_code == 200
    bad = client.post("/api/papers/example/annotations", json={**body, "category": "nope"}, headers=HEADERS)
    assert bad.status_code == 400


def test_allowlist_and_figures(client, cfg):
    assert client.get("/api/papers/nope/document").status_code == 404
    assert client.get("/api/papers/..%2F..%2Fetc/document").status_code == 404
    doc = client.get("/api/papers/example/document").json()
    paper = cfg.paper("example")
    available = [tag for tag in sync_tags_for(paper.manuscript) if gitinfo.resolve(cfg.repo, tag)]
    # 隔离批注库尚无提交轮次，应退回本稿倒数第二个本地同步点。
    assert doc["header"]["base"]["ref"] == available[-2]
    # 批注库可能尚未建立（单独或并行运行时），两种情况都应退回自动规则。
    assert "退回自动规则" in doc["header"]["base"]["note"]
    assert doc["rows"] and doc["signature"]
    url = next(r["media"][0]["url"] for r in doc["rows"] if r.get("media"))
    image = client.get("/" + url)
    ext = url.split("?")[0].rsplit(".", 1)[1]
    assert image.status_code == 200 and image.headers["content-type"] == {"pdf": "application/pdf", "png": "image/png"}.get(ext, "image/jpeg")
    assert client.get("/api/papers/example/figures/0123456789abcdef.png").status_code == 404
    assert client.get("/api/papers/example/figures/..%2F..%2Fmain.png").status_code == 404
    assert client.get("/static/../config.toml").status_code == 404
    other = client.get("/api/papers/example/document", params={"base": "zh-en-sync/7"}).json()
    assert other["header"]["base"]["ref"] == "zh-en-sync/7"
    assert client.get("/api/papers/example/document", params={"base": "--upload-pack=x"}).status_code == 400


def test_reads_and_rounds(client):
    assert client.put("/api/papers/example/reads", json={"para_id": "res-01", "read": True, "shas": {"zh": "a", "en": "b"}},
                      headers=HEADERS).json()["reads"]["res-01"]["shas"]["zh"] == "a"
    client.post("/api/papers/example/annotations", json={"para_id": "res-02", "text": "z"}, headers=HEADERS)
    submitted = client.post("/api/papers/example/rounds/submit", json={}, headers=HEADERS).json()
    assert submitted["submitted"]["round"] < submitted["current"]["round"]


def test_batch_reads_and_undo(demo_cfg, tmp_path, monkeypatch):
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    client = TestClient(app, base_url="http://127.0.0.1")
    store = app.state.registry.store("demo")
    store.set_read("stale", True, shas={"zh": "old-zh", "en": "old-en"}, commit_sha="a" * 40)
    store.set_read("keep", True, shas={"zh": "keep"})
    before = store.reads()
    snapshots = []
    monkeypatch.setattr(gitinfo, "read_snapshot", lambda *args: snapshots.append(args) or "b" * 40)
    monkeypatch.setattr("marglot.store.now", lambda: "2030-01-01T00:00:00+00:00")
    path = "/api/papers/demo/reads"
    items = [{"para_id": pid, "shas": {"zh": "zh", "en": "en"}} for pid in ("new", "stale")]
    result = client.put(path, headers=HEADERS, json={"items": items}).json()
    assert result["previous"] == {"stale": before["stale"]}
    assert result["reads"]["keep"] == before["keep"]
    assert result["reads"]["new"] == result["reads"]["stale"] == {
        "shas": {"zh": "zh", "en": "en"}, "commit_sha": "b" * 40, "read_at": "2030-01-01T00:00:00+00:00"}
    undo = [{"para_id": "new", "read": False}, {"para_id": "stale", "restore": result["previous"]["stale"]}]
    assert client.put(path, headers=HEADERS, json={"items": undo}).json()["reads"] == before
    assert len(snapshots) == 1


def test_large_reads_batch_is_atomic(demo_cfg, tmp_path):
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state"), base_url="http://127.0.0.1")
    path = "/api/papers/demo/reads"
    items = [{"para_id": f"p{i}", "shas": {"zh": str(i)}} for i in range(3001)]
    reads = client.put(path, headers=HEADERS, json={"items": items}).json()["reads"]
    assert len(reads) == len(items) and reads["p3000"]["shas"] == {"zh": "3000"}
    undo = [{"para_id": item["para_id"], "read": False} for item in items]
    assert client.put(path, headers=HEADERS, json={"items": [*undo, {"para_id": ""}]}).status_code == 400
    assert client.get(path).json()["reads"] == reads
    assert client.put(path, headers=HEADERS, json={"items": undo}).json()["reads"] == {}


def test_non_loopback_host_is_refused(cfg):
    with pytest.raises(ValueError):
        check_host("0.0.0.0")
    with pytest.raises(ValueError):
        check_host("192.168.1.5")
    assert cli.main(["serve", "--paper", "example", "--host", "0.0.0.0", "--port", "8791"]) == 2


def test_server_binds_localhost_only(cfg, tmp_path):
    """真实启动 uvicorn（随机端口），确认监听地址是 127.0.0.1，且从本机其他网卡地址连不上。"""
    import uvicorn

    app = create_app(cfg, "example", tmp_path)
    config = server_config(app, "127.0.0.1", 0)
    assert config.host == "127.0.0.1"
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        sockets = [s for srv in server.servers for s in srv.sockets]
        addresses = {s.getsockname()[0] for s in sockets}
        assert addresses == {"127.0.0.1"}
        port = sockets[0].getsockname()[1]
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
        others = set()
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                if not info[4][0].startswith("127."):
                    others.add(info[4][0])
        except OSError:
            pass
        for address in others:
            with pytest.raises(OSError):
                socket.create_connection((address, port), timeout=1).close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_post_annotation_is_idempotent(cfg, tmp_path):
    from fastapi.testclient import TestClient

    from marglot.server import create_app

    client = TestClient(create_app(cfg, cfg.papers[0].id, tmp_path), base_url="http://127.0.0.1")
    url = f"/api/papers/{cfg.papers[0].id}/annotations"
    body = {"para_id": "p1", "quote": "q", "text": "内容", "client_request_id": "abcdef12-0000"}
    headers = {"X-Paper-Review": "1"}
    first = client.post(url, json=body, headers=headers).json()
    second = client.post(url, json=body, headers=headers).json()
    assert first["deduplicated"] is False and second["deduplicated"] is True and first["id"] == second["id"]
    third = client.post(url, json={**body, "client_request_id": "abcdef12-0001"}, headers=headers).json()
    assert third["deduplicated"] is True  # 窗口内同内容兜底
    assert len(client.get(url).json()["annotations"]) == 1


def test_index_fills_branding_placeholders(client):
    from marglot import branding

    text = client.get("/").text
    assert "{{" not in text and f"<title>{branding.APP_TITLE}</title>" in text


def test_branding_env_prefers_first_prefix(monkeypatch):
    from marglot import branding

    assert branding.ENV_PREFIXES == ("MARGLOT_", "PAPER_REVIEW_")
    monkeypatch.setenv("PAPER_REVIEW_X_TEST", "old")
    assert branding.env("X_TEST") == "old"
    monkeypatch.setenv("MARGLOT_X_TEST", "new")
    assert branding.env("X_TEST") == "new"
    assert branding.env("X_MISSING", "d") == "d"


def test_legacy_entry_forwards_with_notice():
    import subprocess
    import sys
    from pathlib import Path

    tool = Path(__file__).resolve().parents[1]
    run = subprocess.run([sys.executable, "-m", "paper_review", "--help"], cwd=tool, capture_output=True, text=True,
                         timeout=60)
    assert run.returncode == 0 and "marglot" in run.stdout
    assert "已改名为 Marglot · 朱批" in run.stderr and "python -m marglot" in run.stderr


def test_static_assets_revalidate_every_load(client):
    r = client.get("/static/shell/shell.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
