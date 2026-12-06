"""浏览器端：PDF 阅读器（插件 pdf-view，本地 pdf.js）。默认收起；展开后渲染文字层、可搜索、缩放、翻到末页，
中 / 英与正文 / 补充材料可切换，开合状态记在本浏览器；同步滚动两向跟随、⌥ + 单击按句互相定位；平板上是底部抽屉、
能翻到最后一页。用 demo 稿件（pdflatex -synctex=1 现编译，撑到多页），不读真实稿件。"""

from __future__ import annotations

import shutil

import pytest

from marglot.server import create_app

sync_api = pytest.importorskip("playwright.sync_api")
from conftest import tbl  # noqa: E402
from test_pdf_view import build_demo, tiny_pdf  # noqa: E402
from test_ui_plugins import serve  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex 编译 demo 稿件")


@pytest.fixture
def demo_url(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    build_demo(ms, filler=12)
    (ms / "supplementary.tex").write_text("\\documentclass{article}\n\\begin{document}\nS\n\\end{document}\n", encoding="utf-8")
    (ms / "build" / "supplementary.pdf").write_bytes(tiny_pdf(2))
    (ms / "zh" / "build").mkdir(parents=True, exist_ok=True)
    (ms / "zh" / "build" / "main.pdf").write_bytes(tiny_pdf(2))
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield url + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


def wait_until(page, js: str, tries: int = 100) -> None:
    """页面的 CSP 不允许 eval，wait_for_function 用不了：改为轮询 evaluate。"""
    for _ in range(tries):
        if page.evaluate(js):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"等不到：{js}")


def open_reader(page, lang: str = "en") -> None:
    page.click("#pdf-chip")
    page.wait_for_selector("#pdf-lang button")
    page.click(f"#pdf-lang [data-lang={lang}]")
    page.wait_for_selector("#pdf-viewer .page .textLayer span", timeout=30000)


def page_no(page) -> int:
    return int(page.input_value("#pdf-page") or 0)


def test_reader_text_search_zoom_and_pages(demo_url, browser):
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert page.is_visible("#pdf-chip") and not page.is_visible("#pdf-drawer")
    open_reader(page)
    assert page.inner_text("#pdf-lang").split() == ["中文", "英文"]
    assert page.inner_text("#pdf-doc").split() == ["正文", "补充材料"]
    first = page.evaluate("document.querySelector('#pdf-viewer .page[data-page-number=\"1\"] .textLayer').textContent")
    assert "paragraph00openshere" in first.replace(" ", "").lower()
    n = page.evaluate("document.querySelectorAll('#pdf-viewer .page').length")
    assert n >= 2 and page.inner_text("#pdf-npages") == f"/ {n}"
    # 搜索：命中计数与高亮
    page.fill("#pdf-find", "adjustments")
    wait_until(page, "/^\\d+\\/\\d+$/.test(document.querySelector('#pdf-find-n').textContent) && +document.querySelector('#pdf-find-n').textContent.split('/')[1] >= 12")
    wait_until(page, "document.querySelectorAll('#pdf-viewer .textLayer .highlight').length > 0")
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('#pdf-find-n').textContent.startsWith('2/')")
    # 缩放：100% 时比例是 CSS 像素（4/3），再回到适合宽度
    page.select_option("#pdf-zoom", "1")
    wait_until(page, "Math.abs(parseFloat(getComputedStyle(document.querySelector('#pdf-viewer')).getPropertyValue('--scale-factor')) - 4 / 3) < 0.01")
    page.select_option("#pdf-zoom", "page-width")
    # 翻到末页：文字层也渲染出来
    page.fill("#pdf-page", str(n))
    page.press("#pdf-page", "Enter")
    wait_until(page, f"document.querySelectorAll('#pdf-viewer .page[data-page-number=\"{n}\"] .textLayer span').length > 0")
    assert page_no(page) == n
    page.click("#pdf-outline-btn")
    assert "没有书签目录" in page.inner_text("#pdf-outline")
    assert "/pdf/en.pdf?doc=main" in page.get_attribute("#pdf-meta a", "href")
    # 补充材料
    page.click("#pdf-doc [data-doc=supp]")
    wait_until(page, "document.querySelectorAll('#pdf-viewer .page').length === 2")
    assert page.get_attribute("#pdf-sync", "disabled") is not None, "PDF 与正在看的文档不同时不能同步"
    # 重新打开页面：阅读器仍开着、语言仍是英文；f 收起
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#pdf-viewer .page")
    assert page.get_attribute("#pdf-lang [data-lang=en]", "aria-pressed") == "true"
    page.keyboard.press("f")
    assert not page.is_visible("#pdf-drawer")
    assert not [e for e in errors if "favicon" not in e], errors
    ctx.close()


