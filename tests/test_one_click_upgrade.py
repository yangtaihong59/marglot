# SPDX-License-Identifier: MPL-2.0

"""网页一键升级并重启：后端接口、权限校验、并发互斥、失败不动、导入验证与真实 execv 集成测试。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from fastapi.testclient import TestClient

from marglot import cli, tools, update_check, upgrade
from marglot.server import create_app

TOOL = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:42138"
HEADERS = {"Origin": URL, "X-Paper-Review": "1"}


def _run(cwd, *args):
    return subprocess.run(args, cwd=cwd, text=True, input="", capture_output=True, check=True, timeout=60)


def _git(repo, *args):
    return _run(repo, "git", *args).stdout.strip()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _seed_update_cache(local_sha: str, remote_sha: str) -> None:
    update_check.write_cache({
        "checked_at": time.time(),
        "local_version": "0.1.0",
        "local_commit": local_sha,
        "local_date": "2026-12-10",
        "remote_version": "0.1.0",
        "remote_commit": remote_sha,
        "remote_date": "2026-12-15",
        "available": True,
        "commits": 2,
        "changelog": ["网页一键升级并重启"],
    })


def test_upgrade_permission_matches_plugin_settings(demo_cfg, tmp_path, monkeypatch):
    """触发升级的权限校验与 /api/plugins/settings 完全一致，非本机同源被拒并提示原因。"""
    from marglot.ext import access

    monkeypatch.setattr(access, "EXTRA_HOSTS", {"marglot.lan"})
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    with TestClient(app, base_url=URL) as client:
        bad_cases = (
            {},
            {"Origin": URL},
            {"X-Paper-Review": "1"},
            {**HEADERS, "Origin": "http://localhost:42138"},
            {**HEADERS, "Sec-Fetch-Site": "cross-site"},
            {**HEADERS, "Host": "example.com"},
            {"Host": "marglot.lan:42138", "Origin": "http://marglot.lan:42138", "X-Paper-Review": "1"},
        )
        for headers in bad_cases:
            r_plugin = client.post("/api/plugins/settings", json={}, headers=headers)
            r_upgrade = client.post("/api/update/upgrade", json={}, headers=headers)
            assert r_plugin.status_code == 403, headers
            assert r_upgrade.status_code == 403, headers
            if headers.get("X-Paper-Review") == "1" and headers.get("Host", "127.0.0.1:42138") != "example.com":
                assert r_upgrade.json()["detail"] == "只能在运行服务的电脑上升级"

        # 经 ALLOWED_HOSTS 放行的反向代理域名 GET /api/update 返回 can_upgrade=False
        proxy_get = client.get("/api/update", headers={"Host": "marglot.lan:42138"})
        assert proxy_get.status_code == 200
        assert proxy_get.json()["can_upgrade"] is False

        # 本机回环 GET /api/update 返回 can_upgrade=True
        local_get = client.get("/api/update")
        assert local_get.status_code == 200
        assert local_get.json()["can_upgrade"] is True


def test_upgrade_success_stages_and_restart_hook(demo_cfg, tmp_path):
    """成功路径：遍历阶段、执行导入验证并触发可注入重启钩子（不真的 execv）。"""
    _seed_update_cache("1" * 40, "a1b2c3d" + "0" * 33)
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    seen_stages: list[str] = []
    verified: list[bool] = []
    restarted: list[str] = []

    def fake_upgrade(result: dict, on_stage) -> None:
        for stage in ("checking", "pulling", "reinstalling", "verifying"):
            seen_stages.append(stage)
            on_stage(stage)
        result.update(
            status="upgraded",
            current="0.1.0",
            target="0.1.0",
            commit="a1b2c3d" + "0" * 33,
            commit_date="2026-12-15",
        )
        update_check.record_upgraded(result)

    app.upgrader._upgrade_fn = fake_upgrade
    app.upgrader._verify_fn = lambda: verified.append(True) or "marglot 2026-12-15 · a1b2c3d"
    app.upgrader.set_restart_handler(lambda ver: restarted.append(ver))

    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        resp = client.post("/api/update/upgrade", json={})
        assert resp.status_code == 200
        assert resp.json()["state"] in ("running", "restarting")
        assert app.upgrader.wait(timeout=5.0)
        st = client.get("/api/update/upgrade").json()
        assert st["state"] == "restarting"
        assert st["target_version"] == "2026-12-15 · a1b2c3d"

    assert seen_stages == ["checking", "pulling", "reinstalling", "verifying"]
    assert verified == [True]
    assert restarted == ["2026-12-15 · a1b2c3d"]


def test_upgrade_dirty_repo_keeps_running_with_cli_reason(demo_cfg, tmp_path, monkeypatch):
    """本地有改动时直接复用 upgrade.py 失败路径，返回与 CLI 一致的文本，不触发重启且服务继续可用。"""
    for k, v in dict(
        GIT_ALLOW_PROTOCOL="file",
        GIT_AUTHOR_NAME="Test",
        GIT_COMMITTER_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    ).items():
        monkeypatch.setenv(k, v)
    src = tmp_path / "src"
    src.mkdir()
    (src / "marglot").mkdir()
    (src / "marglot/__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
    (src / "README.md").write_text("base\n", encoding="utf-8")
    _git(src, "init", "-q", "-b", "main")
    _git(src, "add", ".")
    _git(src, "commit", "-qm", "base")
    bare = tmp_path / "remote.git"
    _git(tmp_path, "clone", "--bare", str(src), str(bare))
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", bare.as_uri(), str(clone))
    # 推一个上游提交，同时在本地制造未提交修改
    (src / "README.md").write_text("upstream\n", encoding="utf-8")
    _git(src, "commit", "-qam", "upstream")
    _git(src, "push", bare.as_uri(), "main")
    (clone / "README.md").write_text("local edit\n", encoding="utf-8")

    monkeypatch.setattr(upgrade, "installation", lambda: upgrade.Installation("0.1.0", "pipx", clone))
    restarted: list[str] = []
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    app.upgrader.set_restart_handler(lambda ver: restarted.append(ver))

    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        resp = client.post("/api/update/upgrade", json={})
        assert resp.status_code == 200
        assert app.upgrader.wait(timeout=10.0)
        st = client.get("/api/update/upgrade").json()
        assert st["state"] == "failed"
        assert "有本地改动，已停止" in st["error"]
        assert upgrade.OVERLAP in st["error"]
        assert "stash push -u" in st["error"]
        # 服务继续正常运行
        assert client.get("/api/papers").status_code == 200
    assert restarted == []


def test_upgrade_concurrent_request_rejected_and_non_blocking(demo_cfg, tmp_path):
    """同一时间只允许一个升级任务；升级期间其他请求照常响应不被阻塞。"""
    gate = threading.Event()
    entered = threading.Event()
    restarted: list[str] = []

    def slow_upgrade(result: dict, on_stage) -> None:
        on_stage("pulling")
        entered.set()
        assert gate.wait(timeout=5.0)
        result.update(status="upgraded", commit="b" * 40, commit_date="2026-12-15")

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    app.upgrader._upgrade_fn = slow_upgrade
    app.upgrader._verify_fn = lambda: "marglot ok"
    app.upgrader.set_restart_handler(lambda ver: restarted.append(ver))

    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        first = client.post("/api/update/upgrade", json={})
        assert first.status_code == 200
        assert entered.wait(timeout=5.0)

        # 并发第二次请求被 409 拒绝
        second = client.post("/api/update/upgrade", json={})
        assert second.status_code == 409
        assert "已有升级任务正在进行" in second.json()["detail"]

        # 升级进行期间，其他 API 照常即时响应
        t0 = time.monotonic()
        papers = client.get("/api/papers")
        assert papers.status_code == 200
        assert time.monotonic() - t0 < 1.0

        gate.set()
        assert app.upgrader.wait(timeout=5.0)
    assert len(restarted) == 1


def test_upgrade_verify_import_failure_does_not_restart(demo_cfg, tmp_path, monkeypatch):
    """新环境导入验证失败或超时时，状态记为失败且绝不触发重启。"""
    restarted: list[str] = []
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    app.upgrader._upgrade_fn = lambda res, on_stage: res.update(
        status="upgraded", commit="c" * 40, commit_date="2026-12-15"
    )
    app.upgrader.set_restart_handler(lambda ver: restarted.append(ver))

    # 1. verify_import 返回非零退出码
    monkeypatch.setattr(
        upgrade.tools,
        "run",
        lambda owner, argv, **kw: subprocess.CompletedProcess(argv, 1, "", "ImportError: broken module\n"),
    )
    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        assert client.post("/api/update/upgrade", json={}).status_code == 200
        assert app.upgrader.wait(timeout=5.0)
        st = client.get("/api/update/upgrade").json()
        assert st["state"] == "failed"
        assert "导入验证失败" in st["error"]
        assert "broken module" in st["error"]
        assert restarted == []

        # 2. verify_import 超时
        def timeout_run(owner, argv, **kw):
            raise tools.TimeoutExpired(argv, 30)

        monkeypatch.setattr(upgrade.tools, "run", timeout_run)
        assert client.post("/api/update/upgrade", json={}).status_code == 200
        assert app.upgrader.wait(timeout=5.0)
        st2 = client.get("/api/update/upgrade").json()
        assert st2["state"] == "failed"
        assert "超时" in st2["error"]
        assert restarted == []
        assert client.get("/api/papers").status_code == 200


def test_restart_command_preserves_args_and_pins_port(tmp_path):
    """restart_command 保留原启动参数，并在 --next-free 顺延端口后锁定实际端口。"""
    exe, argv = cli.restart_command(["serve", "--paper", "demo", "--port", "8790"], 8790, 8790, python="/py", prog="marglot")
    assert exe == "/py"
    assert argv == ["/py", "-m", "marglot", "serve", "--paper", "demo", "--port", "8790"]

    _, argv_shifted = cli.restart_command(
        ["serve", "--paper", "demo", "--port=8790", "--next-free"], 8792, 8790, python="/py", prog="marglot"
    )
    assert argv_shifted == ["/py", "-m", "marglot", "serve", "--paper", "demo", "--next-free", "--port", "8792"]

    review = tmp_path / "review"
    review.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    _, argv_review = cli.restart_command(["serve", "--port", "8790"], 8790, 8790, python="/py", prog=str(review))
    assert argv_review == ["/py", str(review.resolve()), "serve", "--port", "8790"]


def test_real_subprocess_execv_restart_and_browser_recovery(browser, demo_cfg, tmp_path):
    """集成测试：真实子进程通过注入的假升级执行 os.execv 自重启，验证 PID/端口不变且页面自动接回。"""
    port = _free_port()
    state_dir = tmp_path / "state"
    home = tmp_path / "sub-home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "MARGLOT_NO_UPDATE_CHECK": "0",
        "PYTHONPATH": str(TOOL),
    }
    env.pop("PAPER_REVIEW_NO_UPDATE_CHECK", None)

    # 写入假更新缓存：旧提交 → 新提交
    cache_dir = home / ".cache" / "marglot"
    cache_dir.mkdir(parents=True, exist_ok=True)
    new_sha = "d4e5f6a" + "0" * 33
    (cache_dir / "update.json").write_text(json.dumps({
        "checked_at": time.time(),
        "local_version": "0.1.0",
        "local_commit": "1111111" + "0" * 33,
        "local_date": "2026-12-10",
        "remote_version": "0.1.0",
        "remote_commit": new_sha,
        "remote_date": "2026-12-15",
        "available": True,
        "commits": 2,
        "changelog": ["集成测试假升级"],
    }), encoding="utf-8")

    # 包装脚本仅在首次启动时注入假升级，execv 后将运行真实的 python -m marglot serve。
    runner = tmp_path / "fake_serve.py"
    runner.write_text(
        f"""
