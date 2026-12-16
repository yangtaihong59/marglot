"""界面移除后，SDK、组件和保存的其余窗口仍然可用。"""
from __future__ import annotations

from test_platform_ui import ui_page  # noqa: F401


def test_saved_layout_and_sdk(ui_page):
    p = ui_page
    p.add_init_script("""{
      const state = JSON.parse(localStorage.getItem('paper-review:tiling'));
      state.windows.w2 = {app:'developer',state:{}};
      state.nextId = 3;
      Object.assign(state.workspaces[1], {tree:{split:'h',ratio:.5,a:{win:'w1'},b:{win:'w2'}},
        focus:'w2',fullscreen:'w2'});
      localStorage.setItem('paper-review:tiling', JSON.stringify(state));
    }""")
    p.reload(wait_until="networkidle")
    p.locator(".doc-root .row").first.wait_for()
    assert p.evaluate("Object.values(Tiling.state.windows).map(w => w.app)") == ["doc"]
    assert not p.evaluate("Tiling.apps().some(a=>a.name==='developer')")
    sdk = p.evaluate("Tiling.env.api('sdk')")
    assert any(row["name"] == "pdf-view" for row in sdk["plugins"])
    assert "activity.changed" in sdk["events"]
    assert any(item["kind"] == "paper" for item in p.evaluate("Tiling.env.objects.describe()"))


def test_public_composer_preview(ui_page):
    p = ui_page
    p.evaluate("""() => {
      const {ui} = Tiling.env;
      const form = document.createElement('form');
      const input = ui.composer(form,{label:'示例批注',action:'预览',placeholder:'测试',cancel(){form.closest('dialog').close()}});
      const preview = ui.stack();
      form.onsubmit = e => {
        e.preventDefault();
        preview.replaceChildren(ui.card({children:[input.value]}));
      };
      ui.dialog({title:'临时预览',children:[form,preview],initialFocus:input});
    }""")
    p.get_by_label("示例批注").fill("<em>仅预览</em>")
    p.keyboard.press("Enter")
    p.locator(".ui-card").get_by_text("<em>仅预览</em>").wait_for()
    assert not p.locator(".ui-card em").count()
    p.keyboard.press("Escape")
    p.locator(".ui-dialog").wait_for(state="detached")
