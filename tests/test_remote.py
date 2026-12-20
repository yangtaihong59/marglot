"""界面遥控（marglot/remote.py、marglot/ui_cli.py）：指令路由、应答、超时、没有页面时报错；SSE 通道与命令行
（用一个读 SSE 并应答的假页面）；以及 reads 命令。浏览器里的执行见 test_ui_remote.py。"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from conftest import serve
from marglot import cli, gitinfo
from marglot.document import build_doc
from marglot.remote import Remote, RemoteError
from marglot.store import Store


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- 指令路由、应答、超时
def test_no_page_connected():
    async def go():
        with pytest.raises(RemoteError) as err:
            await Remote().send(None, "layout", {})
        return err.value

    err = run(go())
    assert err.status == 404 and "没有已连接的页面" in str(err)


async def answer(page, ok=True, **reply):
    """假页面：取一条指令并应答，返回那条指令。"""
    cmd = await page.queue.get()
    return cmd, {"id": cmd["id"], "ok": ok, **reply}


def test_routes_to_most_recently_active_page_and_acks():
    async def go():
        remote = Remote()
        a = remote.connect("pa", "desk")
        b = remote.connect("pb", "phone")
        remote.report("pa", {"active": True, "workspace": 2, "paper": "demo"})   # pa 最近活跃
        task = asyncio.create_task(remote.send(None, "layout", {}))
        cmd, reply = await answer(a, result={"active": 2})
        assert b.queue.empty()
        remote.ack(reply)
        default = await task
        task = asyncio.create_task(remote.send("pb", "view", {"window": "w1", "view": "en"}))
        cmd_b, reply_b = await answer(b, result={"view": "en"})
        remote.ack(reply_b)
        return remote, cmd, default, cmd_b, await task

    remote, cmd, default, cmd_b, explicit = run(go())
    assert cmd["action"] == "layout" and default == {"client": "pa", "result": {"active": 2}}
    assert cmd_b["args"] == {"window": "w1", "view": "en"} and explicit["client"] == "pb"
    assert [c["id"] for c in remote.listing()] == ["pa", "pb"]
    assert remote.listing()[0]["workspace"] == 2 and remote.listing()[1]["mode"] == "phone"
    assert not remote.pending


def test_unknown_page_timeout_page_error_and_whitelist():
    async def go():
        remote = Remote()
        page = remote.connect("pa", "desk")
        out = {}
        for key, coro in (("unknown", remote.send("nope", "layout", {})), ("action", remote.send(None, "eval", {})),
                          ("timeout", remote.send(None, "layout", {}, timeout=0.05))):
            with pytest.raises(RemoteError) as err:
                await coro
            out[key] = err.value
        await page.queue.get()                                  # 超时的那条指令
        task = asyncio.create_task(remote.send(None, "goto", {"para": "x"}))
        _, reply = await answer(page, ok=False, error="main 里没有段落 x")
        remote.ack(reply)
        remote.ack({"id": "late", "ok": True})                  # 超时之后才到的应答：丢弃
        with pytest.raises(RemoteError) as err:
            await task
        out["page"] = err.value
        remote.disconnect(page)
        return remote, out

    remote, out = run(go())
    assert out["unknown"].status == 404 and "pa" in str(out["unknown"])
    assert out["action"].status == 400 and "eval" in str(out["action"])
    assert out["timeout"].status == 504 and "0.05 秒" in str(out["timeout"])
    assert out["page"].status == 422 and "没有段落 x" in str(out["page"])
    assert remote.clients == {} and remote.pending == {}


def test_reconnect_replaces_old_stream():
    async def go():
        remote = Remote()
        old = remote.connect("pa", "desk")
        new = remote.connect("pa", "desk")
        sentinel = old.queue.get_nowait()
        remote.disconnect(old)   # 旧连接晚于新连接结束：不撤销新连接
        return remote, new, sentinel

    remote, new, sentinel = run(go())
    assert sentinel is None
    assert new.queue.empty()
    assert remote.clients == {"pa": new}


def test_report_disconnect_wakes_stream_and_is_idempotent():
    async def go():
        remote = Remote()
        client = remote.connect("pa", "desk")
        remote.report("pa", {"disconnect": True, "visible": False})
        sentinel = client.queue.get_nowait()
        # 重复调用幂等，不抛 404
        remote.report("pa", {"disconnect": True})
        remote.report("missing", {"disconnect": True})
        return remote, sentinel

    remote, sentinel = run(go())
    assert sentinel is None
    assert remote.clients == {}


# ---------------------------------------------------------------- SSE 通道与命令行
class FakePage(threading.Thread):
    """读 /api/ui/events 的 SSE；收到指令就按 replies[action] 应答（没有就回 ok 与参数）；mute 时不应答。"""

    def __init__(self, url: str, cid: str, replies: dict | None = None, mute: bool = False):
        super().__init__(daemon=True)
        self.url, self.cid, self.replies, self.mute = url, cid, replies or {}, mute
        self.received: list[dict] = []
        self.ready = threading.Event()

    def run(self):
        # 直接用套接字发 GET（stop 时关掉它，读循环随之结束）；分块编码的长度行不以 data: 开头，忽略即可。
        host, port = self.url.split("//")[1].strip("/").split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        self.sock.sendall(f"GET /api/ui/events?client={self.cid}&mode=desk HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
        self.ready.set()
        for raw in self.sock.makefile("rb"):
            line = raw.decode().strip()
            if not line.startswith("data: "):
                continue
            cmd = json.loads(line[6:])
            self.received.append(cmd)
            if self.mute:
                continue
            reply = self.replies.get(cmd["action"], {"ok": True, "result": cmd["args"]})
            post(self.url, "ui/ack", {"id": cmd["id"], **reply})

    def stop(self):
        self.sock.shutdown(socket.SHUT_RDWR)
        self.join(10)


def post(url: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(url + "api/" + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())


def clients(url: str) -> list[dict]:
    return json.loads(urllib.request.urlopen(url + "api/ui/clients", timeout=10).read())["clients"]


@pytest.fixture
def served(demo_cfg, tmp_path):
    """demo 的服务，server.json 写在临时状态目录里（命令行据此找到服务）。"""
    from marglot.server import create_app, write_server_file

    state = tmp_path / "state"
    server, thread, url = serve(create_app(demo_cfg, "demo", state))
    port = int(url.rsplit(":", 1)[1].strip("/"))
    write_server_file(demo_cfg.paper("demo").state_dir(state) / "server.json", "127.0.0.1", port)
    yield url, ["--config", str(tmp_path / "config.toml"), "--state-dir", str(state)]
    server.should_exit = True
    thread.join(timeout=10)


def wait_for(fn, tries=100):
    import time

    for _ in range(tries):
        if fn():
            return
        time.sleep(0.05)
    raise AssertionError("等不到")


def test_cli_without_page_and_without_server(served, demo_cfg, tmp_path, capsys):
    url, common = served
    assert cli.main(["ui", "layout", *common]) == 2
    assert "没有已连接的页面" in capsys.readouterr().err
    assert cli.main(["ui", "clients", *common]) == 0
    assert json.loads(capsys.readouterr().out) == {"clients": []}
    assert cli.main(["ui", "clients", "--config", str(tmp_path / "config.toml"), "--state-dir", str(tmp_path / "none")]) == 2
    assert "没有运行中的服务" in capsys.readouterr().err


def test_cli_commands_reach_the_page_over_sse(served, capsys):
    url, common = served
    page = FakePage(url, "pfake", {"goto": {"ok": False, "error": "main 里没有段落 nope"}})
    page.start()
    page.ready.wait(10)
    wait_for(lambda: clients(url))
    post(url, "ui/clients/pfake", {"active": True, "workspace": 1, "paper": "demo", "mode": "desk"})
    assert cli.main(["ui", "clients", *common]) == 0
    listed = json.loads(capsys.readouterr().out)["clients"]
    assert [(c["id"], c["workspace"], c["paper"], c["mode"]) for c in listed] == [("pfake", 1, "demo", "desk")]

    # 命令行参数 → 指令参数：论文换成编号，没给的不传
    assert cli.main(["ui", "open", "--app", "doc", "--paper", "2026-demo-paper", "--lang", "en", *common]) == 0
    assert json.loads(capsys.readouterr().out) == {"client": "pfake",
                                                   "result": {"app": "doc", "paper": "demo", "lang": "en"}}
    assert cli.main(["ui", "workspace", "3", *common]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {"n": 3}
    assert cli.main(["ui", "close-workspace", "4", *common]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {"n": 4}
    assert cli.main(["ui", "view", "--window", "w2", "both", "--client", "pfake", *common]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {"window": "w2", "view": "both"}
    assert cli.main(["ui", "briefs", "--workspace", "5", *common]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {"workspace": 5}
    # 页面执行失败：退出码 2，带页面给的原因
    assert cli.main(["ui", "goto", "--paper", "demo", "--para", "nope", "--sentence", "2", *common]) == 2
    assert "没有段落 nope" in capsys.readouterr().err
    assert [c["action"] for c in page.received] == ["open", "workspace", "close-workspace", "view", "briefs", "goto"]
    assert page.received[-1]["args"] == {"paper": "demo", "doc": "main", "para": "nope", "sentence": 2}

    # 页面关掉（连接断开）后不再列出
    page.stop()
    wait_for(lambda: not clients(url))


def test_disconnect_report_http_closes_stream_and_is_idempotent(served):
    url, _ = served
    page = FakePage(url, "pdisc")
    page.start()
    page.ready.wait(10)
    wait_for(lambda: [c["id"] for c in clients(url)] == ["pdisc"])
    assert post(url, "ui/clients/pdisc", {"disconnect": True}) == {"ok": True}
    wait_for(lambda: not clients(url))
    page.join(timeout=5)
    assert not page.is_alive()
    # 重复上报断开仍幂等返回 200
    assert post(url, "ui/clients/pdisc", {"disconnect": True}) == {"ok": True}


def test_cli_timeout_when_page_does_not_answer(served, capsys):
    url, common = served
    page = FakePage(url, "pmute", mute=True)
    page.start()
    page.ready.wait(10)
    wait_for(lambda: clients(url))
    assert cli.main(["ui", "layout", "--timeout", "0.3", *common]) == 2
    assert "0.3 秒内应答" in capsys.readouterr().err
    page.stop()


def test_guard_applies_to_remote_routes(served):
    url, _ = served
    request = urllib.request.Request(url + "api/ui/command", data=b'{"action": "layout"}', method="POST",
                                     headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(request, timeout=10)
    assert err.value.code == 403   # 没有 X-Paper-Review 头


# ---------------------------------------------------------------- reads
def test_reads_list_mark_unmark(demo_cfg, tmp_path, capsys):
    common = ["--config", str(tmp_path / "config.toml"), "--state-dir", str(tmp_path / "state"), "--paper", "demo"]
    assert cli.main(["reads", "mark", "--para", "intro-01", "--para", "intro-02", *common]) == 0
    marked = json.loads(capsys.readouterr().out)
    assert marked["count"] == 2 and set(marked["paras"]) == {"intro-01", "intro-02"}
    assert marked["nextSteps"][0]["arguments"]["paras"] == marked["paras"]
    assert cli.main(["reads", "list", "--para", "intro-01", *common]) == 0
    selected = json.loads(capsys.readouterr().out)
    assert selected["count"] == 2 and list(selected["reads"]) == ["intro-01"]
    first = selected["reads"]["intro-01"]
    assert first["read_at"]
    assert first["shas"]["zh"] and first["shas"]["en"] and first["commit_sha"]   # 与网页相同：内容摘要与读时版本
    assert cli.main(["reads", "unmark", "--para", "intro-02", *common]) == 0
    assert json.loads(capsys.readouterr().out)["paras"] == ["intro-02"]
    assert cli.main(["reads", "list", "--para", "intro-02", *common]) == 0
    assert json.loads(capsys.readouterr().out)["reads"] == {}
    assert cli.main(["reads", "list", *common]) == 0
    assert list(json.loads(capsys.readouterr().out)["reads"]) == ["intro-01"]
    assert cli.main(["reads", "mark", "--para", "no-such", *common]) == 2
    assert "没有段落：no-such" in capsys.readouterr().err


def test_reads_mark_all(demo_cfg, tmp_path, capsys, monkeypatch):
    state = tmp_path / "state"
    cmd = ["reads", "mark", "--config", str(tmp_path / "config.toml"), "--state-dir", str(state), "--paper", "demo"]
    with pytest.raises(SystemExit, match="2"):
        cli.main([*cmd, "--all", "--para", "intro-01"])
    with pytest.raises(SystemExit, match="2"):
        cli.main(cmd)

    paper = demo_cfg.paper("demo")
    tex = paper.manuscript / "sections/intro.tex"
    tex.write_text(tex.read_text() + "\n%%¶ en-only\nEnglish only.\n")
    _, built = build_doc(demo_cfg, paper, state, doc="main")
    rows = {r["id"]: r for r in built.doc["rows"] if r["type"] == "block" and not r.get("deleted")}
    store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
    store.set_read("intro-01", True, shas={"zh": rows["intro-01"]["cells"]["zh"]["sha"], "en": rows["intro-01"]["cells"]["en"]["sha"]}, commit_sha="keep")
    store.set_read("intro-02", True, shas={"zh": rows["intro-02"]["cells"]["zh"]["sha"], "en": "old"})
    snapshots = []
    monkeypatch.setattr(gitinfo, "read_snapshot", lambda *args: snapshots.append(args) or "new")
    assert cli.main([*cmd, "--all"]) == 0
    assert json.loads(capsys.readouterr().out)["marked"] == len(rows) - 1
    reads = store.reads()
    assert reads.keys() == rows.keys() and "intro-00" not in reads
    assert "zh" not in reads["en-only"]["shas"] and reads["en-only"]["shas"]["en"]
    assert reads["intro-01"]["commit_sha"] == "keep"
    assert reads["intro-02"]["shas"]["en"] == rows["intro-02"]["cells"]["en"]["sha"]
    assert cli.main([*cmd, "--all"]) == 0
    assert json.loads(capsys.readouterr().out)["marked"] == 0
    assert len(snapshots) == 1 and store.reads() == reads
