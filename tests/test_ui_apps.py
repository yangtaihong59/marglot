"""浏览器端：目录、批注列表、文档管理（页数、构建、清单声明）、离线草稿、轮询提示条、其余设置项与
各插件关闭时的界面。
演示稿件用 conftest 的 live_url（临时 state）；改稿件的用例用临时仓库。"""

from __future__ import annotations

import json
import urllib.request
import re

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import post_note, serve, tbl, wait_until  # noqa: E402
from test_multiwork import mini_paper, write  # noqa: E402
from test_ui_shell import open_shell  # noqa: E402
from test_ui_review import center, row  # noqa: E402

from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
ROWS = f"{W1} .doc-root > .row"
TOC = ".win .toc-app"
OUTLINE = "async () => (await (await fetch('api/papers/example/document')).json()).toc_langs"


def open_app(page, label: str) -> None:
    """从启动器打开一个应用（按名字精确匹配）。"""
    page.keyboard.press("Alt+Enter")
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click(f'#launcher-list li:has(.li-label:text-is("{label}"))')


def set_view(page, view: str) -> None:
    page.click(f'{W1} .win-tools [data-view="{view}"]')


def titles(page) -> list[str]:
    return page.eval_on_selector_all(f"{TOC} a[data-k]:not(.lvl-front) .ttl", "els => els.map((e) => e.textContent)")


# ---------------------------------------------------------------- 目录

def test_toc_follows_view_language_and_dual_subtitles(live_url, browser):
    """目录语言跟随视图（英文视图用英文），双栏时另一语言作小号副标题；结构差异提示只标在顶层条目上。"""
    ctx, page, errors = open_shell(browser, live_url)
    open_app(page, "目录")
    page.wait_for_selector(f"{TOC} a[data-k]")
    outline = page.evaluate(OUTLINE)
    zh = [e["title"] for e in outline["zh"]["entries"]]
    en = [e["title"] for e in outline["en"]["entries"]]

    set_view(page, "zh")
    wait_until(page, f"document.querySelectorAll('{TOC} .tsub').length === 0")
    assert len(titles(page)) == len(zh)
    assert page.get_attribute('.win-tools [data-toc-lang="zh"]', "aria-pressed") == "true"

    set_view(page, "dual")
    paired = sum(1 for e in outline["zh"]["entries"] if e["pair"] is not None)
    wait_until(page, f"document.querySelectorAll('{TOC} .tsub').length === {paired}")
    assert len(titles(page)) == len(zh), "双栏用中文标题序列"
    marked = [e for e in outline["zh"]["entries"] if e.get("struct")]
    assert page.locator(f"{TOC} .tstruct").count() == len(marked)
    if marked:
        assert page.get_attribute(f"{TOC} .tstruct >> nth=0", "title").startswith("英文结构不同")

    set_view(page, "en")
    wait_until(page, f"document.querySelectorAll('{TOC} a[data-k]:not(.lvl-front)').length === {len(en)}")
    assert page.locator(f"{TOC} .tsub").count() == 0
    # 目录头部的语言切换：英文视图下切到中文；换视图后恢复跟随视图。
    page.click('.win-tools [data-toc-lang="zh"]')
    assert len(titles(page)) == len(zh)
    set_view(page, "dual")
    set_view(page, "en")
    wait_until(page, f"document.querySelectorAll('{TOC} a[data-k]:not(.lvl-front)').length === {len(en)}")
    assert errors == []
    ctx.close()


