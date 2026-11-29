"""浏览器端（需要 playwright 与 chromium，缺少时跳过）：极简顶栏与设置面板、筛选小标签、快捷键与记忆、
单语版心、批注侧栏（当前段落的卡片贴着段落滑动、其余卡片让位）、引文高亮与减少动态效果。"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


def post_note(url: str, **fields) -> dict:
    request = urllib.request.Request(url + "api/papers/example/annotations", data=json.dumps(fields).encode(), method="POST",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())


@pytest.fixture(scope="module")
def live_url(cfg, tmp_path_factory):
    import uvicorn

    from paper_review import gitinfo
    from paper_review.server import create_app, server_config

    app = create_app(cfg, "example", tmp_path_factory.mktemp("ui-state"))
    # 布局测试使用正常的已提交基准，避免“无已提交轮次”的提示条改变顶栏高度。
    paper = cfg.paper("example")
    tags = [tag for tag in gitinfo.sync_tags_for(paper.manuscript) if gitinfo.resolve(cfg.repo, tag)]
    store = app.state.registry.store("example")
    store.create(para_id="front-01", text="上一轮 UI 测试批注")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    post_note(url, para_id="intro-02", lang="zh", category="措辞", text="UI 测试批注")
    yield url
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - 没有可用的 chromium 时跳过
            pytest.skip(f"chromium 不可用：{exc}")
        yield instance
        instance.close()


def classes(page) -> set[str]:
    return set(page.evaluate("document.body.className").split())


def header_height(page) -> float:
    return page.evaluate("document.querySelector('#top').getBoundingClientRect().height")


def open_page(browser, url: str, **context):
    ctx = browser.new_context(**context)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=example", wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    return ctx, page, errors


def test_minimal_bar_settings_filters_and_shortcuts(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    page.mouse.move(700, 600)
    assert 34 <= header_height(page) <= 42, "默认只有一行极简顶栏"
    for selector in ("#short-name", "#progress", "#view-toggle", "#rail-toggle", "#submit-round", "#settings-btn"):
        assert page.is_visible(selector), selector
    for selector in ("#settings-panel", "#base-select", "#paper-select", "#meta-info", "#f-changed"):
        assert not page.is_visible(selector), selector
    assert page.inner_text("#short-name") == "DEMO"
    assert re.fullmatch(r"提交批注 \(\d+\)", page.inner_text("#submit-round"))
    assert "autohide" in classes(page), "自动隐藏默认开启"

    page.keyboard.press("b")  # 设置面板分五组
    assert page.is_visible("#settings-panel")
    headings = page.eval_on_selector_all("#settings-panel h4", "els => els.map(e => e.textContent)")
    assert headings == ["视图", "批注", "对比与筛选", "信息", "快捷键"]
    assert page.is_visible("#base-select") and "同步点" in page.inner_text("#meta-info")
    page.keyboard.press("Escape")
    assert not page.is_visible("#settings-panel")

    page.click("#settings-btn")  # 有筛选时顶栏出现可去掉的小标签
    page.check("#f-changed")
    page.mouse.click(700, 500)
    assert not page.is_visible("#settings-panel")
    assert page.inner_text("#filter-chips .chip-f").startswith("只看本轮改过的段落")
    page.click("#filter-chips .chip-f button")
    assert page.inner_text("#filter-chips") == ""
    assert not page.is_checked("#f-changed")

    page.keyboard.press("t")  # 目录收起，左侧留把手
    assert "toc-collapsed" in classes(page) and page.is_visible("#toc-handle") and not page.is_visible("#toc")
    page.keyboard.press("n")  # 批注全部收起，段落旁显示计数
    row = '[data-pid="intro-02"]'
    assert "notes-collapsed" in classes(page)
    assert not page.is_visible(f"{row} .note") and page.inner_text(f"{row} .note-count") == "批注 1"
    page.click(f"{row} .note-count")
    assert page.is_visible(f"{row} .note")
    page.reload(wait_until="networkidle")  # 状态记在 localStorage
    page.wait_for_selector("#doc .row")
    assert {"toc-collapsed", "notes-collapsed"} <= classes(page)
    page.mouse.move(700, 600)
    page.keyboard.press("t")
    page.keyboard.press("n")
    assert not {"toc-collapsed", "notes-collapsed"} & classes(page)

    page.keyboard.press("h")  # 隐藏顶栏，再按一次恢复
    page.wait_for_timeout(350)
    assert "bar-hidden" in classes(page)
    assert page.evaluate("document.querySelector('#top').getBoundingClientRect().bottom") <= 1
    page.keyboard.press("h")
    page.wait_for_timeout(350)
    assert "bar-hidden" not in classes(page)

    # 在输入框里打字不触发快捷键。
    page.click(f"{row} .act-note")
    page.type(f"{row} .note-editor textarea[name=text]", "hbtns")
    assert not {"bar-hidden", "toc-collapsed", "notes-collapsed"} & classes(page)
    assert not page.is_visible("#settings-panel")
    page.keyboard.press("Escape")

    # 自动隐藏：向下滚动时顶栏滑出，向上滚动时回来。
    page.mouse.move(700, 600)
    page.evaluate("window.scrollTo(0, 3000)")
    page.wait_for_timeout(150)
    page.evaluate("window.scrollTo(0, 3600)")
    page.wait_for_timeout(300)
    assert "header-away" in classes(page)
    page.evaluate("window.scrollTo(0, 3200)")
    page.wait_for_timeout(300)
    assert "header-away" not in classes(page)
    assert errors == []
    ctx.close()


def test_phone_bar_and_settings_sheet(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 390, "height": 844}, is_mobile=True,
                                  has_touch=True, color_scheme="dark")
    assert header_height(page) <= 44
    widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert widths[0] <= widths[1], widths
    page.click("#settings-btn")
    page.wait_for_timeout(300)  # 底部抽屉有 200 ms 的滑入动画
    sheet = page.evaluate("(() => { const r = document.querySelector('#settings-panel').getBoundingClientRect();"
                          " return [r.left, r.right, r.bottom, innerWidth, innerHeight]; })()")
    assert sheet[0] <= 1 and sheet[1] >= sheet[3] - 1 and abs(sheet[2] - sheet[4]) <= 1, sheet  # 底部抽屉
    assert page.is_visible("#sheet-scrim")
    page.click("#sheet-scrim", position={"x": 20, "y": 20})
    assert not page.is_visible("#settings-panel")
    page.click('#view-toggle [data-view="zh"]')
    assert "notes-side" not in classes(page), "手机上批注总在段下"
    assert errors == []
    ctx.close()


def test_note_form_is_just_a_text_box(live_url, browser):
    """批注表单只有文本框（加自动取的引文）：Enter 保存、Shift+Enter 换行；卡片不显示语言和类别。"""
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    row = '[data-pid="front-02"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.hover(f"{row} .cell.zh")  # 双栏段下批注时两栏各自浮动，.cells 本身没有高度
    page.click(f"{row} .act-note")
    form = f"{row} .note-editor"
    assert page.locator(f"{form} input, {form} select").count() == 0
    assert page.locator(f"{form} textarea").count() == 1
    page.type(f"{form} textarea", "第一行")
    page.keyboard.press("Shift+Enter")
    page.type(f"{form} textarea", "第二行")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{row} .note .note-text")
    assert page.inner_text(f"{row} .note .note-text") == "第一行\n第二行"
    assert page.locator(f"{row} .note .chip.cat").count() == 0
    saved = json.loads(urllib.request.urlopen(live_url + "api/papers/example/annotations", timeout=30).read())
    note = next(n for n in saved["annotations"] if n["para_id"] == "front-02")
    assert note["lang"] == "auto" and note["category"] == "其他" and note["text"] == "第一行\n第二行"
    page.click(f'{row} .note[data-id="{note["id"]}"] .act-edit')  # 编辑：Ctrl+Enter 同样保存
    page.fill(f"{form} textarea", "改过的批注")
    page.keyboard.press("Control+Enter")
    page.wait_for_selector(f"{row} .note .note-text >> text=改过的批注")  # 页面 CSP 不允许 wait_for_function 的字符串求值
    assert page.locator(f"{row} .note-editor").count() == 0
    assert errors == []
    ctx.close()


def plain_quote(url: str, pid: str) -> str:
    """取段落中文首段里一小段不含数学式与引文编号的纯文字作为引文。"""
    doc = json.loads(urllib.request.urlopen(url + "api/papers/example/document", timeout=60).read())
    row = next(r for r in doc["rows"] if r.get("id") == pid)
    text = re.sub(r"<[^>]+>", "", row["zh"]["html"].split('<span class="math"')[0])
    return re.sub(r"\s+", "", text)[2:10]


EN_SAMPLE = "Ground truth in simulation plays the role of privileged information for the policy. "
CARD = """id => {
  const card = document.querySelector(`.note[data-id="${id}"]`);
  const row = card.closest('.row');
  const cells = row.querySelector(':scope > .cells, :scope > .heading-cells').getBoundingClientRect();
  const marks = [...document.querySelectorAll(`mark.qmark[data-note="${id}"]`)].map(m => m.getClientRects()[0]).filter(Boolean);
  const r = card.getBoundingClientRect();
  return {top: r.top, bottom: r.bottom, left: r.left, cellsRight: cells.right,
          markTop: marks.length ? Math.min(...marks.map(m => m.top)) : null, depth: marks.length ? null : null};
}"""


def test_single_view_measure_and_side_notes(live_url, browser):
    quote = plain_quote(live_url, "intro-03")
    target = post_note(live_url, para_id="intro-03", lang="zh", category="措辞", quote=quote, text="侧栏测试")
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1600, "height": 1000}, reduced_motion="reduce")
    page.click('#view-toggle [data-view="zh"]')
    assert "notes-side" in classes(page), "单语视图默认把批注放在右侧栏"
    row = '[data-pid="intro-03"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.hover(f"{row} mark.qmark")
    page.wait_for_timeout(250)
    chars = page.evaluate(f"""() => {{ const cell = document.querySelector('{row} .cell.zh');
      return cell.getBoundingClientRect().width / parseFloat(getComputedStyle(cell).fontSize); }}""")
    assert 40 <= chars <= 46.5, chars  # 中文每行约 44 个汉字
    geo = page.evaluate(CARD, target["id"])
    assert geo["left"] - geo["cellsRight"] >= 20 and abs(geo["top"] - geo["markTop"]) <= 3, geo
    assert page.inner_text(f"{row} mark.qmark") == quote

    page.hover(f'{row} .note[data-id="{target["id"]}"]')
    assert page.evaluate(f"document.querySelector('{row} mark.qmark').classList.contains('active')")
    assert page.evaluate("!document.querySelector('#connector').hasAttribute('hidden')")
    page.click(f'{row} .note[data-id="{target["id"]}"] .note-text')
    assert page.evaluate(f"document.querySelector('{row}').classList.contains('flash')")

    page.click('#view-toggle [data-view="en"]')
    page.wait_for_timeout(200)
    per_line = page.evaluate(f"""() => {{
      const content = document.querySelector('{row} .cell.en .content');
      const probe = document.createElement('span');
      probe.style.whiteSpace = 'nowrap';
      probe.textContent = {json.dumps(EN_SAMPLE * 4)};
      content.appendChild(probe);
      const avg = probe.getBoundingClientRect().width / probe.textContent.length;
      probe.remove();
      return content.getBoundingClientRect().width / avg;
    }}""")
    assert 85 <= per_line <= 102, per_line  # 英文每行约 90–100 个字符

    # 选中文字后点“+ 批注”：编辑时引文在段落中实时高亮，取消后移除。
    page.click('#view-toggle [data-view="zh"]')
    # 段落号随稿件变化：在页面上找第一个还没有批注的正文段，选中其中一段纯文字。
    picked = page.evaluate("""() => {
      const plain = n => !n.parentElement.closest('.math, .katex, .cite, a, .chip, .unk, .todo')
        && /^\\s*\\S{6}/.test(n.textContent);
      for (const row of document.querySelectorAll('#doc > .row.block.kind-para')) {
        if (row.hidden || row.querySelector('.note')) continue;
        const p = row.querySelector('.cell.zh .content p');
        if (!p) continue;
        const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT,
          {acceptNode: n => plain(n) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP});
        const node = walker.nextNode();
        if (!node) continue;
        row.scrollIntoView({block: 'center'});
        const start = node.textContent.search(/\\S/);
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + 6);
        const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
        document.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
        return {pid: row.dataset.pid, text: range.toString()};
      }
      return null;
    }""")
    assert picked, "找不到可选中的正文段"
    page.wait_for_timeout(300)
    page.click("#sel-note")
    live = f'[data-pid="{picked["pid"]}"] mark.qmark.live'
    page.wait_for_selector(live)
    assert page.inner_text(f'[data-pid="{picked["pid"]}"] .note-editor .ed-quote') == picked["text"]
    page.keyboard.press("Escape")
    assert page.evaluate("document.querySelectorAll('mark.qmark.live').length") == 0

    # 双栏：窗口不够三栏时退回段下；加宽并收起目录后显示在侧栏；选择记在 localStorage。
    page.click('#view-toggle [data-view="dual"]')
    page.mouse.move(800, 600)
    page.keyboard.press("s")
    assert "notes-side" not in classes(page)
    assert "fallback" in page.get_attribute("#rail-toggle", "class")
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.keyboard.press("t")
    page.wait_for_timeout(300)
    assert "notes-side" in classes(page)
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert "notes-side" in classes(page)
    assert errors == []
    ctx.close()


def sentence_quotes(url: str, need: int, exclude: set[str]) -> tuple[str, list[str]]:
    """找一个中文段落，取其中 need 个不含数学式与交叉引用、且在段内唯一的句子开头作为引文。"""
    doc = json.loads(urllib.request.urlopen(url + "api/papers/example/document", timeout=60).read())
    notes = json.loads(urllib.request.urlopen(url + "api/papers/example/annotations", timeout=60).read())["annotations"]
    used = exclude | {n["para_id"] for n in notes}
    for row in doc["rows"]:
        if row.get("type") != "block" or row.get("kind") != "para" or not row.get("zh") or row["id"] in used:
            continue
        html = row["zh"]["html"]
        plain = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", html))
        quotes = []
        for part in html.split("。"):
            if 'class="math' in part or "<a " in part:
                continue
            text = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", part)).lstrip("，；：、（）")
            if len(text) >= 12 and plain.count(text[:8]) == 1:
                quotes.append(text[:8])
        if len(quotes) >= need:
            return row["id"], quotes[:need]
    raise AssertionError("找不到含足够多独立句子的段落")


RAIL_STATE = """() => {
  const base = document.querySelector('#doc').getBoundingClientRect().top;
  return [...document.querySelectorAll('#doc > .row > .notes > .note, #doc > .row > .notes > .note-editor')]
    .filter(c => !c.hidden && c.offsetHeight && !c.closest('.row').hidden)
    .map((c, i) => ({id: c.dataset.id, order: i, anchor: +c.dataset.anchor, height: c.offsetHeight,
                     top: c.getBoundingClientRect().top - base, active: c.classList.contains('rail-active')}));
}"""


def expected_packing(cards: list[dict], gap: float = 10) -> list[float]:
    """与页面相同的一维排布：带权保序回归（当前卡片权重极大），独立实现用来核对。"""
    offsets, acc = [], 0.0
    for card in cards:
        offsets.append(acc)
        acc += card["height"] + gap
    blocks: list[list[float]] = []
    for card, c in zip(cards, offsets):
        w = 1e6 if card["active"] else 1.0
        blocks.append([w * (card["anchor"] - c), w, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            sw, ww, n = blocks.pop()
            blocks[-1][0] += sw
            blocks[-1][1] += ww
            blocks[-1][2] += n
    tops, i = [], 0
    for sw, ww, n in blocks:
        z = max(sw / ww, 0.0)
        for _ in range(int(n)):
            tops.append(z + offsets[i])
            i += 1
    return tops


def test_rail_cards_align_with_their_own_quotes(live_url, browser):
    pid, quotes = sentence_quotes(live_url, 5, {"intro-02", "intro-03", "intro-04"})
    ids = [post_note(live_url, para_id=pid, lang="zh", category="措辞", quote=q, text=f"第 {i + 1} 句的批注")["id"]
           for i, q in enumerate(quotes)]
    outer_pid, outer_quotes = sentence_quotes(live_url, 1, {"intro-02", "intro-03", "intro-04", pid})
    long_quote = outer_quotes[0]
    nested_outer = post_note(live_url, para_id=outer_pid, lang="zh", category="内容", quote=long_quote, text="外层引文")["id"]
    nested_inner = post_note(live_url, para_id=outer_pid, lang="zh", category="数字", quote=long_quote[3:6],
                             text="内层引文")["id"]

    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1600, "height": 1000}, reduced_motion="reduce")
    page.click('#view-toggle [data-view="zh"]')
    assert "notes-side" in classes(page)
    row = f'[data-pid="{pid}"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(200)

    # 悬停第 4 条引文：第 4 张卡片正好在这句话旁边。
    page.hover(f'{row} mark.qmark[data-note="{ids[3]}"]')
    page.wait_for_timeout(250)
    geo = page.evaluate(CARD, ids[3])
    assert abs(geo["top"] - geo["markTop"]) <= 3, geo

    # 静止（鼠标离开正文）：卡片按锚点顺序排开，互不重叠，位置等于最小偏移排布的结果。
    page.mouse.move(60, 500)
    page.wait_for_timeout(250)
    cards = sorted(page.evaluate(RAIL_STATE), key=lambda c: (c["anchor"], c["order"]))
    for a, b in zip(cards, cards[1:]):
        assert b["top"] >= a["top"] + a["height"] + 9, (a, b)
    for card, top in zip(cards, expected_packing(cards)):
        assert abs(card["top"] - top) <= 2, (card, top)

    # 跟随滚动：一条独占一行的引文到达阅读线（视口 35%）时，它的卡片对齐（同一行的几条引文只能对齐其中一条）。
    anchors = {c["id"]: c["anchor"] for c in cards}
    alone = [i for i in ids if sum(1 for a in anchors.values() if abs(a - anchors[str(i)]) < 3) == 1]
    assert alone, anchors
    follow = alone[0]
    page.evaluate(f"""() => {{ const m = document.querySelector('mark.qmark[data-note="{follow}"]');
      window.scrollTo(0, window.scrollY + m.getClientRects()[0].top - innerHeight * 0.35); }}""")
    page.wait_for_timeout(300)
    geo = page.evaluate(CARD, follow)
    assert abs(geo["top"] - geo["markTop"]) <= 3, geo

    # 重叠引文：外层与内层各自可以悬停；内层另画一条偏移的下划线。
    outer_row = f'[data-pid="{outer_pid}"]'
    page.evaluate(f"document.querySelector('{outer_row}').scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(200)
    inner = f'mark.qmark[data-note="{nested_inner}"]'
    assert page.get_attribute(inner, "data-depth") == "2"
    point = page.evaluate(f"""() => {{
      const outer = document.querySelector('mark.qmark[data-note="{nested_outer}"]');
      const node = document.createTreeWalker(outer, NodeFilter.SHOW_TEXT).nextNode();
      const range = document.createRange(); range.setStart(node, 0); range.setEnd(node, 1);
      const r = range.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2];
    }}""")
    page.mouse.move(*point)
    page.wait_for_timeout(250)
    geo = page.evaluate(CARD, nested_outer)
    assert abs(geo["top"] - geo["markTop"]) <= 3, geo
    page.hover(inner)
    page.wait_for_timeout(250)
    geo = page.evaluate(CARD, nested_inner)
    assert abs(geo["top"] - geo["markTop"]) <= 3, geo
    duration = page.evaluate(f"getComputedStyle(document.querySelector('.note[data-id=\"{ids[0]}\"]')).transitionDuration")
    assert duration == "0s", duration  # 减少动态效果：不做滑动动画
    assert errors == []
    ctx.close()

    # 双栏的侧栏模式行为相同；正常动态效果时 180 ms 缓出。
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1920, "height": 1080})
    page.mouse.move(900, 600)
    page.keyboard.press("t")
    page.click('#view-toggle [data-view="dual"]')
    if "notes-side" not in classes(page):
        page.click("#rail-toggle")
    assert "notes-side" in classes(page)
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.hover(f'{row} mark.qmark[data-note="{ids[3]}"]')
    page.wait_for_timeout(450)
    geo = page.evaluate(CARD, ids[3])
    assert abs(geo["top"] - geo["markTop"]) <= 3, geo
    duration = page.evaluate(f"getComputedStyle(document.querySelector('.note[data-id=\"{ids[0]}\"]')).transitionDuration")
    assert duration == "0.18s", duration
    assert errors == []
    ctx.close()


def test_compressed_cite_group_tooltip_lists_all(live_url, browser):
    """悬停压缩后的引用组（如 [17–19]）显示组内全部文献，不只是被悬停的那一个。"""
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1600, "height": 1000})
    info = page.evaluate("""() => {
      for (const c of document.querySelectorAll('.cite[data-cites]')) {
        const keys = c.dataset.cites.split(',');
        if (keys.length >= 3) return {keys: keys.length, idx: [...document.querySelectorAll('.cite[data-cites]')].indexOf(c)};
      }
      return null; }""")
    assert info, "正文应至少有一个含 3 个以上文献的引用组"
    page.evaluate("([i]) => document.querySelectorAll('.cite[data-cites]')[i].scrollIntoView({block: 'center'})", [info["idx"]])
    page.locator(".cite[data-cites]").nth(info["idx"]).hover()
    page.wait_for_selector("#tooltip:not([hidden])")
    assert page.locator("#tooltip .tt-item").count() == info["keys"]
    assert not errors
    ctx.close()
