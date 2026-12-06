"""浏览器端：卡片布局。桌面上卡片之间的缝可拖动（目录、批注侧栏、右侧停靠面板），宽度记在本浏览器、双击恢复，
正文卡片不窄于 --doc-min；版心在正文卡片里居中，批注卡在侧栏卡片里居中；每张可收起的卡片右上角有关闭按钮。
平板不显示分隔条。用 demo 稿件与现写的小 PDF，不读真实稿件。"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
from test_ui_pdf_view import demo_url, wait_until  # noqa: E402,F401  （demo_url 是夹具）

GEOM = """() => {
  const r = (s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return b.width ? [b.left, b.right] : null; };
  const doc = r('#doc');
  const head = r('#rail-head');
  const gap = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--card-gap'));
  let l = Infinity, rt = -Infinity;
  for (const c of document.querySelectorAll('#doc > .row.block:not(.wide) > .cells')) { const b = c.getBoundingClientRect(); if (!b.width) continue; l = Math.min(l, b.left); rt = Math.max(rt, b.right); }
  const textRight = head ? head[0] - gap : doc[1];
  return { gap, toc: r('#toc'), doc, head, panel: r('.card-panel:not([hidden])'), marginL: l - doc[0], marginR: textRight - rt,
    side: document.body.classList.contains('notes-side'), panelOpen: document.body.classList.contains('panel-open'),
    railW: parseFloat(getComputedStyle(document.body).getPropertyValue('--rail-w')), hs: document.documentElement.scrollWidth - innerWidth };
}"""


def drag(page, sel: str, dx: float) -> None:
    box = page.locator(sel).bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y, steps=4)
    page.mouse.move(x + dx, y, steps=4)
    page.mouse.up()
    page.wait_for_timeout(300)


def width(span) -> float:
    return span[1] - span[0]


def test_desktop_splitters_center_and_close(demo_url, browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    page.click("#view-toggle [data-view=zh]")
    wait_until(page, "document.body.classList.contains('notes-side')")
    for sel in ("#split-toc", "#split-rail", "#rail-head .card-close", "#toc-collapse"):
        assert page.is_visible(sel), sel
    assert not page.is_visible("#split-panel")
    g = page.evaluate(GEOM)
    toc0 = width(g["toc"])
    assert abs(g["marginL"] - g["marginR"]) <= 1, g
    assert width(g["head"]) == pytest.approx(g["railW"] + 32, abs=1)

    # 拖宽目录与侧栏：版心仍在正文卡片正中，侧栏卡片跟着变宽
    drag(page, "#split-toc", 80)
    drag(page, "#split-rail", -100)
    g = page.evaluate(GEOM)
    assert width(g["toc"]) == pytest.approx(toc0 + 80, abs=2)
    assert g["railW"] == pytest.approx(400, abs=2) and g["side"]
    assert abs(g["marginL"] - g["marginR"]) <= 1, g
    assert g["hs"] == 0

    # 刷新后保持；方向键微调；双击恢复默认
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    g = page.evaluate(GEOM)
    assert width(g["toc"]) == pytest.approx(toc0 + 80, abs=2) and g["railW"] == pytest.approx(400, abs=2)
    page.focus("#split-toc")
    page.keyboard.press("ArrowRight")
    assert width(page.evaluate(GEOM)["toc"]) == pytest.approx(toc0 + 96, abs=2)
    page.dblclick("#split-toc")
    page.dblclick("#split-rail")
    g = page.evaluate(GEOM)
    assert width(g["toc"]) == pytest.approx(toc0, abs=1) and g["railW"] == 300

    # PDF 面板停靠在右侧：正文卡片让出位置，不被遮住；面板可拖窄，拖宽时正文不窄于 --doc-min
    page.click("#pdf-chip")
    wait_until(page, "document.body.classList.contains('panel-open')")
    assert page.is_visible("#split-panel") and page.is_visible("#pdf-close")
    g = page.evaluate(GEOM)
    assert g["doc"][1] <= g["panel"][0] - g["gap"] + 0.5, g
    w0 = width(g["panel"])
    drag(page, "#split-panel", 100)
    g = page.evaluate(GEOM)
    assert width(g["panel"]) == pytest.approx(w0 - 100, abs=2) and g["doc"][1] <= g["panel"][0] - g["gap"] + 0.5
    drag(page, "#split-panel", -2000)
    g = page.evaluate(GEOM)
    assert width(g["doc"]) >= 560 - 1 and g["hs"] == 0, g
    page.click("#pdf-close")
    wait_until(page, "!document.body.classList.contains('panel-open')")
    assert not page.is_visible("#split-panel")

    # 关闭按钮：侧栏 × 等于点顶栏的侧栏开关，目录 × 收起后左上角把手重新打开
    page.click("#rail-head .card-close")
    wait_until(page, "!document.body.classList.contains('notes-side')")
    assert page.get_attribute("#rail-toggle", "aria-pressed") == "false" and not page.is_visible("#rail-head")
    g = page.evaluate(GEOM)
    assert abs(g["marginL"] - g["marginR"]) <= 1, g
    page.keyboard.press("s")
    wait_until(page, "document.body.classList.contains('notes-side')")
    page.click("#toc-collapse")
    assert not page.is_visible("#toc") and not page.is_visible("#split-toc") and page.is_visible("#toc-handle")
    page.click("#toc-handle")
    assert page.is_visible("#toc") and page.is_visible("#split-toc")
    assert not errors, errors
    ctx.close()


def test_tablet_has_no_splitters_and_sheet_closes(demo_url, browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 820, "height": 1180}, screen={"width": 820, "height": 1180},
                              is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert page.evaluate("[...document.querySelectorAll('.splitter, #rail-head')].every((e) => getComputedStyle(e).display === 'none')")
    page.keyboard.press("f")
    wait_until(page, "!document.querySelector('#pdf-drawer').hidden")
    assert page.is_visible("#pdf-close")
    assert not page.evaluate("document.body.classList.contains('panel-open')"), "触屏上面板是底部抽屉，不挤占正文"
    page.click("#pdf-close")
    wait_until(page, "document.querySelector('#pdf-drawer').hidden")
    ctx.close()


@pytest.fixture
def changed_url(demo_cfg, tmp_path):
    """demo 稿件改动一段中文（工作区相对 HEAD），段头应出现“本轮修改”徽标与“对比”按钮。"""
    from conftest import tbl
    from test_ui_plugins import serve

    from marglot.server import create_app

    tex = demo_cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace("审阅者把中文稿与英文稿并排阅读。", "审阅者把中文稿与英文稿并排逐段阅读。"),
                   encoding="utf-8")
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield url + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.mark.parametrize("view", ["dual", "zh"])
def test_diff_button_visible_and_clickable_in_cards(changed_url, browser, view):
    """卡片布局下改动段落的“对比”按钮悬停可见、没被分隔条或侧栏标题条盖住，点了显示差异（防回归）。"""
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    page.goto(changed_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    page.click(f"#view-toggle [data-view={view}]")
    wait_until(page, "document.querySelectorAll('#doc .act-diff').length > 0")
    row = page.locator("#doc .row:has(.act-diff)").first
    row.scroll_into_view_if_needed()
    row.locator(".row-head").hover()
    page.wait_for_timeout(300)
    hit = page.evaluate("""() => { const b = document.querySelector('#doc .act-diff').getBoundingClientRect();
      const e = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      return { w: b.width, opacity: +getComputedStyle(document.querySelector('#doc .act-diff').closest('.row-actions')).opacity, top: !!(e && e.closest('.act-diff')) }; }""")
    assert hit["w"] > 0 and hit["opacity"] > 0.5 and hit["top"], hit
    page.click("#doc .act-diff")
    wait_until(page, "!!document.querySelector('#doc .row.view-diff .cell .diff')")
    ctx.close()