def test_toc_single_side_and_cross_language_jump(live_url, browser):
    """点条目在阅读窗口里跳到该标题所在的行（看不见时跳到本节第一行看得见的内容），当前节高亮。"""
    ctx, page, errors = open_shell(browser, live_url)
    open_app(page, "目录")
    page.wait_for_selector(f"{TOC} a[data-k]")
    outline = page.evaluate(OUTLINE)
    keys = page.evaluate("async () => (await (await fetch('api/papers/example/document')).json()).rows.map((r) => r.key)")
    flashed = f"[...document.querySelectorAll('{ROWS}')].findIndex((r) => r.classList.contains('flash'))"
    for lang in ("zh", "en"):
        single = [k for k, e in enumerate(outline[lang]["entries"]) if e["pair"] is None]
        if not single:
            continue
        set_view(page, lang)
        entry = outline[lang]["entries"][single[0]]
        page.evaluate(f"document.querySelectorAll('{ROWS}.flash').forEach((r) => r.classList.remove('flash'))")
        link = page.locator(f"{TOC} a[data-k]").filter(has_text=entry["title"].replace("$", "")[:6]).first
        link.click()
        wait_until(page, f"{flashed} >= 0")
        assert keys[page.evaluate(flashed)] == entry["key"]
        top = page.evaluate(f"""() => {{ const r = document.querySelector('{ROWS}.flash').getBoundingClientRect();
            return r.top - document.querySelector('{W1} .win-body').getBoundingClientRect().top; }}""")
        assert 0 <= top < 200, top
        assert "active" in link.get_attribute("class")
    # 中文视图里把目录切到英文：只在英文里的标题看不见时，跳到本节第一行看得见的内容
    set_view(page, "zh")
    page.click('.win-tools [data-toc-lang="en"]')
    assert page.get_attribute('.win-tools [data-toc-lang="en"]', "aria-pressed") == "true"
    page.evaluate(f"document.querySelectorAll('{ROWS}.flash').forEach((r) => r.classList.remove('flash'))")
    page.locator(f"{TOC} a.lvl-section").nth(1).click()
    wait_until(page, f"!!document.querySelector('{ROWS}.flash')")
    assert page.evaluate(f"document.querySelector('{ROWS}.flash').offsetParent !== null")
    assert errors == []
    ctx.close()


def test_toc_unread_and_note_counts_and_open_beside(live_url, browser):
    """目录的未读数与“改 n / 注 n”：标已读后本节未读减一，
    新批注后本节“注 n”加一。工作区没有阅读窗口时目录显示本论文正文，点条目在旁边新开阅读窗口并跳到该节。"""
    ctx, page, errors = open_shell(browser, live_url)
    set_view(page, "zh")
    open_app(page, "目录")
    page.wait_for_selector(f"{TOC} .cnt-unread")
    # 第二个节标题之后、第三个之前的第一段未读正文
    k, pid = page.evaluate(f"""() => {{
        const links = [...document.querySelectorAll('{TOC} a[data-k]')].filter((a) => +a.dataset.index >= 0);
        const rows = [...document.querySelectorAll('{ROWS}')];
        const lo = +document.querySelectorAll('{TOC} a.lvl-section')[1].dataset.index;
        const i = rows.findIndex((el, j) => j > lo && el.classList.contains('is-unread'));
        const own = links.filter((a) => +a.dataset.index < i).pop();
        return [own.dataset.k, rows[i].dataset.pid]; }}""")
    section = f"document.querySelector('{TOC} a[data-k=\"{k}\"]')"
    left = lambda: page.evaluate(f"+({section}).querySelector('.tun').textContent || 0")  # noqa: E731
    notes = lambda: page.evaluate(f"(({section}).querySelector('.cnt-note') || {{textContent: '注 0'}}).textContent")  # noqa: E731
    before, notes_before = left(), notes()
    center(page, f'{ROWS}[data-pid="{pid}"]')
    page.hover(f'{ROWS}[data-pid="{pid}"] .row-head')
    page.click(f'{ROWS}[data-pid="{pid}"] .act-read')
    wait_until(page, f"(+({section}).querySelector('.tun').textContent || 0) === {before - 1}")
    n = int(notes_before.split()[1])
    page.hover(f'{ROWS}[data-pid="{pid}"] .row-head')
    page.click(f'{ROWS}[data-pid="{pid}"] .act-note')
    page.fill(f'{ROWS}[data-pid="{pid}"] .note-editor textarea', "目录计数用批注")
    page.keyboard.press("Enter")
    wait_until(page, f"(({section}).querySelector('.cnt-note') || {{}}).textContent === '注 {n + 1}'")
    assert notes() == f"注 {n + 1}"
    assert page.locator(f"{TOC} .cnt-chg").count() > 0, "本轮改过的段落数"

    # 关掉阅读窗口：目录改为本论文正文；点条目在旁边新开阅读窗口并跳到该节
    page.click(f"{W1} .win-title")
    page.keyboard.press("Alt+KeyQ")
    page.wait_for_selector(W1, state="detached")
    wait_until(page, "[...document.querySelectorAll('.win')].some(w => Tiling.windowTitle(w) === '目录 · 正文')")
    page.locator(f"{TOC} a.lvl-section").nth(2).click()
    page.wait_for_selector(".win .doc-root > .row.flash")
    assert page.locator(".win .doc-root").count() == 1
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 批注列表

