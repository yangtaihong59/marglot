"""浏览器端：应用“PDF”（插件 pdf-view，本地 pdf.js）。控件都在标题栏一行里；文字层、搜索条、缩放（下拉、+ / -、Ctrl + 滚轮、
双指）、翻到末页、文档下拉（中 / 英 × 正文 / 补充材料）、单键、窗口菜单，窗口状态随布局保存；与焦点阅读窗口同步滚动两向跟随、
⌥ / Alt 或 ⌘ / Ctrl + 单击、触屏长按按句互相定位（两种语言的对应句一起高亮，没有阅读窗口时新开）；平板上 PDF 是下半格。
用 demo 稿件（pdflatex -synctex=1 现编译，撑到多页；中文稿只写段落，PDF 用占位）。"""

from __future__ import annotations

import shutil

import pytest

from marglot.server import create_app

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402
from test_pdf_view import build_demo, tiny_pdf  # noqa: E402
from test_ui_apps import open_app  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex 编译 demo 稿件")

W1 = ".win[data-id=w1]"
PDF = ".win:has(.pdf-app)"
PICK = f"{PDF} .pdf-file select"


@pytest.fixture
def demo_url(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    build_demo(ms, filler=12)
    # 中文稿的对应段落：与英文 FILLER 同样 9 句（开头一句 + 4 × 两句），按句序一一对应；第 09 段把前两句并成一句（句数不同）
    zh = "".join(f"%%¶ fill-{i:02d}\n第{i:02d}段从这里开始{'，' if i == 9 else '。'}" + "".join(f"第{i:02d}段第{k}句描述示例工坊如何在灯下给彩色瓷砖分类。样表记录颜色名称和灯光调整。"
                                                             for k in range(4)) + "\n" for i in range(12))
    intro = ms / "zh" / "sections" / "intro.tex"
    intro.write_text(intro.read_text(encoding="utf-8") + zh, encoding="utf-8")
    (ms / "supplementary.tex").write_text("\\documentclass{article}\n\\begin{document}\nS\n\\end{document}\n", encoding="utf-8")
    (ms / "build" / "supplementary.pdf").write_bytes(tiny_pdf(2))
    (ms / "zh" / "build").mkdir(parents=True, exist_ok=True)
    (ms / "zh" / "build" / "main.pdf").write_bytes(tiny_pdf(2))
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield url + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


def open_demo(browser, url, *, init_script=None):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    if init_script:
        page.add_init_script(init_script)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    return ctx, page, errors


def open_reader(page, lang: str = "en") -> None:
    open_app(page, "PDF")
    page.wait_for_selector(f"{PICK} option", state="attached")
    page.select_option(PICK, f"{lang}|main")
    page.wait_for_selector(f"{PDF} .pdfViewer .page .textLayer span", timeout=30000)


def test_reader_without_recent_apis(demo_url, browser):
    """模拟 Safari 26.1 主线程缺少的 API。页面初始化脚本不影响独立的 PDF Worker。"""
    ctx, page, errors = open_demo(browser, demo_url, init_script="""
        for (const proto of [Map.prototype, WeakMap.prototype]) {
            delete proto.getOrInsert;
            delete proto.getOrInsertComputed;
        }
        delete Math.sumPrecise;
        delete RegExp.escape;
    """)
    open_reader(page)
    page.wait_for_selector(f'{PDF} .page[data-page-number="1"] canvas')
    # 带句点的查询会用到 viewer 中的 RegExp.escape。
    page.click(f"{PDF} .pdf-find-btn")
    page.fill(f"{PDF} .pdf-find-q", "opens here.")
    page.wait_for_selector(f"{PDF} .textLayer .highlight")
    assert not [e for e in errors if "favicon" not in e], errors
    ctx.close()


def test_reader_init_failure_shows_error(demo_url, browser):
    ctx, page, _ = open_demo(browser, demo_url)
    page.route("**/pdfjs/pdf.min.mjs", lambda route: route.fulfill(status=404))
    open_app(page, "PDF")
    status = page.locator(f"{PDF} .pdf-status")
    status.wait_for(state="visible")
    message = status.inner_text()
    assert message.startswith("阅读器初始化失败：") and "pdf.min.mjs" in message
    ctx.close()


def test_reader_text_search_zoom_and_pages(demo_url, browser):
    """文字层、窗口内搜索、缩放、页码与翻到末页；PDF 是窗口，mainMod+q 关闭，阅读窗口里按 f 打开（已开着时聚焦）PDF 窗口。"""
    ctx, page, errors = open_demo(browser, demo_url)
    open_reader(page)
    options = page.eval_on_selector_all(f"{PICK} option", "os => os.map((o) => o.textContent)")
    assert options == ["正文（中文）", "正文（英文）", "补充材料（英文）"]
    # 标题栏一行：应用名和文件选择器紧邻，书签按钮在后
    assert page.inner_text(f"{PDF} .win-title") == "PDF"
    assert page.locator(PDF).evaluate("w => Tiling.windowTitle(w)") == "PDF · 正文（英文）"
    assert page.is_visible(f"{PDF} .win-tools > .pdf-file:first-child")
    assert page.evaluate(f"document.querySelector('{PDF} .win-head').offsetHeight") <= 32
    assert page.is_hidden(f"{PDF} .pdf-findbar") and page.is_hidden("#win-menu")
    first = page.evaluate(f"document.querySelector('{PDF} .page[data-page-number=\"1\"] .textLayer').textContent")
    assert "paragraph00openshere" in first.replace(" ", "").lower()
    n = page.evaluate(f"document.querySelectorAll('{PDF} .pdfViewer .page').length")
    assert n >= 2 and page.inner_text(f"{PDF} .pdf-npages") == f"/{n}"
    # 搜索：点按钮才出搜索条；命中计数与高亮；Esc 收起并清掉高亮
    page.click(f"{PDF} .pdf-find-btn")
    page.fill(f"{PDF} .pdf-find-q", "adjustments")
    count = f"document.querySelector('{PDF} .pdf-find-n').textContent"
    wait_until(page, f"/^匹配 \\d+\\/\\d+$/.test({count}) && +{count}.split('/')[1] >= 12")
    wait_until(page, f"document.querySelectorAll('{PDF} .textLayer .highlight').length > 0")
    page.keyboard.press("Enter")
    wait_until(page, f"{count}.startsWith('匹配 2/')")
    page.keyboard.press("Escape")
    assert page.is_hidden(f"{PDF} .pdf-findbar")
    wait_until(page, f"document.querySelectorAll('{PDF} .textLayer .highlight').length === 0")
    # 缩放：100% 时比例是 CSS 像素（4/3），再回到适合宽度
    page.select_option(f"{PDF} .pdf-zoom select", "1")
    wait_until(page, f"Math.abs(parseFloat(getComputedStyle(document.querySelector('{PDF} .pdfViewer')).getPropertyValue('--scale-factor')) - 4 / 3) < 0.01")
    assert page.inner_text(f"{PDF} .pdf-zoom .picker-label") == "100%"
    page.select_option(f"{PDF} .pdf-zoom select", "page-width")
    # 翻到末页：文字层也渲染出来
    page.fill(f"{PDF} .pdf-page", str(n))
    page.press(f"{PDF} .pdf-page", "Enter")
    wait_until(page, f"document.querySelectorAll('{PDF} .page[data-page-number=\"{n}\"] .textLayer span').length > 0")
    assert int(page.input_value(f"{PDF} .pdf-page")) == n
    page.click(f"{PDF} .pdf-outline-btn")
    assert "没有书签目录" in page.inner_text(f"{PDF} .pdf-outline")
    # 窗口菜单：文件信息与原 PDF 链接
    page.click(f"{PDF} .win-more")
    assert "main.pdf" in page.inner_text("#win-menu .menu-info")
    assert "/pdf/en.pdf?doc=main" in page.get_attribute("#win-menu a", "href")
    page.keyboard.press("Escape")
    assert page.is_hidden("#win-menu")
    # 补充材料：与阅读窗口不是同一文档时不能同步
    page.select_option(PICK, "en|supp")
    wait_until(page, f"document.querySelectorAll('{PDF} .pdfViewer .page').length === 2")
    assert page.get_attribute(f"{PDF} .pdf-sync", "disabled") is not None
    # 重新打开页面：PDF 窗口仍在、语言仍是英文（窗口状态随布局保存）
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{PDF} .pdfViewer .page")
    assert page.input_value(PICK) == "en|supp"
    assert page.locator(PDF).evaluate("w => Tiling.windowTitle(w)") == "PDF · 补充材料（英文）"
    # mainMod+q 关闭；阅读窗口里按 f 再打开
    page.click(f"{PDF} .win-title")
    page.keyboard.press("Alt+KeyQ")
    page.wait_for_selector(PDF, state="detached")
    page.click(f"{W1} .win-title")
    page.keyboard.press("f")
    page.wait_for_selector(f"{PDF} .pdfViewer .page")
    assert not [e for e in errors if "favicon" not in e], errors
    ctx.close()


def test_sync_scroll_and_sentence_locate(demo_url, browser):
    """与焦点阅读窗口同步滚动（两向跟随）、⌥ / Alt + 单击按句互相定位。"""
    ctx, page, errors = open_demo(browser, demo_url)
    page.click(f"{W1} .win-tools [data-view=en]")
    open_reader(page)
    assert page.get_attribute(f"{PDF} .pdf-sync", "aria-pressed") == "true"
    paras = page.evaluate("async () => (await (await fetch('api/papers/demo/pdf/en/sync')).json()).paras")
    late = paras["fill-11"][0]
    assert late >= 2
    row = lambda pid: f'{W1} .doc-root > .row[data-pid="{pid}"]'  # noqa: E731
    scroller = f"document.querySelector('{W1} .win-body')"
    # 阅读窗口 → PDF
    page.evaluate(f"document.querySelector('{row('fill-11')}').scrollIntoView({{block: 'start'}})")
    wait_until(page, f"+document.querySelector('{PDF} .pdf-page').value === {late}")
    # PDF → 阅读窗口：PDF 回到第 1 页顶部，阅读窗口跟回开头附近
    page.wait_for_timeout(1600)
    page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop = 0")
    wait_until(page, f"document.querySelector('{row('fill-02')}').getBoundingClientRect().top > {scroller}.getBoundingClientRect().top")
    # ⌥ / Alt + 单击阅读窗口里的一句 → PDF 上高亮那一句
    page.wait_for_timeout(1600)
    page.evaluate(f"document.querySelector('{row('fill-05')}').scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(1600)
    box = page.locator(f'{row("fill-05")} .cell[data-lang="en"]').bounding_box()
    page.keyboard.down("Alt")
    page.mouse.click(box["x"] + 40, box["y"] + 8)
    page.keyboard.up("Alt")
    wait_until(page, f"document.querySelectorAll('{PDF} .pdf-hit').length > 0")
    hit = page.evaluate(f"document.querySelector('{PDF} .pdf-hit').closest('.page').dataset.pageNumber")
    assert int(hit) == paras["fill-05"][0]
    # ⌥ / Alt + 单击 PDF 文字 → 阅读窗口跳到那一段并高亮那一句
    page.wait_for_timeout(2800)
    span = f"[...document.querySelectorAll('{PDF} .textLayer span')].find((x) => x.textContent.includes('of paragraph 08'))"
    page.evaluate(f"{span}.scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(1600)
    pos = page.evaluate(f"(() => {{ const r = {span}.getBoundingClientRect(); return [r.left + 8, r.top + r.height / 2]; }})()")
    page.keyboard.down("Alt")
    page.mouse.click(*pos)
    page.keyboard.up("Alt")
    wait_until(page, f"document.querySelectorAll('{W1} .sent-hit').length > 0")
    page.wait_for_timeout(600)
    inside = page.evaluate(f"""(() => {{ const h = document.querySelector('{W1} .sent-hit').getBoundingClientRect();
      const r = document.querySelector('{row('fill-08')}').getBoundingClientRect(); return h.top >= r.top - 2 && h.bottom <= r.bottom + 2; }})()""")
    assert inside, "高亮落在 fill-08 段里"
    # 关掉同步：阅读窗口滚动时 PDF 不动
    page.wait_for_timeout(1600)
    page.click(f"{PDF} .pdf-sync")
    assert page.get_attribute(f"{PDF} .pdf-sync", "aria-pressed") == "false"
    before = page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop")
    page.evaluate(f"{scroller}.scrollTop = 0")
    page.wait_for_timeout(800)
    assert page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop") == before
    assert not errors, errors
    ctx.close()


def test_tablet_pdf_pane_reaches_last_page(demo_url, browser):
    """平板竖屏上 PDF 是下半格（铺满宽度、贴底部栏），能翻到末页。"""
    ctx = browser.new_context(viewport={"width": 820, "height": 1180}, screen={"width": 820, "height": 1180},
                              is_mobile=True, has_touch=True, device_scale_factor=2)
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    assert "wm-tablet" in page.evaluate("document.body.className")
    page.tap("#m-launch")
    page.tap('#launcher-list li:has(.li-label:text-is("PDF"))')
    page.wait_for_selector(f"{PICK} option", state="attached")
    page.wait_for_timeout(400)
    win = page.locator(".win:has(.pdf-app)").bounding_box()
    bar = page.locator("#mbar").bounding_box()
    assert win["width"] >= 790 and win["y"] > 500 and abs(win["y"] + win["height"] - bar["y"]) <= 12, (win, bar)
    page.select_option(PICK, "en|main")
    page.wait_for_selector(f"{PDF} .pdfViewer .page .textLayer span", timeout=30000)
    n = page.evaluate(f"document.querySelectorAll('{PDF} .pdfViewer .page').length")
    page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop = 1e9")
    wait_until(page, f"document.querySelectorAll('{PDF} .pdfViewer .page[data-page-number=\"{n}\"] .textLayer span').length > 0")
    wait_until(page, f"+document.querySelector('{PDF} .pdf-page').value === {n}")
    # 双指张开：阅读器放大（不缩放整页），缩放下拉显示百分比
    page.evaluate(f"""() => {{
      const el = document.querySelector('{PDF} .pdf-scroll'), r = el.getBoundingClientRect(), cy = r.top + r.height / 2;
      const t = (id, x) => new Touch({{ identifier: id, target: el, clientX: x, clientY: cy }});
      const fire = (type, a, b) => el.dispatchEvent(new TouchEvent(type, {{ touches: a ? [t(1, a), t(2, b)] : [], bubbles: true, cancelable: true }}));
      fire('touchstart', 300, 400); fire('touchmove', 280, 420); fire('touchmove', 250, 450); fire('touchend');
    }}""")
    wait_until(page, f"/^\\d+%$/.test(document.querySelector('{PDF} .pdf-zoom .picker-label').textContent)")
    assert page.evaluate("visualViewport.scale") == 1
    assert not errors, errors
    ctx.close()


def test_keys_and_pointer_zoom(demo_url, browser):
    """单键（焦点在 PDF 窗口）：j / 空格滚动、g 跳页、Shift+G 末页、+ / 0 缩放；Ctrl + 滚轮以指针处为不动点；⌘ / Ctrl + F 打开搜索条。"""
    ctx, page, errors = open_demo(browser, demo_url)
    open_reader(page)
    scroll = f"document.querySelector('{PDF} .pdf-scroll')"
    page.click(f"{PDF} .pdf-sync")   # 关同步：阅读窗口不来回带动
    page.click(f"{PDF} .pdf-scroll", position={"x": 20, "y": 200})
    top = page.evaluate(f"{scroll}.scrollTop")
    page.keyboard.press("j")
    wait_until(page, f"{scroll}.scrollTop > {top}")
    top = page.evaluate(f"{scroll}.scrollTop")
    page.keyboard.press("Space")
    wait_until(page, f"{scroll}.scrollTop > {top} + 200")
    page.keyboard.press("Shift+G")
    n = page.evaluate(f"document.querySelectorAll('{PDF} .pdfViewer .page').length")
    wait_until(page, f"+document.querySelector('{PDF} .pdf-page').value === {n}")
    page.keyboard.press("g")
    assert page.evaluate("document.activeElement.className") == "pdf-page"
    page.keyboard.type("2")
    page.keyboard.press("Enter")
    wait_until(page, f"+document.querySelector('{PDF} .pdf-page').value === 2")
    label = f"document.querySelector('{PDF} .pdf-zoom .picker-label').textContent"
    page.keyboard.press("Equal")
    wait_until(page, f"/^\\d+%$/.test({label})")
    page.keyboard.press("Digit0")
    wait_until(page, f"{label} === '适合宽度'")
    # Ctrl + 滚轮：指针下的 PDF 点（页内坐标）缩放前后不动
    box = page.locator(f"{PDF} .pdf-scroll").bounding_box()
    x, y = box["x"] + box["width"] / 2 + 60, box["y"] + 300
    at = f"""(() => {{ const p = [...document.querySelectorAll('{PDF} .page')].find((p) => {{ const r = p.getBoundingClientRect(); return r.top <= {y} && r.bottom >= {y}; }});
      const r = p.getBoundingClientRect(); return [+p.dataset.pageNumber, ({x} - r.left) / r.width, ({y} - r.top) / r.height]; }})()"""
    page.mouse.move(x, y)
    page.keyboard.down("Control")
    page.mouse.wheel(0, -20)
    page.mouse.wheel(0, -20)
    page.keyboard.up("Control")
    page.wait_for_timeout(500)
    page.mouse.move(x, y)
    page.keyboard.down("Control")
    page.mouse.wheel(0, -20)
    page.keyboard.up("Control")
    page.wait_for_timeout(500)
    p0 = page.evaluate(at)
    page.keyboard.down("Control")
    page.mouse.wheel(0, -20)
    page.keyboard.up("Control")
    page.wait_for_timeout(500)
    p1 = page.evaluate(at)
    assert p0[0] == p1[0] and abs(p0[1] - p1[1]) < 0.01 and abs(p0[2] - p1[2]) < 0.01, (p0, p1)
    assert page.evaluate(label).endswith("%")
    # ⌘ / Ctrl + F
    page.keyboard.press("Control+f")
    assert page.is_visible(f"{PDF} .pdf-findbar")
    assert page.evaluate("document.activeElement.className") == "pdf-find-q"
    assert not errors, errors
    ctx.close()


# 阅读窗口 win 里 pid 段 lang 格中文字 needle 的矩形，是否与某块按句定位的高亮相交。
COVERS = """([win, pid, lang, needle]) => {
  const cell = document.querySelector(`${win} .doc-root > .row[data-pid="${pid}"] .cell[data-lang="${lang}"]`);
  const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode()) && !node.data.includes(needle));
  if (!node) return null;
  const range = document.createRange();
  const at = node.data.indexOf(needle);
  range.setStart(node, at);
  range.setEnd(node, at + needle.length);
  const r = range.getBoundingClientRect();
  return [...document.querySelectorAll(`${win} .sent-hit`)].some((h) => {
    const b = h.getBoundingClientRect();
    return b.left < r.right && r.left < b.right && b.top < r.bottom && r.top < b.bottom;
  });
}"""
# PDF 文字层里“Sentence k of paragraph nn”中“Sentence k”几个字的中心（先滚到可见处）。
WORD_AT = """([pdf, k, para]) => {
  const spans = [...document.querySelectorAll(`${pdf} .textLayer span`)];
  const i = spans.findIndex((s, j) => s.textContent.includes(`Sentence ${k}`) &&
    (s.textContent + ' ' + (spans[j + 1] ? spans[j + 1].textContent : '')).split(`Sentence ${k}`)[1].replace(/[\\s-]/g, '').startsWith(`ofparagraph${para}`));
  const span = spans[i];
  span.scrollIntoView({ block: 'center' });
  const node = span.firstChild;
  const at = node.data.indexOf(`Sentence ${k}`);
  const range = document.createRange();
  range.setStart(node, at);
  range.setEnd(node, at + `Sentence ${k}`.length);
  const r = range.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2];
}"""


def ctrl_click(page, x, y):
    page.keyboard.down("Control")
    page.mouse.click(x, y)
    page.keyboard.up("Control")


def test_sentence_jump_highlights_both_languages(demo_url, browser):
    """⌘ / Ctrl + 单击：PDF 上的一句 → 阅读窗口（双栏）里英文这一句与中文对应的那一句同时高亮，约 1.8 s 后淡出；
    两边句数不同时按句长对齐（一句对两句）；普通单击不定位；阅读窗口里点一句也把两种语言的对应句一起高亮；没有阅读窗口时在旁边新开再定位。"""
    ctx, page, errors = open_demo(browser, demo_url)
    page.click(f"{W1} .win-tools [data-view=dual]")
    open_reader(page)
    page.click(f"{PDF} .pdf-sync")   # 关同步：只看按句定位
    pos = page.evaluate(WORD_AT, [PDF, 2, "08"])
    page.wait_for_timeout(600)
    pos = page.evaluate(WORD_AT, [PDF, 2, "08"])
    page.mouse.click(*pos)
    page.wait_for_timeout(500)
    assert page.evaluate(f"document.querySelectorAll('{W1} .sent-hit').length") == 0, "普通单击不定位"
    ctrl_click(page, *pos)
    wait_until(page, f"document.querySelectorAll('{W1} .sent-hit').length > 0")
    page.wait_for_timeout(700)
    covers = lambda lang, needle: page.evaluate(COVERS, [W1, "fill-08", lang, needle])  # noqa: E731
    assert covers("en", "Sentence 2 of") and covers("zh", "第08段第2句")
    assert not covers("en", "Sentence 1 of") and not covers("zh", "第08段第1句") and not covers("zh", "第08段第3句")
    assert not page.evaluate(f"document.querySelector('{W1} .sent-hit.whole')"), "句数相同：按句序对应，不退回整段"
    page.wait_for_timeout(1400)
    assert page.evaluate(f"document.querySelectorAll('{W1} .sent-hit').length") == 0, "约 1.8 s 后淡出移除"
    # 句数不同的段（中文把英文的前两句并成一句）：按句长对齐，英文第 2 句对到中文并起来的那一句
    page.evaluate(WORD_AT, [PDF, 0, "09"])   # 先滚到可见处
    page.wait_for_timeout(600)
    ctrl_click(page, *page.evaluate(WORD_AT, [PDF, 0, "09"]))
    wait_until(page, f"document.querySelectorAll('{W1} .sent-hit').length > 0")
    page.wait_for_timeout(700)
    covers = lambda lang, needle: page.evaluate(COVERS, [W1, "fill-09", lang, needle])  # noqa: E731
    assert covers("en", "Sentence 0 of") and not covers("en", "Paragraph 09 opens")
    assert covers("zh", "第09段从这里开始") and covers("zh", "第09段第0句") and not covers("zh", "第09段第1句")
    page.wait_for_timeout(1800)
    # 阅读窗口里 Ctrl + 单击英文的一句：英文这一句与中文对应句一起高亮，PDF（英文）上也高亮
    box = page.evaluate("""([win]) => { const cell = document.querySelector(`${win} .row[data-pid="fill-04"] .cell[data-lang="en"]`);
      cell.scrollIntoView({ block: 'center' }); const node = [...cell.querySelectorAll('*')].flatMap((e) => [...e.childNodes])
        .find((n) => n.nodeType === 3 && n.data.includes('Sentence 1 of'));
      const range = document.createRange(); const at = node.data.indexOf('Sentence 1 of'); range.setStart(node, at); range.setEnd(node, at + 8);
      const r = range.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }""", [W1])
    page.wait_for_timeout(300)
    ctrl_click(page, *box)
    wait_until(page, f"document.querySelectorAll('{PDF} .pdf-hit').length > 0")
    assert page.evaluate(COVERS, [W1, "fill-04", "zh", "第04段第1句"]) and page.evaluate(COVERS, [W1, "fill-04", "en", "Sentence 1 of"])
    # 关掉阅读窗口：PDF 里 Ctrl + 单击一句，在旁边新开阅读窗口并定位
    page.click(f"{W1} .win-title")
    page.keyboard.press("Alt+KeyQ")
    page.wait_for_selector(W1, state="detached")
    page.wait_for_timeout(2000)
    pos = page.evaluate(WORD_AT, [PDF, 3, "10"])
    page.wait_for_timeout(600)
    pos = page.evaluate(WORD_AT, [PDF, 3, "10"])
    ctrl_click(page, *pos)
    doc = ".win:has(.doc-root)"
    wait_until(page, f"document.querySelectorAll('{doc} .sent-hit').length > 0")
    win = f".win[data-id={page.get_attribute(doc, 'data-id')}]"
    page.wait_for_timeout(700)
    assert page.evaluate(COVERS, [win, "fill-10", "en", "Sentence 3 of"])
    assert not errors, errors
    ctx.close()


def test_long_press_on_pdf_locates_on_touch(demo_url, browser):
    """平板：长按 PDF 上的一句 → 另一格的阅读窗口高亮那一句与中文对应句；短按（轻点）不定位。"""
    ctx = browser.new_context(viewport={"width": 1180, "height": 820}, screen={"width": 1180, "height": 820},
                              is_mobile=True, has_touch=True, device_scale_factor=2)
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(demo_url, wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    assert "wm-tablet" in page.evaluate("document.body.className")
    page.tap(f"{W1} .win-tools [data-view=dual]")
    page.tap("#m-launch")
    page.tap('#launcher-list li:has(.li-label:text-is("PDF"))')
    page.wait_for_selector(f"{PICK} option", state="attached")
    page.select_option(PICK, "en|main")
    page.wait_for_selector(f"{PDF} .pdfViewer .page .textLayer span", timeout=30000)
    page.evaluate(f"document.querySelector('{PDF} .pdf-sync').click()")   # 关同步：只看按句定位
    page.evaluate(WORD_AT, [PDF, 1, "06"])
    page.wait_for_timeout(600)
    x, y = page.evaluate(WORD_AT, [PDF, 1, "06"])
    cdp = ctx.new_cdp_session(page)
    press = lambda ms: (cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]}),  # noqa: E731
                        page.wait_for_timeout(ms), cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}))
    press(120)
    page.wait_for_timeout(700)
    assert page.evaluate(f"document.querySelectorAll('{W1} .sent-hit').length") == 0, "轻点不定位"
    press(800)
    wait_until(page, f"document.querySelectorAll('{W1} .sent-hit').length > 0")
    page.wait_for_timeout(700)
    assert page.evaluate(COVERS, [W1, "fill-06", "en", "Sentence 1 of"]) and page.evaluate(COVERS, [W1, "fill-06", "zh", "第06段第1句"])
    assert not errors, errors
    ctx.close()


