"""浏览器端：上下翻（未读、待处理批注）按页面上的文中顺序走。只有一种语言的新段收在“缺 N 段”折叠条里时，
跳到它要先展开，否则它不占位置、滚动落到页首，之后的跳转就乱了顺序。用 demo 稿件，不读真实稿件。"""

from __future__ import annotations

import json
import urllib.request

import pytest

from conftest import tbl
from marglot.server import create_app

sync_api = pytest.importorskip("playwright.sync_api")
from test_ui_plugins import serve  # noqa: E402

TOP = """() => { const line = document.querySelector('#top').getBoundingClientRect().bottom + 30;
  const els = [...document.querySelectorAll('#doc > .row')];
  const el = els.find((e) => e.getClientRects().length && e.getBoundingClientRect().bottom > line);
  return [els.indexOf(el), el.dataset.pid]; }"""


@pytest.fixture
def url(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    # 中文稿在 intro-01 与 intro-02 之间新插一段（英文还没有）：双栏里它收在“英文缺 1 段”折叠条里
    tex = ms / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace("%%¶ intro-02", "%%¶ intro-new\n新插的一段，英文稿还没有。\n%%¶ intro-02", 1),
                   encoding="utf-8")
    server, thread, base = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    for pid in ("intro-04", "intro-new"):  # 批注按创建先后是 intro-04 在前，文中顺序是 intro-new 在前
        req = urllib.request.Request(base + "api/papers/demo/annotations", method="POST",
                                     data=json.dumps({"para_id": pid, "lang": "zh", "text": "看一下"}).encode(),
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
    req = urllib.request.Request(base + "api/papers/demo/rounds/submit", method="POST", data=b"{}",
                                 headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=60).read()
    yield base + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


def test_unread_and_pending_follow_text_order(url, browser):
    ctx = browser.new_context(viewport={"width": 1400, "height": 600})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    order = page.evaluate("[...document.querySelectorAll('#doc > .row')].map((e) => e.dataset.pid)")
    assert order.index("intro-01") < order.index("intro-new") < order.index("intro-02")
    seen = []
    for _ in range(8):
        page.click("#unread-next")
        page.wait_for_timeout(250)
        seen.append(page.evaluate(TOP))
    idx = [i for i, _ in seen]
    wrap = next((k for k in range(1, len(idx)) if idx[k] < idx[k - 1]), len(idx))  # 到末尾后回到开头
    assert idx[:wrap] == sorted(idx[:wrap]) and idx[wrap:] == sorted(idx[wrap:]), seen  # 页尾几段滚不动时顶部段可能重复
    assert "intro-new" in [pid for _, pid in seen], "跳到了新插的段，并把它展开"
    assert page.evaluate("document.querySelector('[data-pid=\"intro-new\"]').getClientRects().length") > 0
    # 待处理批注：按文中顺序（intro-new 在 intro-04 之前），不是按创建先后
    page.evaluate("scrollTo(0, 0)")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    hits = []
    for _ in range(2):
        page.click("#pending-next")
        page.wait_for_timeout(400)
        hits.append(page.evaluate("document.querySelector('.note.active') && document.querySelector('.note.active').closest('.row').dataset.pid"))
    assert hits == ["intro-new", "intro-04"], hits
    assert not errors, errors
    ctx.close()
