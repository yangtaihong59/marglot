"""宿主组件公开合同，使用虚构正文和临时服务。"""
from __future__ import annotations

import pytest

from conftest import serve, single_doc_layout, tbl, wait_until
from marglot.server import create_app


@pytest.fixture
def ui_page(browser, demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        with browser.new_context(viewport={"width": 1300, "height": 850}) as ctx:
            single_doc_layout(ctx, "demo")
            page = ctx.new_page()
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "?paper=demo", wait_until="networkidle")
            page.wait_for_selector(".doc-root .row")
            yield page
            assert not errors
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_ui_components(ui_page):
    page = ui_page
    assert page.evaluate("""() => {
      const ui = Tiling.env.ui;
      const danger = '<img src=x onerror=alert(1)>';
      const tab = ui.tabs({label:'预览', items:[
        {label:'检查',value:'a',children:[ui.badge({label:'待核查'}),ui.tag({label:'草稿'})]},
        {label:'代码',value:'b',children:[ui.codeBlock({code:danger})]}]});
      const sample = ui.panel({title:'面板', children:[
        ui.filterBar({children:[ui.input({label:'筛选'}), ui.select({label:'来源',options:['正文','视频']})]}),
        ui.card({children:[tab,ui.tree({items:[{label:'层级',children:['叶子']}]}),ui.progress({label:'校验',value:30})]}),
        ui.section({children:[ui.loading(),ui.empty(),ui.error({message:danger,retry(){}})]}),
        ui.list({items:['一','二']}),
        ui.actionBar({children:[ui.buttonGroup({items:[{label:'返回'},ui.iconButton({label:'添加',icon:'+'})]})]})]});
      ui.dialog({title:'组件预览',children:[sample]});
      return Object.isFrozen(ui) && ui.version === 1 && ui.composer === Composer && ui.marginLayout === MarginLayout &&
        ui.noteCards === NoteCards && !sample.querySelector('img') && sample.querySelector('progress').value === 30;
    }""")
    page.get_by_role("tab", name="检查").focus()
    page.keyboard.press("ArrowRight")
    assert page.locator(".ui-code").is_visible()
    assert page.get_by_role("tab", name="代码").get_attribute("aria-selected") == "true"
    page.set_viewport_size({"width": 335, "height": 620})
    assert page.locator(".ui-dialog").evaluate("el=>el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth")
    page.keyboard.press("Escape")
    page.wait_for_selector(".ui-dialog", state="detached")


def test_ui_buttons_and_popups(ui_page):
    page = ui_page
    page.evaluate("""() => {
      const ui = Tiling.env.ui;
      window.calls = 0;
      const action = ui.button({label:'提交测试',onClick:()=>new Promise((resolve)=>{
        calls++; window.done = resolve;
      })});
      const menu = ui.button({label:'打开测试',onClick:()=>ui.dropdown({anchor:menu,items:[{label:'第一项'}, {label:'第二项'}]})});
      const ask = ui.button({label:'确认测试',onClick:()=>{ui.confirm({message:'保留草稿？'}).then(ok=>window.answer=ok)}});
      const row = ui.row({children:[action,menu,ask]});
      Object.assign(row.style,{position:'fixed',bottom:'12px',right:'12px',zIndex:'9900'});
      document.body.append(row);
    }""")
    submit = page.get_by_role("button", name="提交测试")
    submit.click()
    assert submit.is_disabled() and submit.get_attribute("aria-busy") == "true"
    assert page.evaluate("() => {done(); return calls}") == 1
    assert submit.is_enabled()
    menu = page.get_by_role("button", name="打开测试")
    menu.click()
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.textContent") == "第二项"
    page.keyboard.press("Escape")
    assert menu.evaluate("el => document.activeElement===el")
    ask = page.get_by_role("button", name="确认测试")
    ask.click()
    page.keyboard.press("Escape")
    wait_until(page, "window.answer===false")
    assert ask.evaluate("el => document.activeElement===el")