def test_download_button_saves_current_pdf(demo_url, browser):
    """标题栏的下载按钮把当前显示的 PDF 存为“论文简称-文档-语言.pdf”（简称与工作区旁的一致）。"""
    ctx, page, errors = open_demo(browser, demo_url)
    open_reader(page)
    with page.expect_download() as info:
        page.click(f"{PDF} .pdf-dl")
    dl = info.value
    assert dl.suggested_filename == "demo-main-en.pdf"
    assert open(dl.path(), "rb").read(5) == b"%PDF-"
    assert not errors
    ctx.close()


def test_tablet_pdf_header_and_search(demo_url, browser):
    """横屏半窗原先的下载和更多会与窗口控件重叠。逐个核对实际点击目标。"""
    from test_ui_mobile import assert_hit

    size = {"width": 1180, "height": 820}
    ctx = browser.new_context(viewport=size, screen=size, is_mobile=True, has_touch=True, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    page.goto(demo_url, wait_until="networkidle")
    open_reader(page)
    assert page.is_hidden(f"{PDF} .pdf-findbar") and page.is_hidden(f"{PDF} .pdf-dl")
    page.tap(f"{PDF} .pdf-find-btn")
    for sel in (".pdf-page", ".pdf-file select", ".pdf-find-btn", ".pdf-sync", ".pdf-find-q",
                ".pdf-find-prev", ".pdf-find-next", ".pdf-find-close", ".win-more", "[data-wm=close]"):
        assert_hit(page, f"{PDF} {sel}")
    page.tap(f"{PDF} .win-more")
    upper = page.inner_text("#win-menu .menu-window")
    assert "全屏" in upper and "浮动" not in upper
    assert "下载 PDF" in page.inner_text("#win-menu .menu-app")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 820, "height": 1180})
    for sel in (".pdf-dl", ".win-more", "[data-wm=close]"):
        assert_hit(page, f"{PDF} {sel}")
    # 600 px 横屏下拖到 1/4，窗口宽约 143 px，保留页码和两枚窗口键。
    page.eval_on_selector(PDF, "el => el.style.width = '143px'")
    for sel in (".pdf-page", ".win-more", "[data-wm=close]"):
        assert_hit(page, f"{PDF} {sel}")
    page.tap(f"{PDF} .win-more")
    page.select_option('#win-menu select:has(option[value="en|supp"])', 'en|supp')
    assert page.input_value(PICK) == "en|supp"
    assert page.locator(PDF).evaluate("w => Tiling.windowTitle(w)") == "PDF · 补充材料（英文）"
    assert page.is_visible("#win-menu") and "doc=supp" in page.get_attribute("#win-menu a", "href")
    ctx.close()


