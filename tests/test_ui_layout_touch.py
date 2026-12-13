"""浏览器端：窄窗排版与触屏命中区回归测试（样式与尺寸类）。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve  # noqa: E402
from test_ui_mobile import TABLET, assert_hit, open_phone  # noqa: E402
from test_ui_shell import open_shell  # noqa: E402

from marglot.ext.evidence import evidence as ev  # noqa: E402
from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"


def drag_h_split_to_x(page, target_x: float) -> None:
    sp = page.locator(".split.h").first.bounding_box()
    sx, sy = sp["x"] + sp["width"] / 2, sp["y"] + sp["height"] / 2
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(target_x, sy, steps=6)
    page.mouse.up()
    page.wait_for_timeout(200)


def test_narrow_desktop_unread_dot_filter_checkbox_help_and_evidence(cfg, tmp_path, browser):
    """360 px 桌面窄窗：未读圆点不裁切、骨架勾选框靠右对齐、快捷键上下排无横溢、证据切为两行卡片。"""
    ev_root = tmp_path / "ev"
    paper = cfg.paper("example")
    store = ev.EvidenceStore(ev_root / paper.name, pdf_base=paper.dir)
    store.save_claims([
        {"type": "literature", "anchor": {"para": "res-03", "quote": {"zh": "测试引文内容"}, "cite": ["demo-a"]},
         "evidence": [], "sources": [{"bib": "demo-a", "title": "Demo", "year": "2026", "pdf_status": "source_unavailable"}]},
    ])
    app = create_app(cfg, "example", tmp_path / "state", evidence_repo=ev_root)
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_shell(browser, url, viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page.evaluate("for (const [id, w] of Object.entries(Tiling.state.windows)) if (w.app !== 'doc') Tiling.run('close', null, id)")
        page.evaluate("Tiling.open({app: 'help', state: {}})")
        page.wait_for_selector(".help-pane .k-del")

        # 左侧正文窗拖窄至 ~360 px：未读圆点完全落在窗口内容区内
        drag_h_split_to_x(page, 374)
        dot_left = page.evaluate(f"""() => {{
            const win = document.querySelector('{W1}');
            const body = win.querySelector('.win-body');
            const head = win.querySelector('.row.block.is-unread > .row-head');
            return head.getBoundingClientRect().left + parseFloat(getComputedStyle(head, '::before').left) - body.getBoundingClientRect().left;
        }}""")
        assert dot_left >= 1, dot_left

        # 筛选面板：段首显示骨架主张与相邻勾选框对齐（先标签后控件）
        page.click(f"{W1} .f-btn")
        page.wait_for_selector(f"{W1} .doc-panel .skel-margin-on")
        skel = page.evaluate(f"""() => {{
            const panel = document.querySelector('{W1} .doc-panel');
            const cb = panel.querySelector('.skel-margin-on');
            const lbl = cb.closest('label');
            const span = lbl.querySelector('span');
            const ref = panel.querySelector('.f-diff');
            return {{
                ok: lbl.classList.contains('check') && span.compareDocumentPosition(cb) === Node.DOCUMENT_POSITION_FOLLOWING,
                dx: Math.abs(cb.getBoundingClientRect().x - ref.getBoundingClientRect().x),
            }};
        }}""")
        assert skel["ok"] and skel["dx"] <= 2, skel
        page.click(f"{W1} .f-btn")

        # 右侧快捷键窗拖窄至 ~360 px：上下排、无横向溢出、aria-label 写清命令和组合
        drag_h_split_to_x(page, 1440 - 374)
        help_info = page.evaluate("""() => {
            const win = document.querySelector('.win:has(.help-pane)');
            const body = win.querySelector('.win-body');
            const dt = win.querySelector('.kedit dt'), dd = win.querySelector('.kedit dd');
            return {
                overflow: body.scrollWidth - body.clientWidth,
                stacked: dd.getBoundingClientRect().top >= dt.getBoundingClientRect().bottom - 1,
                delAria: win.querySelector('.k-del').getAttribute('aria-label'),
                addAria: win.querySelector('.k-add').getAttribute('aria-label'),
            };
        }""")
        assert help_info["overflow"] <= 0 and help_info["stacked"], help_info
        assert "删除组合" in help_info["delAria"] and "录入组合" in help_info["addAria"], help_info

        # 替换为证据窗并保持 ~360 px：由容器宽度触发两行卡片布局、引文可见无横溢
        page.evaluate("Tiling.run('close', null, document.querySelector('.win:has(.help-pane)').dataset.id)")
        page.evaluate("Tiling.open({app: 'evidence', state: {}})")
        page.wait_for_selector(".ev-overview tr[data-claim]")
        drag_h_split_to_x(page, 1440 - 374)
        ev_info = page.evaluate("""() => {
            const win = document.querySelector('.win:has(.ev-overview)');
            const body = win.querySelector('.win-body');
            const thead = win.querySelector('.ev-table thead');
            const tr = win.querySelector('.ev-table tr[data-claim]');
            const qr = tr.querySelector('.ev-q').getBoundingClientRect();
            return {
                overflow: body.scrollWidth - body.clientWidth,
                theadHidden: getComputedStyle(thead).display === 'none',
                trDisplay: getComputedStyle(tr).display,
                quoteVisible: qr.width > 80 && qr.right <= win.getBoundingClientRect().right + 1,
            };
        }""")
        assert ev_info["overflow"] <= 0 and ev_info["theadHidden"] and ev_info["trDisplay"] == "grid" and ev_info["quoteVisible"], ev_info
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_phone_touch_targets_and_tablet_menu(live_url, browser):
    """手机：窗头分段与漏斗、筛选选择器、底部面板收起键、设置与快捷键按钮均达 44 px 且字号 ≥ 16；平板菜单不含浮动。"""
    ctx, page, errors = open_phone(browser, live_url, reduced_motion="reduce")
    for sel in (
        f'{W1} .win-tools .seg [data-view="zh"]',
        f'{W1} .win-tools .seg [data-view="dual"]',
        f'{W1} .win-tools .seg [data-view="en"]',
        f"{W1} .win-tools .f-btn",
        f"{W1} .win-more",
        f'{W1} [data-wm="close"]',
    ):
        assert_hit(page, sel)

    # 筛选面板选择器：高 ≥ 44，字号 ≥ 16
    page.tap(f"{W1} .f-btn")
    page.wait_for_selector(f"{W1} .doc-panel .nv-round")
    sels = page.eval_on_selector_all(
        f"{W1} .doc-panel select",
        "els => els.map(e => ({h: e.getBoundingClientRect().height, fs: parseFloat(getComputedStyle(e).fontSize)}))",
    )
    assert sels and all(s["h"] >= 44 and s["fs"] >= 16 for s in sels), sels
    page.tap(f"{W1} .f-btn")

    # 窗口与工作区底部面板收起键 ≥ 44×44
    page.tap("#m-wins")
    page.wait_for_selector("#m-sheet:not([hidden]) .m-sheet-head [data-sheet-close]")
    assert_hit(page, "#m-sheet .m-sheet-head [data-sheet-close]")
    page.tap("#m-sheet .m-sheet-head [data-sheet-close]")

    # 设置页：mainMod 选择器 ≥ 44 / 16px，外观分段按钮 ≥ 44×44
    page.tap("#settings-btn")
    page.wait_for_selector(".settings-pane .s-mainmod")
    mm = page.eval_on_selector(
        ".settings-pane .s-mainmod",
        "e => ({h: e.getBoundingClientRect().height, fs: parseFloat(getComputedStyle(e).fontSize)})",
    )
    assert mm["h"] >= 44 and mm["fs"] >= 16, mm
    for i in range(page.locator(".settings-pane .seg button").count()):
        b = page.locator(".settings-pane .seg button").nth(i).bounding_box()
        assert b["width"] >= 44 and b["height"] >= 44, b

    # 快捷键页：无横溢，删除 × 与录入 ＋ 均 ≥ 44×44
    page.evaluate("Tiling.run('help')")
    page.wait_for_selector(".help-pane .k-del")
    assert page.eval_on_selector(".win:not(.behind) .win-body", "e => e.scrollWidth <= e.clientWidth")
    page.locator('.help-pane dt[data-id="close"]').scroll_into_view_if_needed()
    assert_hit(page, '.help-pane dt[data-id="close"] .k-del')
    assert_hit(page, '.help-pane dt[data-id="close"] .k-add')
    assert errors == []
    ctx.close()

    # 平板两格菜单：不列浮动、切开与切换分割方向
    ctx2, page2, errors2 = open_shell(browser, live_url, **TABLET, reduced_motion="reduce")
    page2.tap("#m-toc")
    page2.wait_for_selector(".win:has(.toc-app) .win-more")
    assert_hit(page2, ".win:has(.toc-app) .win-more")
    page2.tap(".win:has(.toc-app) .win-more")
    menu_text = page2.inner_text("#win-menu")
    assert "全屏" in menu_text and "浮动" not in menu_text and "左右切开" not in menu_text, menu_text
    assert errors2 == []
    ctx2.close()
