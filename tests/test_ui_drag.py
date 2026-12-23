"""拖动窗口与分隔条：不触发整页样式重算，松手后状态干净；目录长编号不与标题重叠。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui_shell import open_shell, ws_state  # noqa: E402

W2 = ".win[data-id=w2]"
LEFT = """() => ({shields: document.querySelectorAll('.drag-shield').length,
  cls: ['drag-h', 'drag-v', 'wm-dragging'].filter((c) => document.body.classList.contains(c)),
  style: document.querySelector('.win[data-id=w2]').style.cssText})"""
INHERITED = """() => { const s = getComputedStyle(document.body);
  return [s.cursor, s.pointerEvents, s.userSelect || s.webkitUserSelect]; }"""


def center(page, sel):
    b = page.locator(sel).first.bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def test_split_drag_uses_shield_and_keeps_splitter(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url, single=False)
    page.wait_for_selector(f"{W2} .toc a")
    before = page.evaluate(INHERITED)
    page.evaluate("window.__split = document.querySelector('.ws:not(.off) > .split')")
    x, y = center(page, ".ws:not(.off) > .split")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 120, y, steps=6)
    page.wait_for_timeout(60)
    assert page.evaluate("getComputedStyle(document.querySelector('.drag-shield')).cursor") == "col-resize"
    assert page.evaluate(INHERITED) == before
    page.mouse.up()
    assert page.evaluate("window.__split.isConnected")
    left = page.evaluate(LEFT)
    assert left["shields"] == 0 and left["cls"] == []
    # 沿用的分隔条第二次拖动从新位置算起
    x2, y2 = center(page, ".ws:not(.off) > .split")
    assert abs(x2 - x - 120) < 3
    page.mouse.move(x2, y2)
    page.mouse.down()
    page.mouse.move(x2 - 60, y2, steps=4)
    page.mouse.up()
    assert abs(center(page, ".ws:not(.off) > .split")[0] - x2 + 60) < 3
    assert errors == []
    ctx.close()


def test_float_move_and_resize_commit_final_rect(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url, single=False)
    page.wait_for_selector(f"{W2} .toc a")
    page.evaluate("Tiling.run('float', null, 'w2')")
    page.wait_for_timeout(500)
    a = page.locator(W2).bounding_box()
    t = page.locator(f"{W2} .win-title").bounding_box()
    page.mouse.move(t["x"] + 4, t["y"] + 6)
    page.mouse.down()
    page.mouse.move(t["x"] + 84, t["y"] + 46, steps=5)
    page.mouse.up()   # 不等下一帧：最后一次移动也要算数
    b = page.locator(W2).bounding_box()
    assert abs(b["x"] - a["x"] - 80) < 2 and abs(b["y"] - a["y"] - 40) < 2
    x, y = center(page, f'{W2} .win-edge[data-edge="se"]')
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 50, y - 40, steps=5)
    page.mouse.up()
    c = page.locator(W2).bounding_box()
    assert abs(b["width"] - c["width"] - 50) < 2 and abs(b["height"] - c["height"] - 40) < 2
    rect = ws_state(page)["floats"][0]
    rect = rect.get("rect", rect)
    assert abs(rect["w"] - c["width"]) < 2 and abs(rect["h"] - c["height"]) < 2
    left = page.evaluate(LEFT)
    assert left["shields"] == 0 and left["cls"] == [] and "transform:" not in left["style"] and "will-change" not in left["style"]
    assert errors == []
    ctx.close()


def test_toc_long_numbers_do_not_overlap_titles(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url, single=False)
    page.wait_for_selector(f"{W2} .toc a")
    gaps = page.evaluate("""() => { const nav = document.querySelector('.toc'); const out = [];
      for (const [lvl, num] of [['section', 'S3'], ['subsection', 'S3.5'], ['subsubsection', 'S3.5.4']]) {
        const a = document.createElement('a'); a.className = 'lvl-' + lvl;
        a.innerHTML = `<span class="tnum">${num}</span><span class="ttl">标题</span><span class="tun"></span><span class="cnts"></span>`;
        nav.append(a);
        const r = document.createRange(); r.selectNodeContents(a.querySelector('.tnum'));
        out.push(a.querySelector('.ttl').getBoundingClientRect().left - r.getBoundingClientRect().right);
      } return out; }""")
    assert all(g >= 4 for g in gaps), gaps
    assert errors == []
    ctx.close()