import sys
from marglot import cli, update_check, upgrade

def fake_upgrade(args, result, *, on_stage=None, quiet=False):
    for s in ("checking", "pulling", "reinstalling", "verifying"):
        if on_stage:
            on_stage(s)
    result.update(status="upgraded", current="0.1.0", target="0.1.0",
                  commit={new_sha!r}, commit_date="2026-12-15")
    update_check.record_upgraded(result)
    return 0

upgrade.upgrade = fake_upgrade
update_check.check_once = lambda **kw: None
sys.exit(cli.main(sys.argv[1:]))
""",
        encoding="utf-8",
    )

    proc = subprocess.Popen(
        [sys.executable, str(runner), "serve", "--config", str(demo_cfg.path),
         "--state-dir", str(state_dir), "--port", str(port)],
        cwd=str(TOOL),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    url = f"http://127.0.0.1:{port}/"
    try:
        # 等待子进程服务就绪
        boot_before = None
        for _ in range(120):
            try:
                with urllib.request.urlopen(url + "api/update", timeout=2) as r:
                    data = json.loads(r.read())
                    boot_before = data["boot_id"]
                    break
            except OSError:
                assert proc.poll() is None, (proc.stdout.read(), proc.stderr.read())
                time.sleep(0.1)
        assert boot_before

        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector(".win .doc-root > .row")
        page.wait_for_selector("#update-chip:not([hidden])")

        # 记录重启前打开的窗口列表（用于验证恢复）
        wins_before = page.evaluate("() => Object.values(window.Tiling.state.windows).map(w => w.app).sort()")
        assert "doc" in wins_before

        # 点击顶栏提示 -> 点击升级并重启 -> 确认框确认
        page.click("#update-chip")
        page.wait_for_selector("#update-pop .up-upgrade")
        page.click("#update-pop .up-upgrade")
        page.wait_for_selector("#upgrade-dialog[open]")
        page.click("#upgrade-confirm")

        # 服务重启后页面自动重载并恢复，显示“已升级到 …”且隐藏“有新版本”提示
        page.wait_for_selector("#update-pop .up-title", timeout=15000)
        deadline = time.monotonic() + 15.0
        boot_after = boot_before
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url + "api/update", timeout=2) as r:
                    boot_after = json.loads(r.read())["boot_id"]
                    if boot_after != boot_before:
                        break
            except OSError:
                pass
            time.sleep(0.1)
        assert boot_after != boot_before
        assert proc.poll() is None  # os.execv 原地替换，同一 PID 仍在运行

        # 等新页面恢复并展示“已升级到 …”
        for _ in range(100):
            if page.locator("#update-pop:not([hidden])").count() and "已升级到" in page.locator("#update-pop").inner_text():
                break
            page.wait_for_timeout(100)
        assert "已升级到" in page.locator("#update-pop").inner_text()
        assert page.locator("#restart-overlay").is_hidden()
        assert page.locator("#update-chip").is_hidden()
        wins_after = page.evaluate("() => Object.values(window.Tiling.state.windows).map(w => w.app).sort()")
        assert wins_after == wins_before
        assert errors == []
        ctx.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
