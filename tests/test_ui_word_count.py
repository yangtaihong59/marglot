"""浏览器端：正文窗口词数 / 字数与字符数统计。
覆盖：中/英/双语视图切换、设置开关生效与持久化（关闭后不显示且不做计算）、
选区统计（排除公式）与取消选中恢复、改稿刷新自动更新、窄桌面窗/平板/手机不挤掉进度与未读跳转按钮。"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve  # noqa: E402
from test_ui_layout_touch import drag_h_split_to_x  # noqa: E402
from test_ui_mobile import TABLET, assert_hit, box, no_hscroll, open_phone  # noqa: E402
from test_ui_shell import open_shell  # noqa: E402

from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
FOOT = f"{W1} .doc-foot"


def test_word_count_views_toggle_and_persistence(live_url, browser):
    """桌面宽窗：双语/中/英统计格式正确；设置开关关闭后隐藏且不做计算，刷新保持选择，重开恢复。"""
    ctx, page, errors = open_shell(browser, live_url, viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.wait_for_selector(f"{FOOT}:not([hidden])")
    assert page.is_hidden("#doc-stat"), "桌面端仅显示在正文窗口底栏，不重复显示在顶栏"

    dual_text = page.inner_text(FOOT)
    assert re.search(r"中 [\d,]+ 字 / [\d,]+ 字符 · 英 [\d,]+ 词 / [\d,]+ 字符", dual_text), dual_text

    # 切中文视图
    page.click(f'{W1} .win-tools [data-view="zh"]')
    zh_text = page.inner_text(FOOT)
    assert re.fullmatch(r"[\d,]+ 字 / [\d,]+ 字符", zh_text), zh_text

    # 切英文视图
    page.click(f'{W1} .win-tools [data-view="en"]')
    en_text = page.inner_text(FOOT)
    assert re.fullmatch(r"[\d,]+ 词 / [\d,]+ 字符", en_text), en_text

    # 切回双语
    page.click(f'{W1} .win-tools [data-view="dual"]')
    assert page.inner_text(FOOT) == dual_text

    # 设置窗口开关：默认开；关闭后底栏隐藏、info().counts 为 null（不做计算）且记住选择
    page.click("#settings-btn")
    cb = page.locator('.settings-pane input[data-pref="wordCount"]')
    assert cb.is_checked()
    assert "正文显示字数统计" in cb.locator("..").inner_text()
    cb.uncheck()
    assert page.is_hidden(FOOT)
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:wordCount'))") is False
    assert page.evaluate("Tiling.env.focusedDoc().inst.info().counts") is None

    # 刷新页面后保持关闭
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{W1} .doc-root > .row")
    assert page.is_hidden(FOOT)
    assert page.evaluate("Tiling.env.focusedDoc().inst.info().counts") is None

    # 重新打开：立刻恢复显示
    page.locator('.settings-pane input[data-pref="wordCount"]').check()
    page.wait_for_selector(f"{FOOT}:not([hidden])")
    assert re.search(r"中 [\d,]+ 字 / [\d,]+ 字符 · 英 [\d,]+ 词 / [\d,]+ 字符", page.inner_text(FOOT))
    assert errors == []
    ctx.close()


def test_word_count_selection_excludes_math_and_restores(live_url, browser):
    """选中文字时额外显示选中统计（排除公式），取消选中后恢复。"""
    ctx, page, errors = open_shell(browser, live_url, viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.wait_for_selector(f"{FOOT}:not([hidden])")

    # 英文视图：选中包含行内公式的一整段，验证选中统计不含公式文字
    page.click(f'{W1} .win-tools [data-view="en"]')
    expected_en = page.evaluate(f"""() => {{
        const p = [...document.querySelectorAll('{W1} .doc-root > .row.block .cell.en .content p')]
            .find((el) => el.querySelector('.math') && el.textContent.trim().length > 40);
        const r = document.createRange();
        r.selectNodeContents(p);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
        return window.WordCount.countText(window.WordCount.extractText(p.innerHTML));
    }}""")
    page.wait_for_selector(f"{FOOT} .wc-sel:not([hidden])")
    sel_text = page.inner_text(f"{FOOT} .wc-sel")
    assert f"选中 {expected_en['words']:,} 词 / {expected_en['chars']:,} 字符" in sel_text, (sel_text, expected_en)

    # 取消选中后恢复（.wc-sel 隐藏，全文统计仍在）
    page.evaluate("window.getSelection().removeAllRanges()")
    page.wait_for_selector(f"{FOOT} .wc-sel", state="hidden")
    assert re.fullmatch(r"[\d,]+ 词 / [\d,]+ 字符", page.inner_text(FOOT))

    # 中文视图：选中中文段，单位为“字”
    page.click(f'{W1} .win-tools [data-view="zh"]')
    expected_zh = page.evaluate(f"""() => {{
        const p = [...document.querySelectorAll('{W1} .doc-root > .row.block .cell.zh .content p')]
            .find((el) => el.textContent.trim().length > 20);
        const r = document.createRange();
        r.selectNodeContents(p);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
        return window.WordCount.countText(window.WordCount.extractText(p.innerHTML));
    }}""")
    page.wait_for_selector(f"{FOOT} .wc-sel:not([hidden])")
    zh_sel = page.inner_text(f"{FOOT} .wc-sel")
    assert f"选中 {expected_zh['words']:,} 字 / {expected_zh['chars']:,} 字符" in zh_sel, (zh_sel, expected_zh)

    page.evaluate("window.getSelection().removeAllRanges()")
    page.wait_for_selector(f"{FOOT} .wc-sel", state="hidden")
    assert errors == []
    ctx.close()


def test_word_count_narrow_desktop_tablet_and_phone(live_url, browser):
    """窄桌面窗、平板（宽/窄）与手机：放不下时缩短为最短形式，不得挤掉已读进度与未读跳转按钮。"""
    # 1. 窄桌面窗（拖窄至 ~360 px）：切为最短形式，无横溢
    ctx, page, errors = open_shell(browser, live_url, viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.evaluate("for (const [id, w] of Object.entries(Tiling.state.windows)) if (w.app !== 'doc') Tiling.run('close', null, id)")
    page.evaluate("Tiling.open({app: 'help', state: {}})")
    page.wait_for_selector(".help-pane")
    drag_h_split_to_x(page, 374)
    narrow_text = page.inner_text(FOOT)
    assert re.fullmatch(r"[\d.]+k? [字词]", narrow_text), narrow_text
    assert page.evaluate(f"document.querySelector('{FOOT}').scrollWidth <= document.querySelector('{FOOT}').clientWidth + 1")
    assert errors == []
    ctx.close()

    # 2. 平板：横屏宽时完整显示，竖屏 744/600 缩为最短形式且不移动/不挤掉“正文 · 已读 N/M 段”与“↑上一段未读 / ↓下一段未读”
    ctx, page, errors = open_shell(browser, live_url, **TABLET, reduced_motion="reduce")
    page.set_viewport_size({"width": 1180, "height": 820})
    page.wait_for_selector("#doc-stat:not([hidden])")
    assert page.is_hidden(FOOT), "触屏仅显示在底部栏 #mbar，不重复显示 .doc-foot"
    assert re.search(r"中 [\d,]+ 字 / [\d,]+ 字符 · 英 [\d,]+ 词 / [\d,]+ 字符", page.inner_text("#doc-stat"))

    page.set_viewport_size({"width": 744, "height": 1133})
    assert re.fullmatch(r"[\d.]+k? [字词]", page.inner_text("#doc-stat"))
    centers = [box(page, sel)["x"] + box(page, sel)["width"] / 2 for sel in ("#unread-prev", "#unread-next")]
    assert centers == [552, 672], centers
    assert page.is_visible("#progress-text") and page.inner_text("#progress-doc") == "正文"
    for sel in ("#unread-prev", "#unread-next"):
        assert_hit(page, sel)
    assert box(page, "#progress")["x"] + box(page, "#progress")["width"] <= box(page, "#doc-stat")["x"] + 1
    assert box(page, "#doc-stat")["x"] + box(page, "#doc-stat")["width"] <= box(page, "#unread-prev")["x"] + 1

    page.set_viewport_size({"width": 600, "height": 1024})
    assert page.is_visible("#doc-stat") and page.is_visible("#progress-text")
    for sel in ("#unread-prev", "#unread-next"):
        assert_hit(page, sel)
    no_hscroll(page)
    assert errors == []
    ctx.close()

    # 3. 手机 390×844：底栏显示最短形式，所有 44 px 触控键无挤压/重叠
    ctx, page, errors = open_phone(browser, live_url, reduced_motion="reduce")
    page.wait_for_selector("#doc-stat:not([hidden])")
    assert re.fullmatch(r"[\d.]+k? [字词]", page.inner_text("#doc-stat"))
    for sel in ("#m-wins", "#m-toc", "#unread-prev", "#unread-next", "#m-launch"):
        assert_hit(page, sel)
    no_hscroll(page)
    assert errors == []
    ctx.close()


def test_word_count_updates_after_manuscript_edit(demo_cfg, tmp_path, browser):
    """改稿刷新后正文词数与字符数自动更新。"""
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        page.wait_for_selector(f"{FOOT}:not([hidden])")
        page.click(f'{W1} .win-tools [data-view="zh"]')
        before = page.inner_text(FOOT)
        m0 = re.match(r"([\d,]+) 字 / ([\d,]+) 字符", before)
        assert m0, before
        w0 = int(m0[1].replace(",", ""))

        tex = demo_cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
        tex.write_text(tex.read_text(encoding="utf-8") + "\n\n新增十个汉字用于验证统计更新。\n", encoding="utf-8")
        page.evaluate("Tiling.env.reloadDoc('demo', 'main')")
        page.wait_for_function(
            """([sel, prev]) => { const el = document.querySelector(sel); return el && el.textContent !== prev; }""",
            arg=[f"{FOOT} .wc-full", before],
        )
        after = page.inner_text(FOOT)
        m1 = re.match(r"([\d,]+) 字 / ([\d,]+) 字符", after)
        assert m1 and int(m1[1].replace(",", "")) == w0 + 14, (before, after)
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
