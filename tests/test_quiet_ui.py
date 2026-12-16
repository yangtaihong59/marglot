"""默认启动器排序、历史与跨请求搜索，使用隔离的虚构稿件。"""
from __future__ import annotations

from conftest import wait_until
from test_platform_ui import ui_page  # noqa: F401


def test_launcher_priority(ui_page):
    p = ui_page
    p.evaluate("""Tiling.app('late-example', {
      label:'第三方',launchItems:()=>[{label:'自定义乙',run(){}},{label:'自定义甲',run(){}}]
    })""")
    for width, button in [(1300, "#launch-btn"), (390, "#m-launch")]:
        p.set_viewport_size(dict(width=width, height=844))
        p.locator(button).click()
        p.locator("#launcher-list li").first.wait_for()
        entries = p.locator("#launcher-list .li-label")
        labels = entries.all_text_contents()
        assert labels[-3:] == ["自定义乙", "自定义甲", "操作历史"]
        assert not any(item in {"通知中心", "任务中心", "开发者工具"} for item in labels)
        p.locator("#launcher-input").fill("操作历史")
        assert entries.all_text_contents() == ["操作历史"]
        p.keyboard.press("Escape")
        p.locator("#launcher").wait_for(state="hidden")
        assert p.locator("#inbox-btn").is_visible()


def test_identical_progress_only(ui_page):
    p = ui_page
    p.evaluate("""async () => {
      const post = body => Tiling.env.api('papers/demo/tasks', {method:'POST',body});
      for (let i=0;i<2;i++) {
        let row=await post({action:'create',title:'同名任务'});
        row=await post({action:'claim',id:row.id,revision:row.revision,assignee:'甲'});
        for (const [progress,text] of [[10,'准备'],[10,'准备'],[10,'不同'],[20,'不同']])
          row=await post({action:'progress',id:row.id,revision:row.revision,progress,text});
      }
      Tiling.open({app:'history',state:{}});
    }""")
    pane = p.locator(".history-pane")
    folded = pane.locator("summary").filter(has_text="查看此前相同进度（1）")
    folded.first.wait_for()
    assert folded.count() == 2
    assert pane.locator("[data-history-id]").count() == 10
    folded.first.click()
    wait_until(p, "document.querySelectorAll('.history-pane [data-history-id]').length===11")
    folded.last.click()
    wait_until(p, "document.querySelectorAll('.history-pane [data-history-id]').length===12")


def test_active_search_wins(ui_page):
    p = ui_page
    p.evaluate("""() => {
      const request = window.fetch;
      window.builds=0;
      window.fetch = async (url,opts) => {
        if (String(url).includes('/search/rebuild')) {
          window.builds++;
          await new Promise(r=>window.resumeBuild=r);
        }
        if (String(url).includes('q=stale')) {
          window.first=opts.signal;
          await new Promise(r=>window.resumeSearch=r);
        }
        return request(url,opts);
      };
    }""")
    p.keyboard.press("Control+k")
    box = p.locator(".search-dialog")
    box.get_by_role("button", name="建立本地索引").click()
    box.locator("progress").wait_for()
    p.keyboard.press("Escape")
    box.wait_for(state="detached")
    p.keyboard.press("Control+k")
    box.locator("progress").wait_for()
    q = box.locator('[role=combobox]')
    q.fill("并排阅读")
    p.evaluate("resumeBuild()")
    box.locator("[role=option]").first.wait_for()
    assert p.evaluate("builds") == 1
    q.fill("stale")
    wait_until(p, "!!window.resumeSearch")
    q.fill("不存在的查询")
    box.get_by_text("无匹配结果", exact=True).wait_for()
    assert p.evaluate("first.aborted")
    p.evaluate("resumeSearch()")
    q.fill("并排阅读")
    box.locator("[role=option]").first.wait_for()
    assert box.locator(".ui-error").count() == 0


def test_build_retry_and_ime(ui_page):
    p = ui_page
    p.evaluate("""() => {
      const request = window.fetch;
      window.queries = [];
      let fail = true;
      window.fetch = async (url,opts) => {
        if (String(url).includes('/search/rebuild') && fail) {
          fail=false;
          return new Response(JSON.stringify({detail:'构建失败，请重试'}),{status:500});
        }
        if (String(url).includes('/search?')) queries.push(String(url));
        return request(url,opts);
      };
    }""")
    p.keyboard.press("Control+k")
    box = p.locator(".search-dialog")
    box.get_by_role("button", name="建立本地索引").click()
    box.get_by_text("构建失败，请重试").first.wait_for()
    box.get_by_role("button", name="重试").click()
    box.locator("[role=option]").first.wait_for()
    field = box.locator("[role=combobox]")
    field.evaluate("""el => {
      window.queries=[];
      el.dispatchEvent(new CompositionEvent('compositionstart'));
      el.value='bing';
      el.dispatchEvent(new InputEvent('input',{isComposing:true}));
    }""")
    p.wait_for_timeout(250)
    assert p.evaluate("queries.length") == 0
    field.evaluate("""el => {
      el.value='并排阅读';
      el.dispatchEvent(new CompositionEvent('compositionend'));
      el.dispatchEvent(new InputEvent('input'));
    }""")
    box.locator("[role=option]").first.wait_for()
    assert p.evaluate("queries.length") == 1
    field.fill("没有匹配的输入")
    box.get_by_text("无匹配结果", exact=True).wait_for()
    assert not box.locator("[role=option]").count()


def test_reopen_search_in_same_frame(ui_page):
    p = ui_page
    p.keyboard.press("Control+k")
    p.locator(".search-dialog[open]").wait_for()
    p.evaluate("""() => {
      const input = document.querySelector('.search-dialog [role=combobox]');
      input.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
      input.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true,cancelable:true}));
    }""")
    p.locator(".search-dialog[open] [role=combobox]").wait_for()


def test_search_respects_modal_and_ime(ui_page):
    p = ui_page
    p.evaluate("""() => {
      const ev = new KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true,isComposing:true});
      document.body.dispatchEvent(ev);
    }""")
    assert not p.locator(".search-dialog").count()
    p.evaluate("""() => {
      const {ui} = Tiling.env;
      const input = ui.input({label:'继续输入'});
      ui.dialog({title:'核对',children:[input],initialFocus:input});
    }""")
    p.keyboard.press("Control+k")
    assert p.get_by_label("继续输入").is_visible()
    assert not p.locator(".search-dialog").count()
