# SPDX-License-Identifier: MPL-2.0

"""浏览器端：有新版本时顶栏出现提示、点开可复制升级命令、“此版本不再提示”与设置开关生效。"""

from __future__ import annotations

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
