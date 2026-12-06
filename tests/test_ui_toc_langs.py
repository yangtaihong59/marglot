"""浏览器端：目录按一种语言的标题序列建、双栏副标题、目录语言切换、结构差异提示与单侧标题跳转（需要 playwright）。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui import open_page  # noqa: E402

OUTLINE = "async () => (await (await fetch('/api/papers/example/document')).json()).toc_langs"


def titles(page) -> list[str]:
    return page.eval_on_selector_all("#toc a[data-k]:not(.lvl-front) .ttl", "els => els.map((e) => e.textContent)")


def strip_math(text: str) -> str:
    return text.replace("$", "")


def test_toc_follows_view_language_and_dual_subtitles(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    outline = page.evaluate(OUTLINE)
    zh = [e["title"] for e in outline["zh"]["entries"]]
    en = [e["title"] for e in outline["en"]["entries"]]

    page.click('#view-toggle [data-view="zh"]')
    assert len(titles(page)) == len(zh) and page.locator("#toc .tsub").count() == 0
    assert page.get_attribute('#toc [data-toc-lang="zh"]', "aria-pressed") == "true"

    page.click('#view-toggle [data-view="dual"]')
    assert len(titles(page)) == len(zh), "双栏用中文标题序列"
    paired = sum(1 for e in outline["zh"]["entries"] if e["pair"] is not None)
    assert page.locator("#toc .tsub").count() == paired, "只有能配对的条目有英文副标题"

    page.click('#view-toggle [data-view="en"]')
    assert len(titles(page)) == len(en) and page.locator("#toc .tsub").count() == 0

    # 目录头部的语言切换：英文视图下切到中文；换视图后恢复跟随视图。
    page.click('#toc [data-toc-lang="zh"]')
    assert len(titles(page)) == len(zh)
    page.click('#view-toggle [data-view="dual"]')
    page.click('#view-toggle [data-view="en"]')
    assert len(titles(page)) == len(en)
    assert errors == []
    ctx.close()


def test_struct_marks_only_on_top_level_entries(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    page.click('#view-toggle [data-view="dual"]')
    outline = page.evaluate(OUTLINE)
    marked = [e for e in outline["zh"]["entries"] if e.get("struct")]
    assert page.locator("#toc .tstruct").count() == len(marked)
    for e in marked:
        assert e["level"] == outline["zh"]["entries"][0]["level"] or e["level"] in ("part", "section")
    if marked:
        tip = page.get_attribute("#toc .tstruct >> nth=0", "title")
        assert tip.startswith("英文结构不同")
    assert errors == []
    ctx.close()


def test_single_side_heading_jumps_to_its_row(live_url, browser):
    """只在一种语言里的标题也能定位：点目录条目，跳到该语言标题所在的行。"""
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    outline = page.evaluate(OUTLINE)
    for lang, view in (("zh", "zh"), ("en", "en")):
        single = [k for k, e in enumerate(outline[lang]["entries"]) if e["pair"] is None]
        if not single:
            continue
        page.click(f'#view-toggle [data-view="{view}"]')
        entry = outline[lang]["entries"][single[0]]
        link = page.locator("#toc a[data-k]").filter(has_text=strip_math(entry["title"])[:6]).first
        href = link.get_attribute("href")
        link.click()
        page.wait_for_timeout(300)
        assert page.evaluate("location.hash") == href
        row_key = page.evaluate("(id) => { const el = document.getElementById(id); const row = el && el.closest('.row');"
                                " return row ? row.dataset.index : null; }", href[1:])
        keys = page.evaluate("async () => (await (await fetch('/api/papers/example/document')).json()).rows.map((r) => r.key)")
        assert row_key is not None and keys[int(row_key)] == entry["key"]
        top = page.evaluate("(id) => document.getElementById(id).closest('.row').getBoundingClientRect().top", href[1:])
        assert 0 <= top < 200, top
        assert page.locator("#toc a.active").get_attribute("href") == href
    assert errors == []
    ctx.close()


def test_cross_language_pick_jumps_to_visible_row(live_url, browser):
    """中文视图里把目录切到英文：只有英文的标题在中文视图里看不见时，跳到本节第一行看得见的内容。"""
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    page.click('#view-toggle [data-view="zh"]')
    page.click('#toc [data-toc-lang="en"]')
    assert page.get_attribute('#toc [data-toc-lang="en"]', "aria-pressed") == "true"
    page.locator("#toc a.lvl-section").nth(1).click()
    page.wait_for_timeout(300)
    hash_ = page.evaluate("location.hash")
    assert page.evaluate("(id) => { const el = document.getElementById(id); return !!(el && el.offsetParent); }", hash_[1:])
    assert errors == []
    ctx.close()
