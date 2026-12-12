# SPDX-License-Identifier: MPL-2.0

"""浏览器内操作两层、锁与来源，版本冲突不覆盖输入。"""

from conftest import serve, single_doc_layout
from test_ui_shell import launch

from marglot.server import create_app


def test_style_window(demo_cfg, tmp_path, browser):
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table={"enable": ["style-memory"], "disable": ["rail"]})
    store = app.state.registry.store("demo")
    store.create(para_id="intro-01", text="补对照组")
    store.reply(1, "replied", "已补")
    store.submit_round()
    store.followup(1, "还要写差值")
    store.submit_round()
    store.reply(2, "replied", "已改表格")
    store.accept(1)
    server, thread, url = serve(app)
    ctx = browser.new_context()
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    dialogs = []

    def confirm(dialog):
        dialogs.append(dialog.message)
        if "建议不超过" in dialog.message and dialogs.count(dialog.message) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", confirm)
    try:
        page.goto(url)
        page.wait_for_selector('.row[data-pid="intro-01"]')
        launch(page, "写作倾向", keyboard=False)
        pane = page.locator(".style-pane")
        page.click(".style-head .win-more")
        page.wait_for_selector("#win-menu:not([hidden])")
        page.keyboard.press("Escape")
        page.click(".sm-add")
        pane.locator("textarea").fill("先列出基线")
        pane.locator("input").fill("2")
        pane.get_by_text("核对原文").click()
        pane.get_by_text("已改表格", exact=False).wait_for()
        pane.get_by_text("保存并锁定").click()
        pane.get_by_text("已锁定").wait_for()
        pane.get_by_text("#2").click()
        page.wait_for_selector('.note-child[data-cid="2"]')

        def act(action, i=0):
            row = pane.locator(".sm-row").nth(i)
            row.locator("summary").click()
            row.locator(f'[data-act="{action}"]').click()

        act("unlock")
        pane.locator(".sm-lock").wait_for(state="detached")
        act("lock")
        pane.locator(".sm-lock").wait_for()
        act("promote")
        page.get_by_text("查看全局").click()
        pane.get_by_text("对所有仓库生效", exact=False).wait_for()
        assert "2026-demo-paper #2" in pane.inner_text()
        assert not pane.locator("[data-source]").count()
        for scope in ("global", "paper"):
            page.click(f'[data-scope="{scope}"]')
            page.click(".sm-add")
            pane.locator("textarea").fill("图注写全单位")
            pane.locator("input").fill("1")
            pane.get_by_text("保存并锁定").click()
            pane.locator(".sm-row").nth(1).wait_for()
            act("up", 1)
            pane.locator(".sm-row").first.get_by_text("图注写全单位").wait_for()
            pane.get_by_text("图注写全单位").click()
            pane.locator("textarea").fill("图注写全组名")
            pane.get_by_text("保存并锁定").click()
            pane.get_by_text("图注写全组名").wait_for()
            act("delete")
            pane.locator(".sm-row").nth(1).wait_for(state="detached")
        pane.get_by_text("先列出基线").click()
        pane.locator("textarea").fill("我的草稿")
        endpoint = url + "api/papers/demo/style"
        rev = ctx.request.get(endpoint).json()["paper"]["rev"]
        assert ctx.request.post(endpoint, headers={"X-Paper-Review": "1"}, data={
            "action": "edit", "scope": "paper", "id": 1, "rev": rev, "text": "外部新版"}).ok
        pane.get_by_text("保存并锁定").click()
        pane.locator(".sm-warning", has_text="外部新版").wait_for()
        assert pane.locator("textarea").input_value() == "我的草稿"
        page.click('[data-scope="global"]')
        page.click('[data-scope="paper"]')
        assert pane.locator("textarea").input_value() == "我的草稿"
        pane.get_by_text("取消").click()
        page.click(".sm-add")
        pane.locator("textarea").fill("🌊"*61)
        pane.locator("input").fill("2")
        pane.get_by_text("保存并锁定").click()
        assert "先合并或删减" in dialogs[-1] and pane.locator("textarea").is_visible()
        pane.get_by_text("保存并锁定").click()
        pane.locator("p.sm-warning").wait_for()
        assert page.locator('[data-scope="paper"].sm-warning').is_visible()
        assert not errors
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)
