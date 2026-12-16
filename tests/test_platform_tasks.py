"""对话侧提交，简报中核对进展、退改和确认。全程使用正式接口和临时论文。"""
from __future__ import annotations

from conftest import wait_until
from test_platform_ui import ui_page  # noqa: F401


def change(page, task, action, **values):
    if task:
        values.update(id=task["id"], revision=task["revision"])
    return page.evaluate("""body=>Tiling.env.api('papers/demo/tasks',{method:'POST', body})""",
                         dict(action=action, **values))


def test_tasks_ui(ui_page):
    page = ui_page
    row = change(page, None, "create", title="核实定义", url="marglot:paper/demo/main#intro-01")
    row = change(page, row, "claim", assignee="评阅甲")
    row = change(page, row, "progress", progress=85)
    page.evaluate("Tiling.env.openBriefs()")
    pane = page.locator(".briefs-pane")
    dialog = page.locator(".ui-dialog")

    def submit():
        dialog.locator("[type=submit]").click()
        dialog.wait_for(state="detached")

    card = pane.locator("[data-task-id]").filter(has_text="核实定义")
    pane.locator(".br-earlier > summary").click()
    card.get_by_text("85%", exact=False).first.wait_for()
    row = change(page, row, "submit", text="定义已确认", artifacts=["marglot:paper/demo/main#intro-02"])
    page.evaluate("Tiling.env.emit('tasks',{pid:'demo'})")
    card.get_by_role("button", name="打开产物 1").wait_for()
    card.locator("[data-task-action=revise]").click()
    dialog.locator("[name=text]").fill("再看英文定义")
    submit()
    pane.locator('.br-task[data-status=open]').wait_for(state="attached")
    row = page.evaluate("Tiling.env.api('papers/demo/tasks?formal=true')")["tasks"][0]
    row = change(page, row, "claim", assignee="评阅甲")
    change(page, row, "submit", text="英中一致")
    page.evaluate("Tiling.env.emit('tasks',{pid:'demo'})")
    card.locator("[data-task-action=confirm]").click()
    submit()
    pane.locator('.br-task[data-status=done]').wait_for(state="attached")
    if not card.is_visible():
        pane.locator(".br-earlier > summary").click()
    card.locator("summary").click()
    assert "再看英文定义" in card.inner_text()
    assert card.count() == 1
    assert not pane.get_by_text("领取", exact=True).count()
    assert "任务中心" not in page.evaluate("Tiling.apps().map(a=>a.label)")


def test_migrate_tasks_layout(ui_page):
    page = ui_page
    change(page, None, "create", title="上一版的正式任务")
    page.add_init_script("""{
      const state = JSON.parse(localStorage.getItem('paper-review:tiling'));
      state.windows.w2 = {app:'tasks',state:{source:'doc'}};
      state.nextId = 3;
      Object.assign(state.workspaces[1], {tree:{split:'h',ratio:.5,a:{win:'w1'},b:{win:'w2'}},focus:'w2'});
      localStorage.setItem('paper-review:tiling', JSON.stringify(state));
    }""")
    page.reload(wait_until="networkidle")
    page.locator(".br-earlier > summary").click()
    page.get_by_text("上一版的正式任务").wait_for()
    assert page.evaluate("Object.values(Tiling.state.windows).map(w => w.app)") == ["doc", "briefs"]


def test_no_candidate_or_unbound_paper(ui_page):
    p = ui_page
    p.evaluate("""Tiling.env.api('papers/demo/annotations',{method:'POST',
                 body:{doc:'main',para_id:'intro-01',text:'普通批注'}})""")
    seen = []
    p.on("request", lambda req: seen.append(req.url) if "/tasks" in req.url else None)
    p.evaluate("Tiling.env.openBriefs()")
    p.locator(".briefs-pane").wait_for()
    p.wait_for_load_state("networkidle")
    assert seen and all(url.endswith("/demo/tasks?formal=true") for url in seen)
    assert not p.locator(".br-earlier,.br-task").count()
    change(p, None, "create", title="另一篇论文不可见")
    seen.clear()
    p.evaluate("Tiling.env.openBriefs()")
    wait_until(p, "document.querySelector('.briefs-pane')!==null")
    p.wait_for_load_state("networkidle")
    assert not seen
    assert not p.locator(".br-earlier,.br-task").count()


def test_task_linked_to_brief(ui_page, demo_cfg):
    from marglot.briefs import BriefsStore, briefs_dir

    p = ui_page
    store = BriefsStore(briefs_dir(demo_cfg))
    store.set("audit-one", dict(title="核查进展", state="running", summary="更新中"), session="work")
    store.set("audit-two", dict(title="另一简报", state="running", summary="等待结果"), session="another")
    row = change(p, None, "create", title="核实说明", url="marglot:brief/audit-one")
    row = change(p, row, "claim", assignee="甲")
    change(p, row, "submit", text="核实完成")
    p.evaluate("Tiling.env.openBriefs()")
    card = p.locator('.br-card[data-id="audit-one"] .br-task')
    card.get_by_text("核实完成", exact=True).wait_for()
    assert p.locator(".br-task").count() == 1
    p.locator(".br-session").select_option("another")
    card.wait_for(state="detached")
    assert p.locator(".br-task").count() == 0
    p.locator(".br-session").select_option("work")
    card.get_by_text("核实完成", exact=True).wait_for()
    card.locator("[data-task-action=confirm]").click()
    assert p.locator(".ui-dialog").is_visible()
    assert not p.locator(".doc-root:visible").count()
