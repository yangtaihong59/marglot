# SPDX-License-Identifier: MPL-2.0

"""自动检查新版本：用本地 file:// 假上游与假 git 测缓存、开关、超时、非阻塞启动、CLI 提示与 --version。"""

from __future__ import annotations

import io
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import serve
from marglot import __version__, cli, tools, update_check, upgrade
from marglot.server import create_app

TOOL = Path(__file__).resolve().parents[1]
HEADERS = {"X-Paper-Review": "1"}


def _run(cwd, *args):
    return subprocess.run(args, cwd=cwd, text=True, input="", capture_output=True, check=True, timeout=60)


def _git(repo, *args):
    return _run(repo, "git", *args).stdout.strip()


@pytest.fixture
def fake_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("PAPER_REVIEW_NO_UPDATE_CHECK", raising=False)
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
    (src / "CHANGELOG.md").write_text("# 更新日志\n## 2026-12-10\n- **初始版本**。说明\n", encoding="utf-8")
    _git(src, "init", "-q", "-b", "main")
    _git(src, "add", ".")
    _git(src, "commit", "-qm", "base")
    bare = tmp_path / "remote.git"
    _git(tmp_path, "clone", "--bare", str(src), str(bare))
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", bare.as_uri(), str(clone))
    source = upgrade.Installation("0.1.0", "pipx", clone)
    monkeypatch.setattr(upgrade, "installation", lambda: source)
    return clone, src, bare


def _push_update(src: Path, bare: Path, title: str = "新增自动更新提示") -> str:
    (src / "CHANGELOG.md").write_text(
        f"# 更新日志\n## 2026-12-14\n- **{title}**。后台定时检查\n## 2026-12-10\n- **初始版本**。说明\n",
        encoding="utf-8",
    )
    _git(src, "commit", "-qam", "update")
    _git(src, "push", bare.as_uri(), "main")
    return _git(src, "rev-parse", "HEAD")


def test_up_to_date_and_update_available_and_cache_reuse(fake_repo, monkeypatch):
    clone, src, bare = fake_repo
    old = _git(clone, "rev-parse", "HEAD")

    # 1. 无更新
    first = update_check.check_once()
    assert first is not None and first["available"] is False
    assert first["local_commit"] == old and first["remote_commit"] == old
    assert update_check.cache_path().is_file()
    st = update_check.status()
    assert st["notice"] is False and st["available"] is False
    assert old[:7] in st["current"]["label"] and "·" in st["current"]["label"]

    # 2. 6 小时内缓存复用：即使上游有了新提交，也不再调 git
    target = _push_update(src, bare)
    calls = []
    real_git = upgrade.git
    monkeypatch.setattr(upgrade, "git", lambda *a, **kw: calls.append(a) or real_git(*a, **kw))
    reused = update_check.check_once()
    assert reused["available"] is False and calls == []

    # 3. 超过 6 小时（模拟过期缓存）后重新检查，拿到更新与要点
    expired = {**reused, "checked_at": time.time() - update_check.CHECK_INTERVAL - 10}
    update_check.write_cache(expired)
    fresh = update_check.check_once()
    assert fresh is not None and fresh["available"] is True
    assert fresh["remote_commit"] == target and fresh["commits"] == 1
    assert "新增自动更新提示" in fresh["changelog"]
    st = update_check.status()
    assert st["notice"] is True and st["latest"]["short"] == target[:7]
    assert "·" in st["latest"]["label"]
    assert st["upgrade_command"] == "marglot upgrade"


def test_local_ahead_is_not_reported_as_update(fake_repo):
    clone, _, _ = fake_repo
    _git(clone, "commit", "--allow-empty", "-qm", "local only")
    res = update_check.check_once(force=True)
    assert res is not None and res["available"] is False
    assert update_check.status()["notice"] is False


def test_timeout_and_fetch_fallback(fake_repo, monkeypatch):
    clone, src, bare = fake_repo
    # ls-remote 超时 -> 静默返回 None，页面无提示
    def boom(*args, **kwargs):
        raise tools.TimeoutExpired(["git", "ls-remote"], 15)

    with monkeypatch.context() as m:
        m.setattr(upgrade, "git", boom)
        assert update_check.check_once(force=True) is None
        assert update_check.status()["notice"] is False

    # ls-remote 成功但 fetch 超时 -> 仍可降级提示有新版本（仅提交号，无要点）
    target = _push_update(src, bare, "超时降级测试")

    def fail_inspect(*args, **kwargs):
        raise tools.TimeoutExpired(["git", "fetch"], 15)

    monkeypatch.setattr(upgrade, "inspect_install", fail_inspect)
    res = update_check.check_once(force=True)
    assert res is not None and res["available"] is True
    assert res["remote_commit"] == target and res["changelog"] == []
    assert update_check.status()["notice"] is True