def test_sync_scroll_and_sentence_locate(demo_url, browser):
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    page.click("#view-toggle [data-view=en]")
    open_reader(page)
    assert page.get_attribute("#pdf-sync", "aria-pressed") == "true"
    paras = page.evaluate("async () => (await (await fetch('api/papers/demo/pdf/en/sync')).json()).paras")
    late = paras["fill-11"][0]
    assert late >= 2
    # 段落视图 → PDF
    page.evaluate("document.querySelector('[data-pid=\"fill-11\"]').scrollIntoView({block: 'start'})")
    wait_until(page, f"+document.querySelector('#pdf-page').value === {late}")
    # PDF → 段落视图：阅读器回到第 1 页顶部，段落视图跟回开头附近
    page.wait_for_timeout(1600)
    page.evaluate("document.querySelector('#pdf-scroll').scrollTop = 0")
    wait_until(page, "scrollY < document.querySelector('[data-pid=\"fill-02\"]').getBoundingClientRect().top + scrollY")
    # ⌥ + 单击段落里的一句 → PDF 上高亮那一句
    page.wait_for_timeout(1600)
    page.evaluate("document.querySelector('[data-pid=\"fill-05\"]').scrollIntoView({block: 'center'})")
    page.wait_for_timeout(1600)
    box = page.locator('[data-pid="fill-05"] .cell[data-lang="en"]').bounding_box()
    page.keyboard.down("Alt")
    page.mouse.click(box["x"] + 40, box["y"] + 8)
    page.keyboard.up("Alt")
    wait_until(page, "document.querySelectorAll('#pdf-viewer .pdf-hit').length > 0")
    hit = page.evaluate("document.querySelector('#pdf-viewer .pdf-hit').closest('.page').dataset.pageNumber")
    assert int(hit) == paras["fill-05"][0]
    # ⌥ + 单击 PDF 文字 → 段落视图跳到那一段并高亮那一句
    page.wait_for_timeout(2800)
    page.evaluate("""() => [...document.querySelectorAll('#pdf-viewer .textLayer span')].find((x) => x.textContent.includes('of paragraph 08'))
      .scrollIntoView({block: 'center'})""")
    page.wait_for_timeout(1600)
    pos = page.evaluate("""() => { const s = [...document.querySelectorAll('#pdf-viewer .textLayer span')].find((x) => x.textContent.includes('of paragraph 08'));
      const r = s.getBoundingClientRect(); return [r.left + 8, r.top + r.height / 2]; }""")
    page.keyboard.down("Alt")
    page.mouse.click(*pos)
    page.keyboard.up("Alt")
    wait_until(page, "document.querySelectorAll('.pdf-hit-doc').length > 0")
    page.wait_for_timeout(600)
    inside = page.evaluate("""() => { const h = document.querySelector('.pdf-hit-doc').getBoundingClientRect();
      const r = document.querySelector('[data-pid="fill-08"]').getBoundingClientRect(); return h.top >= r.top - 2 && h.bottom <= r.bottom + 2; }""")
    where = page.evaluate("""() => { const h = document.querySelector('.pdf-hit-doc').getBoundingClientRect();
      const r = [...document.querySelectorAll('#doc > .row')].find((x) => { const b = x.getBoundingClientRect(); return b.top <= h.top + 1 && b.bottom >= h.bottom - 1; });
      return [r && r.dataset.pid, document.querySelector('#toast').textContent]; }""")
    assert inside, ("高亮落在 fill-08 段里", where)
    # 关掉同步：段落视图滚动时阅读器不动
    page.wait_for_timeout(1600)
    page.click("#pdf-sync")
    assert page.get_attribute("#pdf-sync", "aria-pressed") == "false"
    before = page.evaluate("document.querySelector('#pdf-scroll').scrollTop")
    page.evaluate("scrollTo(0, 0)")
    page.wait_for_timeout(800)
    assert page.evaluate("document.querySelector('#pdf-scroll').scrollTop") == before
    assert not errors, errors
    ctx.close()


def test_tablet_bottom_sheet_reaches_last_page(demo_url, browser):
    ctx = browser.new_context(viewport={"width": 820, "height": 1180}, screen={"width": 820, "height": 1180},
                              is_mobile=True, has_touch=True, device_scale_factor=2)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert page.evaluate("matchMedia('(hover: none) and (pointer: coarse) and (min-device-width: 600px)').matches")
    assert not page.is_visible("#pdf-drawer")
    page.tap("#pdf-chip")
    page.wait_for_selector("#pdf-lang button")
    box = page.locator("#pdf-drawer").bounding_box()
    assert box["width"] == 820 and box["y"] + box["height"] >= 1179, "平板上是铺满宽度的底部抽屉"
    page.tap("#pdf-lang [data-lang=en]")
    page.wait_for_selector("#pdf-viewer .page .textLayer span", timeout=30000)
    n = page.evaluate("document.querySelectorAll('#pdf-viewer .page').length")
    page.evaluate("document.querySelector('#pdf-scroll').scrollTop = 1e9")
    wait_until(page, f"document.querySelectorAll('#pdf-viewer .page[data-page-number=\"{n}\"] .textLayer span').length > 0")
    wait_until(page, f"+document.querySelector('#pdf-page').value === {n}")
    assert not errors, errors
    ctx.close()