def test_notes_list_jumps_to_window_and_paragraph(live_url, browser):
    """应用“批注列表”：本论文全部批注按文档分组，点一条在阅读窗口里跳到该段并聚焦卡片；按轮次 / 状态筛选。"""
    post_note(live_url, para_id="intro-03", lang="zh", category="措辞", text="批注列表跳转用")
    ctx, page, errors = open_shell(browser, live_url)
    open_app(page, "批注列表")
    item = '.win .notes-pane .nl-item:has-text("批注列表跳转用")'
    page.wait_for_selector(item)
    assert "条" in page.inner_text(".win-tools .nl-count")
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    page.click(item)
    wait_until(page, f"!!document.querySelector('{ROWS}[data-pid=\"intro-03\"] .note.active')")
    # 段落滚入窗口可见区（平滑滚动）
    wait_until(page, f"""(() => {{ const r = document.querySelector('{ROWS}[data-pid="intro-03"]').getBoundingClientRect();
        const b = document.querySelector('{W1} .win-body').getBoundingClientRect(); return r.bottom > b.top && r.top < b.bottom; }})()""")
    # 状态筛选：待确认的没有这条
    page.select_option(".win .nl-status", "replied")
    assert page.locator(item).count() == 0
    page.select_option(".win .nl-status", "")
    assert page.locator(item).count() == 1
    # “上一轮”：只看最近一次已提交轮次的批注
    prev = '.win .notes-pane .nl-item:has-text("上一轮 UI 测试批注")'
    page.select_option(".win .nl-round", "prev")
    page.wait_for_selector(prev)
    assert page.locator(item).count() == 0
    page.select_option(".win .nl-round", "focus")
    page.wait_for_selector(item)
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 设置

def test_settings_font_size_width_ids_synced(live_url, browser):
    """设置：字体、字号、版心、段落编号，“已同步”标记默认显示与开关；偏好记在本浏览器。"""
    # 演示稿件没有登记过对齐，先把一段登记为已对齐，才有“已同步”标记可看。
    request = urllib.request.Request(live_url + "api/papers/example/docs/main/sync/align", method="POST",
                                     data=json.dumps({"ids": ["intro-03"]}).encode(),
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=30).read()
    ctx, page, errors = open_shell(browser, live_url)
    assert page.locator(f"{W1} .badge.synced:visible").count() >= 1, "已同步标记默认显示"
    open_app(page, "设置")
    pane = ".win .settings-pane"
    page.wait_for_selector(pane)
    body = lambda: page.evaluate("document.body.className")  # noqa: E731
    page.click(f'{pane} [data-pref=font] [data-v=sans]')
    page.click(f'{pane} [data-pref=size] [data-v=l]')
    page.click(f'{pane} [data-pref=width] [data-v=s]')
    assert {"font-sans", "size-l", "width-s"} <= set(body().split())
    page.uncheck(f"{pane} [data-pref=ids]")
    assert "hide-ids" in body().split() and not page.is_visible(f"{W1} .row .pid")
    page.uncheck(f"{pane} [data-pref=synced]")
    assert page.locator(f"{W1} .badge.synced:visible").count() == 0
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    assert {"font-sans", "size-l", "width-s", "hide-ids"} <= set(body().split()) and "show-synced" not in body().split()
    assert page.get_attribute(f'{pane} [data-pref=size] [data-v=l]', "aria-pressed") == "true"
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 轮询：稿件更新提示条、批注被别处改了

