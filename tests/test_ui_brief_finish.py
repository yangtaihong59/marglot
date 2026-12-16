"""会话选择器、完整待决数与版本保护的简报完结。"""
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from conftest import serve, single_doc_layout
from marglot.server import create_app


@pytest.fixture
def board(demo_cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.briefs
    assert tmp_path in store.root.parents
    for i in range(170):
        store.set(f"sample-{i}", {
            "title": ["海试数据对齐方案", "评估样本范围", "定位结果可视化"][i % 3],
            "state": "waiting" if i < 18 else "done",
            "area": "海试分析", "order": i+1,
            "summary": "两组轨迹的采样间隔不同，建议以参考轨迹的时间戳为准。",
            "next": "确认后更新图表",
            "detail": "## 时间对齐\n\n请核对起止时刻，保留原始采样记录。",
        }, session="超长会话名称用于验证窗口标题栏宽度" if i == 2 else "数据分析")
    server, thread, url = serve(app)
    try:
        yield url, store
    finally:
        server.should_exit = True
        thread.join(5)


def capture(page, label):
    if dest := os.environ.get("BRIEF_SCREENSHOTS"):
        page.screenshot(path=Path(dest) / f"{label}.png")


def check_header(page):
    header = page.locator(".win-head:has(.br-tools)")
    result = header.evaluate("""el=>{
      const box = sel=>el.querySelector(sel).getBoundingClientRect();
      const tools=box('.win-tools'), count=box('.br-count'), picker=box('.br-tools');
      return {overflow:count.width && count.right>tools.right+.5,
              centered:Math.abs(picker.top+picker.bottom-el.getBoundingClientRect().top-el.getBoundingClientRect().bottom)<=2,
              picker:picker.width, height:picker.height,
              native:box('.br-session').height, head:el.clientHeight,
              arrow:getComputedStyle(el.querySelector('.br-tools'),'::after').content};
    }""")
    assert result["centered"] and not result["overflow"] and result["picker"] > 20, result
    assert result["native"] == result["height"] <= result["head"], result
    assert "▾" in result["arrow"]


def test_finish_restore(board, browser):
    url, store = board
    with browser.new_context(viewport={"width": 1115, "height": 820}, reduced_motion="reduce") as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(6000)
        page.goto(url, wait_until="networkidle")
        page.click("#briefs-chip")
        first = page.locator('.br-card[data-id="sample-0"]')
        action = first.locator(".br-action")
        expect(action).to_have_text("完结简报")
        expect(page.locator(".bh-meta .br-action")).to_have_text("完结简报")
        check_header(page)
        expect(page.locator(".br-count")).to_be_visible()
        assert "18 待决" in page.inner_text(".br-count")
        capture(page, "desktop")
        with page.expect_response("**/briefs/sample-0/complete") as resp:
            action.click()
        assert resp.value.ok and resp.value.request.post_data_json == {"if_version": 1}
        expect(page.locator("#briefs-chip")).to_have_text("简报 待决 17")
        expect(page.locator(".br-waiting .br-card")).to_have_count(17)
        expect(page.locator(".bh-meta .br-action")).to_have_text("撤回完结")
        assert store.get("sample-0")["state"] == "done"
        expect(first).to_be_hidden()
        capture(page, "complete")
        page.reload(wait_until="networkidle")
        page.click(".br-done > summary")
        expect(action).to_have_text("撤回完结")
        assert not page.locator('.br-card[data-id="sample-19"] .br-action').count()
        action.click()
        expect(page.locator("#briefs-chip")).to_have_text("简报 待决 18")
        expect(first.locator(".br-action")).to_have_text("完结简报")
        assert store.get("sample-0")["version"] == 3
        page.locator(".bh-meta [data-action=complete]").click()
        expect(page.locator("#briefs-chip")).to_have_text("简报 待决 17")
        page.locator("#toast button").click()
        expect(page.locator("#briefs-chip")).to_have_text("简报 待决 18")
        page.locator(".br-session").select_option("超长会话名称用于验证窗口标题栏宽度")
        expect(page.locator(".br-card")).to_have_count(1)
        for width in [1240, 1050, 955, 860, 790]:
            page.set_viewport_size({"width": width, "height": 820})
            page.wait_for_timeout(160)
            check_header(page)
        assert not errors, errors


def test_phone(board, browser):
    url, store = board
    size = {"width": 390, "height": 844}
    with browser.new_context(viewport=size, screen=size, has_touch=True, is_mobile=True, reduced_motion="reduce") as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(6000)
        page.goto(url, wait_until="networkidle")
        page.evaluate("async()=>{const x=await Tiling.env.openBriefs(); Tiling.run('select', x.briefs)}")
        first = page.locator('.br-card[data-id="sample-0"] .br-action')
        first.wait_for()
        check_header(page)
        capture(page, "phone")
        first.tap()
        expect(page.locator(".br-waiting .br-card")).to_have_count(17)
        assert store.get("sample-0")["state"] == "done"
        page.tap("#toast button")
        expect(page.locator(".br-waiting .br-card")).to_have_count(18)