@pytest.mark.parametrize("phone", [False, True])
def test_narrow_pdf_menu(demo_url, browser, phone):
    size = {"width": 320, "height": 740} if phone else {"width": 1440, "height": 900}
    ctx = browser.new_context(viewport=size, is_mobile=phone, has_touch=phone, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    page.goto(demo_url, wait_until="networkidle")
    open_reader(page)
    if not phone:
        page.eval_on_selector(PDF, "el => el.style.width = '360px'")
    more = page.locator(f"{PDF} .win-more")
    assert page.is_visible(PICK) and page.is_visible(f"{PDF} .pdf-page")
    assert page.is_hidden(f"{PDF} .pdf-zoom") and page.is_hidden(f"{PDF} .pdf-sync")
    more.press("Enter")
    menu = page.locator("#win-menu")
    assert all(text in menu.inner_text() for text in ["main.pdf", "下载 PDF", "重新读取 PDF", "在新标签页打开原 PDF"])
    menu.locator("select").select_option("0.75")
    assert page.input_value(f"{PDF} .pdf-zoom select") == "0.75"
    assert menu.is_visible()
    sync = menu.get_by_role("checkbox", name="同步滚动")
    assert sync.is_checked()
    sync.uncheck()
    assert menu.is_visible() and not sync.is_checked()
    assert page.get_attribute(f"{PDF} .pdf-sync", "aria-pressed") == "false"
    ctx.close()