def test_disable_by_setting_and_env(fake_repo, monkeypatch):
    _, src, bare = fake_repo
    _push_update(src, bare)
    res = update_check.check_once(force=True)
    assert res["available"] is True and update_check.status()["notice"] is True

    # 设置关闭 -> 提示消失且 check_once 不再调用 git
    st = update_check.update_settings({"auto_update_check": False})
    assert st["enabled"] is False and st["notice"] is False
    calls = []
    monkeypatch.setattr(upgrade, "git", lambda *a, **kw: calls.append(a) or "")
    assert update_check.check_once() is None and calls == []

    # 重新开启，再验证环境变量 MARGLOT_NO_UPDATE_CHECK=1 关闭
    update_check.update_settings({"auto_update_check": True})
    assert update_check.status()["notice"] is True
    monkeypatch.setenv("MARGLOT_NO_UPDATE_CHECK", "1")
    st = update_check.status()
    assert st["enabled"] is False and st["env_disabled"] is True and st["notice"] is False
    assert update_check.check_once() is None


def test_background_checker_does_not_block_serve_startup(demo_cfg, tmp_path, monkeypatch):
    """即使假 git 阻塞数秒，serve 启动与 /api/update 响应都不被阻塞。"""
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    slow_started = []

    def slow_check(**kwargs):
        slow_started.append(time.monotonic())
        time.sleep(2.0)
        return None

    monkeypatch.setattr(update_check, "check_once", slow_check)
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    app.update_checker.initial_delay = 0.05
    t0 = time.monotonic()
    server, thread, url = serve(app)
    elapsed = time.monotonic() - t0
    try:
        assert elapsed < 1.5, f"serve 启动耗时过长：{elapsed:.2f}s"
        # /api/update 只读缓存，即使后台正在慢速检查也能立即返回
        with TestClient(app, base_url="http://127.0.0.1") as client:
            r0 = time.monotonic()
            resp = client.get("/api/update")
            assert resp.status_code == 200
            assert time.monotonic() - r0 < 0.5
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_api_update_and_settings_validation(demo_cfg, tmp_path, monkeypatch):
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    sha = "a" * 40
    update_check.write_cache({
        "checked_at": time.time(),
        "local_version": "0.1.0",
        "local_commit": "1" * 40,
        "local_date": "2026-12-10",
        "remote_version": "0.1.0",
        "remote_commit": sha,
        "remote_date": "2026-12-14",
        "available": True,
        "commits": 2,
        "changelog": ["更新项 A"],
    })
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        data = client.get("/api/update").json()
        assert data["notice"] is True and data["changelog"] == ["更新项 A"]
        assert client.post("/api/update/settings", json={"unknown": 1}, headers=HEADERS).status_code == 400
        assert client.post("/api/update/settings", json={"auto_update_check": "yes"}, headers=HEADERS).status_code == 400
        assert client.post("/api/update/settings", json={"dismissed_commit": "not-sha!"}, headers=HEADERS).status_code == 400
        dismissed = client.post("/api/update/settings", json={"dismissed_commit": sha}, headers=HEADERS).json()
        assert dismissed["dismissed"] is True and dismissed["notice"] is False


class _TtyIO(io.StringIO):
    def __init__(self, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_cli_notice_tty_once_per_day_and_skips_json_and_mcp(monkeypatch):
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    update_check.write_cache({
        "checked_at": time.time(),
        "local_commit": "1" * 40,
        "remote_commit": "abcdef1" + "0" * 33,
        "remote_date": "2026-12-14",
        "available": True,
        "commits": 1,
        "changelog": [],
    })
    # 非 TTY 不打
    non_tty = _TtyIO(False)
    assert update_check.maybe_notify_cli("list", stream=non_tty) is False
    assert non_tty.getvalue() == ""

    # --json / mcp / upgrade 不打
    tty = _TtyIO(True)
    assert update_check.maybe_notify_cli("list", is_json=True, stream=tty) is False
    assert update_check.maybe_notify_cli("mcp", stream=tty) is False
    assert update_check.maybe_notify_cli("upgrade", stream=tty) is False
    assert tty.getvalue() == ""

    # 普通命令 + TTY：打一行，当天第二次不再打
    assert update_check.maybe_notify_cli("list", stream=tty) is True
    out = tty.getvalue()
    assert "2026-12-14 · abcdef1" in out and "marglot upgrade" in out
    tty2 = _TtyIO(True)
    assert update_check.maybe_notify_cli("list", stream=tty2) is False
    assert tty2.getvalue() == ""


def test_upgrade_check_refreshes_cache(fake_repo, capsys):
    _, src, bare = fake_repo
    target = _push_update(src, bare, "由 upgrade check 写入")
    assert cli.main(["upgrade", "--check"]) == 1
    capsys.readouterr()
    cached = update_check.read_cache()
    assert cached is not None and cached["available"] is True
    assert cached["remote_commit"] == target
    assert "由 upgrade check 写入" in cached["changelog"]


def test_cli_version_shows_date_and_short_sha_or_fallback(fake_repo, monkeypatch, capsys):
    clone, _, _ = fake_repo
    head = _git(clone, "rev-parse", "HEAD")
    date = _git(clone, "log", "-1", "--format=%cs", "HEAD")
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out.strip()
    assert out == f"marglot {date} · {head[:7]}"

    # 拿不到提交号时退回包版本
    monkeypatch.setattr(upgrade, "installation", lambda: (_ for _ in ()).throw(ValueError("no dist")))
    monkeypatch.setattr(update_check, "_commit_info", lambda *a, **kw: ("", ""))
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"marglot {__version__}"