def test_poll_banner_and_remote_notes(live_url, browser):
    """20 秒轮询：/version 签名变了时提示“重新载入”，点后重载并去掉提示；批注被别处改了时直接刷新。"""
    ctx, page, errors = open_shell(browser, live_url)
    page.route("**/api/papers/example/version*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps({"signature": "changed-elsewhere"})))
    page.evaluate("Tiling.env.poll()")
    banner = f"{W1} .doc-banner:not([hidden])"
    page.wait_for_selector(banner)
    assert "已更新" in page.inner_text(banner)
    page.unroute("**/api/papers/example/version*")
    page.click(f"{banner} button")
    page.wait_for_selector(f"{W1} .doc-banner", state="hidden")
    page.wait_for_selector(f"{W1} .row")

    post_note(live_url, para_id="intro-03", lang="zh", category="措辞", text="别处写的批注")
    page.evaluate("Tiling.env.poll()")
    page.wait_for_selector(f'{ROWS}[data-pid="intro-03"] .note:has-text("别处写的批注")')
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 离线草稿

def test_offline_drafts(live, browser):
    """离线草稿：POST 失败暂存为草稿（顶栏“待发送 n 条”），
    恢复后点胶囊补发，原请求 ID 保证只有一条。"""
    url, *_, store = live
    ctx, page, errors = open_shell(browser, url)
    r = row(W1, "res-02")
    center(page, r)
    page.hover(f"{r} .row-head")
    page.click(f"{r} .act-note")
    page.route("**/api/papers/*/annotations", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.fill(f"{r} .note-editor textarea", "离线写的批注")
    page.keyboard.press("Enter")
    page.wait_for_selector("#draft-chip:not([hidden])", timeout=60000)
    assert "待发送 1 条" in page.inner_text("#draft-chip")
    assert not [n for n in store.list() if n["text"] == "离线写的批注"]
    page.unroute("**/api/papers/*/annotations")
    page.click("#draft-chip")
    page.wait_for_selector("#draft-chip", state="hidden", timeout=20000)
    page.wait_for_selector(f'{r} .note:has-text("离线写的批注")')
    assert len([n for n in store.list() if n["text"] == "离线写的批注"]) == 1
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 文档管理

def test_pages_chip_and_docs_window(live_url, browser):
    """页数胶囊与文档管理：
    构建状态、重新解析当前文档（打开着的窗口保持位置重载）、信息栏。"""
    ctx, page, errors = open_shell(browser, live_url)
    assert "页" in page.inner_text("#pages-chip") and re.search(r"\d+/\d+", page.inner_text("#pages-chip"))  # 页数上限取自论文的 paper-review.toml
    open_app(page, "文档管理")
    pane = ".win .docs-pane"
    page.wait_for_selector(f"{pane} .doc-item.current .bstate")
    info = page.inner_text(f"{pane} .docs-info")
    assert "提交" in info and "页数 正文" in info and "渲染" in info
    loads = []
    page.on("request", lambda req: loads.append(req.url) if "/document" in req.url else None)
    page.click(f"{pane} .doc-item.current [data-act=rebuild]")
    page.wait_for_selector(f"{pane} [data-act=rebuild][disabled]", state="detached")
    wait_until(page, f"document.querySelectorAll('{W1} .row').length > 10")
    assert loads, "重新解析后阅读窗口重载"
    assert errors == []
    ctx.close()


@pytest.fixture
def multi(tmp_path):
    from marglot import config as configmod

    repo = tmp_path / "repo"
    repo.mkdir()
    mini_paper(repo, "2030-a")
    cfg = configmod.load(write(tmp_path / "config.toml", f'repo = "{repo}"\n'))
    server, thread, url = serve(create_app(cfg, "2030-a", tmp_path / "state"))
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def test_docs_list_and_declaration(multi, browser):
    """文档管理：自动识别的文档清单、“生成 paper-review.toml”显示清单文本；
    点清单里的文档在旁边打开它。"""
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(multi + "?paper=2030-a", wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    open_app(page, "文档管理")
    pane = ".win .docs-pane"
    page.wait_for_selector(f"{pane} .doc-item")
    assert page.eval_on_selector_all(f"{pane} .doc-item", "els => els.map((e) => e.dataset.doc)") == ["main", "cover_letter"]
    assert "自动识别" in page.inner_text(pane)
    win = page.locator(".win:has(.docs-pane)")
    win.evaluate("el => el.style.width = '280px'")
    assert win.locator('[data-act="rebuild-all"]').is_hidden()
    win.locator(".win-more").click()
    assert "重新解析全部文档" in page.inner_text("#win-menu")
    page.locator("#win-menu button", has_text="生成 paper-review.toml").click()
    page.wait_for_selector(f"{pane} .toml-box:not([hidden]) textarea")
    assert 'id = "cover_letter"' in page.input_value(f"{pane} .toml-box textarea")
    page.click(f'{pane} .doc-item[data-doc=cover_letter] [data-act=open]')
    wait_until(page, "Object.values(Tiling.state.windows).some((w) => w.state && w.state.doc === 'cover_letter')")
    assert errors == []
    ctx.close()


# ---------------------------------------------------------------- 插件逐个关闭

# 插件关闭后启动器里没有的应用、页面上没有的元素（打开时都有）。
GONE = {
    "toc": {"apps": ["目录"]},
    "rail": {"apps": ["批注列表"]},
    "pdf-view": {"apps": ["PDF"]},
    "evidence-ui": {"apps": ["证据"], "sels": [f"{W1} .ev-badge"]},
    "pages": {"sels": ["#pages-chip:not([hidden])"]},
    "sync-badges": {"sels": [f"{W1} .badge.sync"]},
    "reading-progress": {"sels": [f"{W1} .act-read"]},
}


@pytest.mark.parametrize("name", sorted(GONE))
def test_each_plugin_off(cfg, tmp_path, browser, name):
    """插件关掉后
    对应应用不在启动器里、页面元素消失、无脚本错误；其余插件的界面照常。"""
    from test_plugins_each import closure

    disabled = closure(name)
    server, thread, url = serve(create_app(cfg, "example", tmp_path, plugin_table=tbl(disabled)))
    try:
        ctx, page, errors = open_shell(browser, url)
        page.keyboard.press("Alt+Enter")
        page.wait_for_selector("#launcher:not([hidden]) li")
        labels = page.eval_on_selector_all("#launcher-list .li-label", "els => els.map((e) => e.textContent)")
        page.keyboard.press("Escape")
        for off, spec in GONE.items():
            gone = off in disabled
            for app in spec.get("apps", []):
                assert (app not in labels) == gone, (off, app)
            for sel in spec.get("sels", []):
                if off == "evidence-ui":
                    continue  # 演示稿件默认没有证据库：徽标只在 ev_url 用例里检查
                assert (page.query_selector(sel) is None) == gone, (off, sel)
        open_app(page, "设置")
        page.wait_for_selector(".win .settings-pane")
        assert (page.query_selector(".win .settings-pane [data-pref=synced]") is None) == ("sync-badges" in disabled)
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)



def test_notes_loading_error_retry(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url)
    route = "**/api/papers/*/annotations"
    page.route(route, lambda r: r.fulfill(status=503, json={"detail": "批注暂不可用"}))
    page.reload(wait_until="networkidle")
    open_app(page, "批注列表")
    page.select_option(".nl-round", "all")
    page.wait_for_selector('.nl-list [role=alert]:has-text("批注暂不可用")')
    assert not page.inner_text(".nl-count") and "没有符合" not in page.inner_text(".nl-list")
    page.unroute(route)
    pending = []
    page.route(route, lambda r: pending.append(r))
    page.click(".nl-list button")
    page.wait_for_selector('.nl-list [role=status]:has-text("正在载入批注")')
    assert not page.inner_text(".nl-count")
    pending[0].continue_()
    page.wait_for_selector(".nl-item")
    assert page.input_value(".nl-round") == "all"
    assert "条" in page.inner_text(".nl-count")
    assert not errors
    ctx.close()


def test_docs_loading_error_retry(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url)
    pending = []
    page.route("**/api/papers/*/docs", lambda r: pending.append(r), times=1)
    open_app(page, "文档管理")
    page.wait_for_selector('.docs-list [role=status]:has-text("正在载入文档清单")')
    info = page.inner_text(".docs-info")
    assert "提交" in info and "渲染" in info
    pending[0].fulfill(status=503, json={"detail": "清单暂不可用"})
    page.wait_for_selector('.docs-list [role=alert]:has-text("清单暂不可用")')
    assert page.inner_text(".docs-info") == info
    page.click(".docs-list button")
    page.wait_for_selector(".docs-list .doc-item.current")
    assert page.inner_text(".docs-info") == info
    assert not errors
    ctx.close()
