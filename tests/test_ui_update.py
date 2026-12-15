# SPDX-License-Identifier: MPL-2.0

"""浏览器端：有新版本时顶栏出现提示、点开可复制升级命令、“此版本不再提示”与设置开关生效。"""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, wait_until  # noqa: E402
from marglot import update_check  # noqa: E402
from marglot.server import create_app  # noqa: E402


def _open(browser, url, pid="demo"):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    single_doc_layout(ctx, pid)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("""
        window.__copied = '';
        Object.defineProperty(navigator, 'clipboard', {
          value: { writeText: async (text) => { window.__copied = text; } },
          configurable: true,
        });
    """)
    page.goto(url)
    page.wait_for_selector(".win .doc-root > .row")
    return ctx, page, errors


def test_update_notice_popover_copy_dismiss_and_settings(browser, demo_cfg, tmp_path, monkeypatch):
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    # 防止后台线程访问真实 git
    monkeypatch.setattr(update_check, "check_once", lambda **kw: None)
    server, thread, url = serve(app)
    try:
        # 1. 无更新时顶栏不显示任何提示
        ctx, page, errors = _open(browser, url)
        wait_until(page, "!!window.Tiling.env.updateState()")
        assert page.locator("#update-chip").is_hidden()

        # 2. 写入假更新缓存后刷新：顶栏出现“有新版本”
        sha1 = "a1b2c3d" + "0" * 33
        update_check.write_cache({
            "checked_at": time.time(),
            "local_version": "0.1.0",
            "local_commit": "1111111" + "0" * 33,
            "local_date": "2026-12-10",
            "remote_version": "0.1.0",
            "remote_commit": sha1,
            "remote_date": "2026-12-14",
            "available": True,
            "commits": 3,
            "changelog": ["后台自动检查新版本", "修复窄窗排版"],
        })
        page.evaluate("() => window.Tiling.env.checkUpdate()")
        page.wait_for_selector("#update-chip:not([hidden])")
        assert page.locator("#update-chip").inner_text().strip() == "有新版本"

        # 3. 点开小面板：核对版本、要点并一键复制 marglot upgrade
        page.click("#update-chip")
        page.wait_for_selector("#update-pop:not([hidden])")
        pop_text = page.locator("#update-pop").inner_text()
        assert "2026-12-14 · a1b2c3d" in pop_text
        assert "后台自动检查新版本" in pop_text
        assert "marglot upgrade" in pop_text

        page.click("#update-pop .up-copy")
        wait_until(page, "window.__copied === 'marglot upgrade'")
        assert page.locator("#update-pop .up-copy").inner_text().strip() == "已复制"

        # 4. 点击“此版本不再提示”：提示与面板收起，刷新页面后仍不再显示
        page.click("#update-pop .up-dismiss")
        page.wait_for_selector("#update-chip", state="hidden")
        assert page.locator("#update-pop").is_hidden()
        page.reload()
        page.wait_for_selector(".win .doc-root > .row")
        wait_until(page, "!!window.Tiling.env.updateState()")
        assert page.locator("#update-chip").is_hidden()

        # 5. 发布更新的提交：提示再次出现；在设置“常规”页关闭“自动检查更新”后立即隐藏
        sha2 = "b2c3d4e" + "0" * 33
        update_check.write_cache({
            "checked_at": time.time(),
            "local_version": "0.1.0",
            "local_commit": "1111111" + "0" * 33,
            "local_date": "2026-12-10",
            "remote_version": "0.1.0",
            "remote_commit": sha2,
            "remote_date": "2026-12-15",
            "available": True,
            "commits": 4,
            "changelog": ["再次更新"],
        })
        page.evaluate("() => window.Tiling.env.checkUpdate()")
        page.wait_for_selector("#update-chip:not([hidden])")

        page.click("#settings-btn")
        page.wait_for_selector(".settings-pane .s-auto-update")
        assert page.locator(".settings-pane .s-auto-update").is_checked()
        page.click(".settings-pane .s-auto-update")
        page.wait_for_selector("#update-chip", state="hidden")
        assert not page.locator(".settings-pane .s-auto-update").is_checked()
        assert update_check.read_prefs()["auto_update_check"] is False

        # 重新打开开关后提示恢复
        page.click(".settings-pane .s-auto-update")
        page.wait_for_selector("#update-chip:not([hidden])")
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_one_click_upgrade_ui_flow_and_restart_overlay(browser, demo_cfg, tmp_path, monkeypatch):
    """浏览器端：面板按钮、未保存检测、确认框文案、阶段进度、失败提示、重启覆盖层自动恢复与非本机权限禁用。"""
    monkeypatch.delenv("MARGLOT_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(update_check, "check_once", lambda **kw: None)
    sha_old = "1111111" + "0" * 33
    sha_new = "a1b2c3d" + "0" * 33
    monkeypatch.setattr(
        update_check,
        "local_info",
        lambda: {"version": "0.1.0", "commit": sha_old, "date": "2026-12-10"},
    )
    update_check.write_cache({
        "checked_at": time.time(),
        "local_version": "0.1.0",
        "local_commit": sha_old,
        "local_date": "2026-12-10",
        "remote_version": "0.1.0",
        "remote_commit": sha_new,
        "remote_date": "2026-12-14",
        "available": True,
        "commits": 3,
        "changelog": ["网页一键升级并重启", "自动接回阅读状态"],
    })

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    mode = {"kind": "fail"}
    stage_gate = threading.Event()
    stage_entered = threading.Event()
    restarted: list[str] = []

    def fake_upgrade(result: dict, on_stage) -> None:
        if mode["kind"] == "fail":
            on_stage("checking")
            raise ValueError("有本地改动，已停止。请在 /tmp/repo 核对：\n   M static/shell/update.js")
        on_stage("checking")
        on_stage("pulling")
        stage_entered.set()
        assert stage_gate.wait(timeout=8.0)
        on_stage("reinstalling")
        on_stage("verifying")
        result.update(
            status="upgraded",
            current="0.1.0",
            target="0.1.0",
            commit=sha_new,
            commit_date="2026-12-14",
        )
        update_check.record_upgraded(result)

    app.upgrader._upgrade_fn = fake_upgrade
    app.upgrader._verify_fn = lambda: "marglot 2026-12-14 · a1b2c3d"
    app.upgrader.set_restart_handler(lambda ver: restarted.append(ver))

    server, thread, url = serve(app)
    try:
        ctx, page, errors = _open(browser, url)
        page.wait_for_selector("#update-chip:not([hidden])")
        page.click("#update-chip")
        page.wait_for_selector("#update-pop:not([hidden])")

        # 1. 面板出现“复制命令”和“升级并重启”按钮
        assert page.locator("#update-pop .up-copy").is_visible()
        assert page.locator("#update-pop .up-upgrade").is_visible()
        assert page.locator("#update-pop .up-upgrade").inner_text().strip() == "升级并重启"

        # 2. 有未保存修改时先拦住提示保存或取消，不弹确认框
        page.evaluate("""() => {
          const ta = document.createElement('textarea');
          ta.id = 'unsaved-src';
          ta.value = '未保存源码修改';
          document.body.append(ta);
        }""")
        page.click("#update-pop .up-upgrade")
        page.wait_for_selector("#update-pop .up-warn")
        assert "保存或取消" in page.locator("#update-pop .up-warn").inner_text()
        assert not page.locator("#upgrade-dialog[open]").count()
        page.evaluate("() => document.getElementById('unsaved-src').remove()")

        # 3. 点击“升级并重启”弹出确认框，写明“从 <当前> 升级到 <最新>”；点取消不触发
        page.click("#update-pop .up-upgrade")
        page.wait_for_selector("#upgrade-dialog[open]")
        assert page.locator("#upgrade-desc").inner_text().strip() == "从 2026-12-10 · 1111111 升级到 2026-12-14 · a1b2c3d"
        page.click("#upgrade-dialog button[value=cancel]")
        page.wait_for_selector("#upgrade-dialog", state="hidden")

        # 4. 失败路径：面板显示与 CLI 相同的错误文本，服务继续运行，按钮可重试
        page.click("#update-pop .up-upgrade")
        page.wait_for_selector("#upgrade-dialog[open]")
        page.click("#upgrade-confirm")
        page.wait_for_selector("#update-pop .up-error")
        err_text = page.locator("#update-pop .up-error").inner_text()
        assert "有本地改动，已停止" in err_text and "static/shell/update.js" in err_text
        assert not page.locator("#update-pop .up-upgrade").is_disabled()
        assert restarted == []

        # 5. 成功路径：显示四阶段进度，验证通过后推送重启事件 -> 覆盖层显示 -> 服务恢复后自动消失并提示已升级
        mode["kind"] = "ok"
        page.click("#update-pop .up-upgrade")
        page.wait_for_selector("#upgrade-dialog[open]")
        page.click("#upgrade-confirm")
        assert stage_entered.wait(timeout=5.0)
        page.wait_for_selector("#update-pop .up-step[data-stage=pulling].is-active")
        assert page.locator("#update-pop .up-step[data-stage=checking].is-done").count() == 1
        assert page.locator("#update-chip").inner_text().strip() == "升级中…"

        stage_gate.set()
        page.wait_for_selector("#restart-overlay:not([hidden])")
        assert "正在重启" in page.locator("#restart-overlay").inner_text()
        assert app.upgrader.wait(timeout=5.0)
        assert restarted == ["2026-12-14 · a1b2c3d"]

        # 模拟重启完成：本地版本已更新，upgrade 状态回到 idle
        monkeypatch.setattr(
            update_check,
            "local_info",
            lambda: {"version": "0.1.0", "commit": sha_new, "date": "2026-12-14"},
        )
        app.upgrader._set_state(**app.upgrader._idle_state())
        page.wait_for_selector("#restart-overlay", state="hidden", timeout=5000)
        page.wait_for_selector("#update-pop:not([hidden])")
        assert "已升级到 2026-12-14 · a1b2c3d" in page.locator("#update-pop").inner_text()
        assert page.locator("#update-chip").is_hidden()

        # 6. 非本机访问被拒时按钮置灰并提示“只能在运行服务的电脑上升级”
        page.click("#update-pop .up-done-ok")
        page.evaluate("""() => {
          window.Tiling.env.emit('update', {
            ...window.Tiling.env.updateState(),
            notice: true,
            available: true,
            can_upgrade: false,
            latest: { version: '0.1.0', commit: 'ffffffff00000000000000000000000000000000', short: 'fffffff', date: '2026-12-16', label: '2026-12-16 · fffffff' },
          });
        }""")
        page.wait_for_selector("#update-chip:not([hidden])")
        page.click("#update-chip")
        page.wait_for_selector("#update-pop .up-upgrade:disabled")
        assert "只能在运行服务的电脑上升级" in page.locator("#update-pop").inner_text()

        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
