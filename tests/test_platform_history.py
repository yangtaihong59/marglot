"""本地偏好保护与真实可撤销操作。"""
from __future__ import annotations

from test_platform_ui import ui_page  # noqa: F401


def test_local_history(ui_page):
    p = ui_page
    ident = p.evaluate("Tiling.open({app:'settings',state:{}})")
    pref = p.locator('[data-pref=font] [data-v=sans]')
    pref.click()
    assert p.evaluate("document.body.classList.contains('font-sans')")
    p.locator("#toast button").click()
    assert not p.evaluate("document.body.classList.contains('font-sans')")
    pref.click()
    p.evaluate("Tiling.env.prefs.set('font','serif')")
    p.locator("#toast button").click()
    assert "未覆盖" in p.locator("#toast").inner_text()
    p.evaluate("id => Tiling.run('close', null, id)", ident)
    pref.wait_for(state="detached")
    p.locator("#toast button").click()
    pref.wait_for()


def test_edit_history(ui_page):
    p = ui_page
    note = p.evaluate("""async () => {
        const n = await Tiling.env.api('papers/demo/annotations', {method:'POST',
          body:{doc:'main',para_id:'intro-01',text:'最初的批注'}});
        await Tiling.env.review('demo').refreshNotes();
        return n;
    }""")
    card = p.locator(f'.note[data-id="{note["id"]}"]')
    card.locator(".act-edit").click()
    p.locator(".note-editor textarea").fill("修改后的文字")
    p.keyboard.press("Control+Enter")
    card.get_by_text("修改后的文字").wait_for()
    p.locator("#toast button").click()
    card.get_by_text("最初的批注").wait_for()
    p.evaluate("Tiling.open({app:'history', state:{}})")
    history = p.locator(".history-pane")
    history.get_by_text("重做", exact=True).last.click()
    card.get_by_text("修改后的文字").wait_for()
    history.get_by_role("button", name="撤销", exact=True).wait_for()
