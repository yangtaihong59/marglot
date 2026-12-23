"""平铺窗口壳（static/DESIGN.md）：纯逻辑核心（dwindle 切分 / 关闭 / 交换 / 方向焦点 / 工作区 /
停靠 / 序列化往返）与快捷键匹配（Mac 的 altKey + event.code、Linux、Ctrl+Shift、输入框例外）在空白页里直接执行 JS；
浏览器端走真实服务：阅读窗口、引用开窗（Shift 浮动）、快捷键、布局记忆与完整的鼠标路径。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import single_doc_layout, wait_until  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

AREA = "{x: 0, y: 0, w: 1600, h: 900}"


def js(page, body: str):
    """在页面里执行一段以 C（WmCore）、K（WmKeys）、area 为前提的代码，返回其结果。"""
    return page.evaluate(f"(() => {{ const C = WmCore, K = WmKeys, area = {AREA}; {body} }})()")


THREE = """
  let s = C.emptyState(), r;
  for (let i = 0; i < 3; i += 1) { r = C.openWindow(s, 'doc', {i}, {area, gap: 10}); s = r.state; }
  const ws = s.workspaces[1];
"""


def test_dwindle_split_and_layout(core):
    out = js(core, THREE + "return {tree: ws.tree, focus: ws.focus, rects: [...C.layout(ws.tree, area, 10).rects]};")
    # 宽窗口先左右切，右半（高 > 宽）再上下切；新窗口获得焦点
    assert out["tree"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"},
                           "b": {"split": "v", "ratio": 0.5, "a": {"win": "w2"}, "b": {"win": "w3"}}}
    assert out["focus"] == "w3"
    rects = dict(out["rects"])
    assert rects["w1"] == {"x": 0, "y": 0, "w": 795, "h": 900}
    assert rects["w3"] == {"x": 805, "y": 455, "w": 795, "h": 445}
    # 方向显式给出时不看长宽比
    tree = js(core, "let s = C.emptyState(); s = C.openWindow(s, 'doc', {}, {area}).state;"
                    "return C.openWindow(s, 'doc', {}, {area, dir: 'v'}).state.workspaces[1].tree.split;")
    assert tree == "v"


def test_close_swap_focus_and_split_toggle(core):
    out = js(core, THREE + """
      const closed = C.removeWindow(ws, 'w2');
      return {
        closed: closed.tree, closedFocus: closed.focus,
        swapped: C.swapWindows(ws, 'w1', 'w3').tree,
        right: C.neighbor(ws, 'w1', 'r', area, 10), down: C.neighbor(ws, 'w2', 'd', area, 10),
        up: C.neighbor(ws, 'w3', 'u', area, 10), left: C.neighbor(ws, 'w3', 'l', area, 10), none: C.neighbor(ws, 'w1', 'l', area, 10),
        toggled: C.toggleSplit(ws, 'w3').tree.b.split,
        ratio: C.setRatio(ws, 'b', 0.99).tree.b.ratio,
      };""")
    assert out["closed"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w3"}}
    assert out["closedFocus"] == "w3"  # 兄弟顶替父结点后，焦点给顶替者
    assert out["swapped"]["a"] == {"win": "w3"} and out["swapped"]["b"]["b"] == {"win": "w1"}
    assert (out["right"], out["down"], out["up"], out["left"], out["none"]) == ("w2", "w3", "w2", "w1", None)
    assert out["toggled"] == "h" and out["ratio"] == 0.9


def test_float_fullscreen_and_dock(core):
    out = js(core, THREE + """
      const fl = C.toggleFloat(ws, 'w3', area, 10);
      const back = C.toggleFloat(fl, 'w3', area, 10);
      const full = C.toggleFullscreen(ws, 'w2');
      return {
        fl: fl.tree, floats: fl.floats.map((f) => f.id), back: C.tiledIds(back.tree),
        full: full.fullscreen, unfull: C.focusWindow(full, 'w1').fullscreen,
        dockL: C.dockWindow(ws, 'w3', 'w1', 'l').tree, swap: C.dockWindow(ws, 'w1', 'w3', 'c').tree.a,
        floated: C.floatWindow(ws, 'w2', {x: 5, y: 6, w: 300, h: 200}).floats,
      };""")
    assert out["fl"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w2"}} and out["floats"] == ["w3"]
    assert sorted(out["back"]) == ["w1", "w2", "w3"]
    assert out["full"] == "w2" and out["unfull"] is None  # 焦点移走即退出全屏
    assert out["dockL"]["a"] == {"split": "h", "ratio": 0.5, "a": {"win": "w3"}, "b": {"win": "w1"}}
    assert out["swap"] == {"win": "w3"}
    assert out["floated"] == [{"id": "w2", "x": 5, "y": 6, "w": 300, "h": 200}]


def test_workspaces_and_serialization(core):
    out = js(core, THREE + """
      let t = C.moveToWorkspace(s, 'w3', 4, area, 10);
      const moved = {active: t.active, ws4: t.workspaces[4].tree, ws1: C.tiledIds(t.workspaces[1].tree), where: C.workspaceOf(t, 'w3')};
      t = C.switchWorkspace(t, 1);
      t = C.closeWindow(t, 'w1');
      const text = C.serialize(t);
      return {moved, active: t.active, windows: Object.keys(t.windows), same: C.serialize(C.deserialize(text)) === text,
              bad: C.deserialize('{oops').workspaces[1].tree, old: C.deserialize('{"version": 0}').version};""")
    assert out["moved"] == {"active": 4, "ws4": {"win": "w3"}, "ws1": ["w1", "w2"], "where": 4}
    assert out["active"] == 1 and out["windows"] == ["w2", "w3"]
    assert out["same"] and out["bad"] is None and out["old"] == 2


def test_move_workspace_reorders_contents(core):
    out = js(core, THREE + """
      let t = C.moveToWorkspace(s, 'w3', 4, area, 10);   // 1: w1 w2，4: w3（当前）
      t = C.moveWorkspace(t, 4, 2);                        // 4 挪到 2，原 2–3 依次后移
      const where = {w1: C.workspaceOf(t, 'w1'), w3: C.workspaceOf(t, 'w3')};
      const back = C.moveWorkspace(t, 2, 4);
      return {where, active: t.active, order: C.workspaceOrder(4, 2), backWhere: C.workspaceOf(back, 'w3'), backActive: back.active};""")
    assert out["where"] == {"w1": 1, "w3": 2} and out["active"] == 2
    assert out["order"] == [1, 4, 2, 3, 5, 6, 7, 8, 9]
    assert out["backWhere"] == 4 and out["backActive"] == 4


def test_keys_mac_linux_and_ctrl_shift(core):
    out = js(core, """
      const ev = (o) => Object.assign({altKey: false, ctrlKey: false, shiftKey: false, metaKey: false}, o);
      return {
        mac: K.match(ev({altKey: true, code: 'KeyH', key: '˙'})),            // Mac：Option+H 的 key 是 ˙
        macShift: K.match(ev({altKey: true, shiftKey: true, code: 'KeyL', key: 'Ò'})),
        linuxWs: K.match(ev({altKey: true, code: 'Digit3', key: '3'})),
        moveWs: K.match(ev({altKey: true, shiftKey: true, code: 'Digit3', key: '#'})),
        enter: K.match(ev({altKey: true, code: 'Enter'})), quit: K.match(ev({altKey: true, code: 'KeyQ', key: 'œ'})),
        cmd: K.match(ev({metaKey: true, code: 'KeyQ'})), cmdAlt: K.match(ev({metaKey: true, altKey: true, code: 'KeyW'})),
        plain: K.match(ev({code: 'KeyH', key: 'h'})), ctrlAlt: K.match(ev({altKey: true, ctrlKey: true, code: 'KeyH'})),
        cs: K.match(ev({ctrlKey: true, shiftKey: true, code: 'KeyF'}), 'ctrl-shift'),
        csSwap: K.match(ev({ctrlKey: true, shiftKey: true, altKey: true, code: 'KeyJ'}), 'ctrl-shift'),
        csAltOnly: K.match(ev({altKey: true, code: 'KeyF'}), 'ctrl-shift'),
        input: K.isEditable(document.getElementById('i')), div: K.isEditable(document.getElementById('d')),
        labels: [K.label('alt', 'MacIntel'), K.label('alt', 'Linux x86_64', {shift: true}), K.label('ctrl-shift', 'Linux', {shift: true})],
      };""")
    assert out["mac"] == {"action": "focus", "arg": "l"}
    assert out["macShift"] == {"action": "swap", "arg": "r"}
    assert out["linuxWs"] == {"action": "workspace", "arg": 3} and out["moveWs"] == {"action": "movetows", "arg": 3}
    assert out["enter"]["action"] == "launcher" and out["quit"]["action"] == "close"
    assert out["cmd"] is None and out["cmdAlt"] is None  # 从不占用 Cmd 组合
    assert out["plain"] is None and out["ctrlAlt"] is None
    assert out["cs"] == {"action": "fullscreen", "arg": None} and out["csSwap"] == {"action": "swap", "arg": "d"}
    assert out["csAltOnly"] is None
    assert out["input"] and not out["div"]
    assert out["labels"] == ["⌥", "Alt+Shift", "Ctrl+Shift+Alt"]



def test_keymap_overrides(core):
    out = js(core, """
      const ev = (o) => Object.assign({altKey: false, ctrlKey: false, shiftKey: false, metaKey: false}, o);
      K.registerApp('KeyJ', '下一条'); K.registerApp('Shift+KeyE', '上一条证据');
      const over = {close: ['Alt+KeyW'], 'app:KeyJ': ['KeyM']};
      return {
        newClose: K.match(ev({altKey: true, code: 'KeyW'}), 'alt', over), oldClose: K.match(ev({altKey: true, code: 'KeyQ'}), 'alt', over),
        appDefault: K.matchApp(ev({code: 'KeyJ'})), appNew: K.matchApp(ev({code: 'KeyM'}), 'alt', over),
        appOld: K.matchApp(ev({code: 'KeyJ'}), 'alt', over), raw: K.matchApp(ev({code: 'KeyG'})), shiftE: K.matchApp(ev({shiftKey: true, code: 'KeyE'})),
        help: K.match(ev({shiftKey: true, code: 'Slash', key: '?'})),
        helpInInput: K.match(ev({shiftKey: true, code: 'Slash', key: '?'}), 'alt', {}, {editable: true}),
        altInInput: K.match(ev({altKey: true, code: 'KeyW'}), 'alt', over, {editable: true}),
        cleared: K.match(ev({altKey: true, code: 'KeyF'}), 'alt', {fullscreen: []}),
        csDefault: K.bindings('close', 'ctrl-shift'),
        chord: K.chordOf(ev({ctrlKey: true, altKey: true, shiftKey: true, code: 'KeyK'})), onlyMod: K.chordOf(ev({code: 'ShiftLeft'})),
        caps: [K.keycaps('Alt+Shift+KeyH', 'MacIntel'), K.keycaps('Shift+Slash'), K.keycaps('Alt+Digit3', 'Linux')],
      };""")
    assert out["newClose"] == {"action": "close", "arg": None} and out["oldClose"] is None
    assert out["appDefault"] == "KeyJ" and out["appNew"] == "KeyJ" and out["appOld"] is None and out["raw"] == "KeyG" and out["shiftE"] == "Shift+KeyE"
    assert out["help"] == {"action": "help", "arg": None} and out["helpInInput"] is None
    assert out["altInInput"] == {"action": "close", "arg": None} and out["cleared"] is None
    assert out["csDefault"] == ["Ctrl+Shift+KeyQ"]
    assert out["chord"] == "Ctrl+Alt+Shift+KeyK" and out["onlyMod"] is None
    assert out["caps"] == [["⌥", "Shift", "H"], ["?"], ["Alt", "3"]]


def test_register_app_multi_defaults_and_app_scope(core):
    out = js(core, """
      const ev = (o) => Object.assign({altKey: false, ctrlKey: false, shiftKey: false, metaKey: false}, o);
      K.registerApp('KeyU', '下一段未读', {keys: ['KeyU', 'ArrowDown']});
      K.registerApp('KeyD', '当前段的对比', {keys: ['KeyD', 'ArrowLeft']});
      document.body.innerHTML = '<div class="cm-editor"><div class="cm-scroller"></div></div>';
      return {
        defs: K.defaults('app:KeyU'),
        docU: K.matchApp(ev({code: 'KeyU'}), 'alt', {}, {app: 'doc'}),
        docDown: K.matchApp(ev({code: 'ArrowDown'}), 'alt', {}, {app: 'doc'}),
        pdfDown: K.matchApp(ev({code: 'ArrowDown'}), 'alt', {}, {app: 'pdf'}),
        notesLeft: K.matchApp(ev({code: 'ArrowLeft'}), 'alt', {}, {app: 'notes'}),
        sameOrder: K.sameBindings(['ArrowDown', 'KeyU'], ['KeyU', 'ArrowDown']),
        canonical: K.bindings('app:KeyU', 'alt', {'app:KeyU': ['ArrowDown', 'KeyU']}),
        unbindU: K.matchApp(ev({code: 'KeyU'}), 'alt', {'app:KeyU': ['ArrowDown']}, {app: 'doc'}),
        cmEditable: K.isEditable(document.querySelector('.cm-scroller')),
      };""")
    assert out["defs"] == ["KeyU", "ArrowDown"]
    assert out["docU"] == "KeyU" and out["docDown"] == "KeyU"
    assert out["pdfDown"] == "ArrowDown" and out["notesLeft"] == "ArrowLeft"
    assert out["sameOrder"] is True and out["canonical"] == ["KeyU", "ArrowDown"]
    assert out["unbindU"] is None and out["cmEditable"] is True



def test_close_workspace_removes_everything(core):
    out = js(core, THREE + """
      let t = C.updateWorkspace(s, 1, (w) => C.toggleFullscreen(C.floatWindow(w, 'w3', {x: 5, y: 6, w: 300, h: 200}), 'w1'));   // 1：平铺 w1 w2 + 浮动 w3，w1 全屏
      t = C.setPaper(t, 1, 'demo');
      t = C.moveToWorkspace(C.openWindow(t, 'doc', {}, {area}).state, 'w4', 2, area, 10);   // 2：w4
      t = C.switchWorkspace(t, 1);
      const before = JSON.stringify(t);
      const closed = C.closeWorkspace(t, 1);
      return {r: closed, unchanged: JSON.stringify(t) === before, empty: C.emptyWorkspace(), windows: Object.keys(closed.windows),
              orphan: Object.keys(closed.windows).filter((id) => C.workspaceOf(closed, id) == null), ws2: closed.workspaces[2]};""")
    assert out["r"]["workspaces"]["1"] == out["empty"] and out["r"]["workspaces"]["1"]["paper"] is None
    assert out["windows"] == ["w4"] and out["orphan"] == [] and out["ws2"]["tree"] == {"win": "w4"}
    assert out["unchanged"] and out["r"]["active"] == 1


# ---------------------------------------------------------------- 浏览器端（真实服务）

def open_shell(browser, live_url, *, single=True, paper="example", **context):
    """single：从只有一个阅读窗口的布局开始（见 conftest.single_doc_layout）；False 为全新用户的默认版面。
    paper：论文编号（rich_url 的论文是 demo）。"""
    ctx = browser.new_context(**{"viewport": {"width": 1600, "height": 960}, **context})
    if single:
        single_doc_layout(ctx, paper)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(live_url + f"?paper={paper}", wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    return ctx, page, errors


def ws_state(page, n=1):
    return page.evaluate(f"Tiling.state.workspaces[{n}]")


def launch(page, label: str, *, keyboard=True):
    if keyboard:
        page.keyboard.press("Alt+Enter")
    else:
        page.click("#launch-btn")
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click(f'#launcher-list li:has-text("{label}")')


def test_doc_windows_keys_and_persistence(browser, rich_url):
    ctx, page, errors = open_shell(browser, rich_url, paper="demo")
    assert page.is_visible(".win[data-id=w1] .row .cells .cell.zh") and page.is_visible(".win[data-id=w1] .badge.sync")
    assert page.locator(".win[data-id=w1] .math .katex").count() > 0, "公式由 KaTeX 排版"
    launch(page, "补充材料")
    launch(page, "扩展结果", keyboard=False)
    page.wait_for_selector(".win[data-id=w3] .row")
    assert ws_state(page)["tree"]["b"]["split"] == "v" and ws_state(page)["focus"] == "w3"

    page.keyboard.press("Alt+KeyH")  # Linux：Alt+h
    assert ws_state(page)["focus"] == "w1"
    # Mac：Option+L 产出特殊字符，只能按 code 认
    page.evaluate("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: '¬', code: 'KeyL', altKey: true, bubbles: true}))")
    assert ws_state(page)["focus"] == "w2"
    page.keyboard.press("Alt+Shift+KeyJ")  # 与下方交换
    assert ws_state(page)["tree"]["b"]["a"] == {"win": "w3"}
    page.keyboard.press("Alt+KeyE")
    assert ws_state(page)["tree"]["b"]["split"] == "h"
    page.keyboard.press("Alt+KeyF")
    assert ws_state(page)["fullscreen"] == "w2" and "fullscreen" in page.get_attribute(".win[data-id=w2]", "class")
    page.keyboard.press("Alt+KeyF")
    page.keyboard.press("Alt+KeyV")
    assert [f["id"] for f in ws_state(page)["floats"]] == ["w2"]

    # 输入框里不拦截普通按键（? 照常输入），mainMod 组合仍归窗口管理器
    page.keyboard.press("Alt+Enter")
    page.keyboard.type("?h")
    assert page.input_value("#launcher-input") == "?h" and not page.locator(".win .help-pane").count()
    page.keyboard.press("Alt+Shift+Digit2")
    assert page.evaluate("Tiling.state.active") == 2 and not page.is_visible("#launcher")
    assert [f["id"] for f in ws_state(page, 2)["floats"]] == ["w2"]
    page.keyboard.press("Alt+Digit1")
    page.keyboard.press("?")  # 输入框之外：打开帮助
    page.wait_for_selector(".win .help-pane")
    assert "⌥" in page.inner_text(".help-pane") or "Alt" in page.inner_text(".help-pane")
    page.keyboard.press("Alt+KeyQ")
    page.wait_for_selector(".win .help-pane", state="detached")

    before = page.evaluate("JSON.stringify(Tiling.state.workspaces)")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    assert page.evaluate("JSON.stringify(Tiling.state.workspaces)") == before, "布局记在 localStorage"
    assert page.evaluate("Tiling.state.windows.w3.state.doc") == "extended"
    assert errors == []
    ctx.close()


def test_default_layout_toc_left_doc_right(browser, live_url):
    """全新用户（没有布局记录）：左边“目录”、右边“阅读”（占大头），焦点在阅读窗口；手机只显示阅读窗口，平板两格左目录、右阅读。"""
    ctx, page, errors = open_shell(browser, live_url, single=False)
    page.wait_for_selector(".win[data-id=w2] .toc a")
    st = ws_state(page)
    assert page.evaluate("Tiling.state.windows.w2.app") == "toc" and page.evaluate("Tiling.state.windows.w1.app") == "doc"
    assert st["tree"] == {"split": "h", "ratio": 0.28, "a": {"win": "w2"}, "b": {"win": "w1"}} and st["focus"] == "w1"
    toc, doc = page.locator(".win[data-id=w2]").bounding_box(), page.locator(".win[data-id=w1]").bounding_box()
    assert toc["x"] + toc["width"] < doc["x"] and 0.25 < toc["width"] / (toc["width"] + doc["width"]) < 0.31
    page.reload(wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    assert ws_state(page)["tree"]["a"] == {"win": "w2"}, "刷新后照布局记录，不再重新摆"
    assert errors == []
    ctx.close()

    touch = {"is_mobile": True, "has_touch": True}
    tablet = {"viewport": {"width": 1180, "height": 820}, "screen": {"width": 1180, "height": 820}, **touch}
    ctx, page, errors = open_shell(browser, live_url, single=False, **tablet)
    page.wait_for_timeout(400)
    toc, doc = page.locator(".win[data-id=w2]").bounding_box(), page.locator(".win[data-id=w1]").bounding_box()
    assert "wm-tablet" in page.get_attribute("body", "class") and toc["x"] + toc["width"] < doc["x"], (toc, doc)
    assert ws_state(page)["focus"] == "w1"
    assert errors == []
    ctx.close()

    phone = {"viewport": {"width": 390, "height": 844}, **touch}
    ctx, page, errors = open_shell(browser, live_url, single=False, **phone)
    page.wait_for_timeout(400)
    assert ws_state(page)["focus"] == "w1" and page.is_visible(".win[data-id=w1] .doc-root")
    assert page.eval_on_selector_all(".ws:not(.off) > .win:not(.behind)", "els => els.map((e) => e.dataset.id)") == ["w1"]
    assert errors == []
    ctx.close()


def test_split_drag_previews_then_saves_once(browser, live_url):
    """拖窗间分隔条：拖动中窗口跟手变宽，但布局状态不变、不写存储；松手才定下比例并保存一次。"""
    ctx, page, errors = open_shell(browser, live_url, single=False)
    page.wait_for_selector(".win[data-id=w2] .toc a")
    page.evaluate("""(() => { window.__saves = 0; const set = Storage.prototype.setItem;
      Storage.prototype.setItem = function (k, v) { if (k === 'paper-review:tiling') window.__saves += 1; return set.call(this, k, v); }; })()""")
    sp = page.locator('.ws:not(.off) > .split[data-path=""]').bounding_box()
    toc0 = page.locator(".win[data-id=w2]").bounding_box()["width"]
    page.mouse.move(sp["x"] + sp["width"] / 2, 500)
    page.mouse.down()
    page.mouse.move(sp["x"] + 200, 500, steps=10)
    page.wait_for_timeout(100)
    assert page.locator(".win[data-id=w2]").bounding_box()["width"] > toc0 + 150
    assert ws_state(page)["tree"]["ratio"] == 0.28 and page.evaluate("window.__saves") == 0
    page.mouse.up()
    ratio = ws_state(page)["tree"]["ratio"]
    assert ratio > 0.36 and page.evaluate("window.__saves") == 1
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:tiling')).workspaces['1'].tree.ratio") == ratio
    assert errors == []
    ctx.close()


def test_compressed_cite_group_tooltip_lists_all(browser, live_url):
    """悬停压缩后的引用组（如 [17–19]）显示组内全部文献，不只是被悬停的那一个。"""
    ctx, page, errors = open_shell(browser, live_url)
    cites = ".win[data-id=w1] .cite[data-cites]"
    info = page.evaluate(f"""() => {{ const all = [...document.querySelectorAll('{cites}')];
      const i = all.findIndex((c) => c.dataset.cites.split(',').length >= 3);
      if (i < 0) return null; all[i].scrollIntoView({{block: 'center'}}); return {{i, n: all[i].dataset.cites.split(',').length}}; }}""")
    assert info, "正文应至少有一个含 3 个以上文献的引用组"
    page.locator(cites).nth(info["i"]).hover()
    page.wait_for_selector("#tooltip:not([hidden])")
    assert page.locator("#tooltip .tt-item").count() == info["n"]
    assert errors == []
    ctx.close()


def test_reference_opens_beside_and_shift_floats(browser, rich_url):
    ctx, page, errors = open_shell(browser, rich_url, paper="demo")
    page.click('.win[data-id=w1] .doc-root a.xref[href^="#L-zh-fig:"] >> nth=0')
    page.wait_for_selector(".win[data-id=w2] .row.flash")
    st = ws_state(page)
    assert st["tree"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w2"}} and st["focus"] == "w2"
    assert page.inner_text(".win[data-id=w2] .win-sub").startswith("→ fig:")
    page.click(".win[data-id=w1] .doc-root a.xref.xdoc >> nth=0", modifiers=["Shift"])
    page.wait_for_selector(".win[data-id=w3] .row")
    st = ws_state(page)
    assert [f["id"] for f in st["floats"]] == ["w3"] and page.evaluate("Tiling.state.windows.w3.state.doc") == "supp"
    assert "floating" in page.get_attribute(".win[data-id=w3]", "class")
    assert errors == []
    ctx.close()


def drag(page, src: str, x: float, y: float):
    page.wait_for_timeout(300)  # 等上一次的开合 / 移动动画结束，再取位置
    box = page.locator(src).bounding_box()
    page.mouse.move(box["x"] + 8, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(x, y, steps=8)


def test_mouse_paths(browser, rich_url):
    ctx, page, errors = open_shell(browser, rich_url, paper="demo")
    # 标题栏“左右切开新开” → 启动器点选；“上下切开新开”
    page.click('.win[data-id=w1] [data-wm="split-h"]')
    page.wait_for_selector('#launcher-input[placeholder="在右侧新开…"]')
    page.click('#launcher-list li:has-text("补充材料")')
    assert ws_state(page)["tree"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w2"}}
    page.click('.win[data-id=w2] [data-wm="split-v"]')
    page.wait_for_selector('#launcher-input[placeholder="在下方新开…"]')
    page.click('#launcher-list li:has-text("扩展结果")')
    page.wait_for_selector(".win[data-id=w3]")
    assert ws_state(page)["tree"]["b"] == {"split": "v", "ratio": 0.5, "a": {"win": "w2"}, "b": {"win": "w3"}}

    # 拖 w3 标题栏到 w1 左半区：停靠预览 → 松手停靠（预览框的位置有过渡动画，等它停下再量）
    t = page.locator(".win[data-id=w1]").bounding_box()
    drag(page, ".win[data-id=w3] .win-title", t["x"] + 40, t["y"] + t["height"] / 2)
    page.wait_for_timeout(250)
    prev = page.locator(".dock-preview").bounding_box()
    assert prev and abs(prev["width"] - t["width"] / 2) < 6 and abs(prev["x"] - t["x"]) < 4
    page.mouse.up()
    assert ws_state(page)["tree"]["a"] == {"split": "h", "ratio": 0.5, "a": {"win": "w3"}, "b": {"win": "w1"}}
    assert not page.locator(".dock-preview").count()

    # 拖到中间：交换（预览为整窗；先等停靠后的移动动画结束再量位置）
    page.wait_for_timeout(300)
    t = page.locator(".win[data-id=w2]").bounding_box()
    drag(page, ".win[data-id=w3] .win-title", t["x"] + t["width"] / 2, t["y"] + t["height"] / 2)
    assert "swap" in page.get_attribute(".dock-preview", "class")
    page.mouse.up()
    assert ws_state(page)["tree"]["b"] == {"win": "w3"}

    # 分隔条拖动与双击
    sp = page.locator('.ws:not(.off) > .split[data-path=""]').bounding_box()
    # 分隔条正好覆盖窗间缝，细线居中于缝
    line = page.evaluate("""() => { const el = document.querySelector('.ws:not(.off) > .split[data-path=""]');
      const r = el.getBoundingClientRect(), a = getComputedStyle(el, '::after');
      return r.left + parseFloat(a.left) - parseFloat(a.width) / 2; }""")
    assert abs(line + 1 - (sp["x"] + sp["width"] / 2)) < 0.6
    page.mouse.move(sp["x"] + sp["width"] / 2, 500)
    page.mouse.down()
    page.mouse.move(1100, 500, steps=5)
    page.mouse.up()
    assert 0.65 < ws_state(page)["tree"]["ratio"] < 0.72
    page.dblclick('.ws:not(.off) > .split[data-path=""]')
    assert ws_state(page)["tree"]["ratio"] == 0.5

    # 右键菜单只保留已有分割的方向切换，不重复切开新窗。
    page.click(".win[data-id=w1] .win-title", button="right")
    items = page.inner_text("#win-menu")
    assert "左右切开" not in items and "上下切开" not in items
    for text in ("浮动", "全屏", "切换分割方向", "移到工作区", "关闭"):
        assert text in items
    page.click('#win-menu [data-wm="togglesplit"]')
    assert ws_state(page)["tree"]["a"]["split"] == "v"
    page.dblclick(".win[data-id=w1] .win-title")  # 双击标题栏全屏
    assert ws_state(page)["fullscreen"] == "w1"
    page.click('.win[data-id=w1] .win-more')
    page.click('#win-menu [data-wm="fullscreen"]')
    assert ws_state(page)["fullscreen"] is None

    # 拖到空处（顶栏空白）→ 浮动；浮动窗拖角缩放、拖标题栏移动
    spacer = page.locator("#wbar .spacer").bounding_box()
    drag(page, ".win[data-id=w2] .win-title", spacer["x"] + 50, spacer["y"] + 10)
    page.mouse.up()
    f = ws_state(page)["floats"]
    assert [x["id"] for x in f] == ["w2"]
    floating = page.locator('.win[data-id=w2].floating')
    assert floating.locator(".win-more").is_visible()
    assert not floating.locator('[data-wm^="split-"]:visible').count()
    page.wait_for_timeout(300)
    se = page.locator('.win[data-id=w2] .win-edge[data-edge="se"]').bounding_box()
    page.mouse.move(se["x"] + 6, se["y"] + 6)
    page.mouse.down()
    page.mouse.move(se["x"] + 66, se["y"] + 46, steps=4)
    page.mouse.up()
    g = ws_state(page)["floats"][0]
    assert abs(g["w"] - f[0]["w"] - 60) < 2 and abs(g["h"] - f[0]["h"] - 40) < 2

    # 拖标题栏到顶栏工作区编号 → 移过去；编号显示窗口数
    d = page.locator('#ws-list [data-ws="5"]').bounding_box()
    drag(page, ".win[data-id=w2] .win-title", d["x"] + 6, d["y"] + 6)
    page.mouse.up()
    assert page.evaluate("Tiling.state.active") == 5 and [x["id"] for x in ws_state(page, 5)["floats"]] == ["w2"]
    assert page.inner_text('#ws-list [data-ws="1"] .ws-count') == "2"
    page.click('#ws-list [data-ws="1"]')
    # 标题栏菜单移到工作区
    page.click('.win[data-id=w3] .win-more')
    page.click('#win-menu [data-wm=movetows][data-arg="7"]')
    assert page.evaluate("Tiling.state.active") == 7 and ws_state(page, 7)["tree"] == {"win": "w3"}
    page.click('.win[data-id=w3] [data-wm="close"]')
    assert "w3" not in page.evaluate("Object.keys(Tiling.state.windows)")
    assert errors == []
    ctx.close()


def test_root_serves_shell(live_url):
    """`/` 是平铺窗口壳：占位符都已填好，只加载壳与插件声明的资源；开发期的 /tiling 入口已删除。"""
    import urllib.error
    import urllib.request

    html = urllib.request.urlopen(live_url + "?paper=example", timeout=30).read().decode()
    assert "static/shell/wm-core.js" in html and "static/shell.css" in html and "static/content.css" in html
    assert "{{" not in html and "katex.min.js" in html and "static/app.js" not in html
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(live_url + "tiling", timeout=30)
    assert err.value.code == 404


def test_customize_keys_and_restore_defaults(browser, live_url):
    """帮助窗口里录入新组合、冲突时从原命令移走、单条与全部恢复默认；改动记在本浏览器。"""
    ctx, page, errors = open_shell(browser, live_url)
    page.keyboard.press("Shift+Slash")
    page.wait_for_selector(".win .help-pane .kedit")
    close_row = '.help-pane dt[data-id="close"]'
    # 给“关闭焦点窗口”加 Alt+W
    page.click(close_row + " .k-add")
    page.wait_for_selector(close_row + " .k-rec")
    page.keyboard.press("Alt+KeyW")
    page.wait_for_selector(close_row + ' .kchip[data-chord="Alt+KeyW"]')
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:keymap')).close") == ["Alt+KeyQ", "Alt+KeyW"]
    assert page.locator('.help-pane .k-reset[data-id="close"]').count() == 1
    # 冲突：把 Alt+Q 录给“浮动开 / 关”，从“关闭焦点窗口”移走
    page.click('.help-pane dt[data-id="float"] .k-add')
    page.keyboard.press("Alt+KeyQ")
    page.wait_for_selector('.help-pane dt[data-id="float"] .kchip[data-chord="Alt+KeyQ"]')
    assert page.locator(close_row + ' .kchip[data-chord="Alt+KeyQ"]').count() == 0
    assert "已从「关闭焦点窗口」移到这里" in page.inner_text("#toast")
    # 录入时 Esc 取消，不改任何东西
    page.click('.help-pane dt[data-id="fullscreen"] .k-add')
    page.keyboard.press("Escape")
    page.wait_for_selector('.help-pane dt[data-id="fullscreen"] .k-add')
    assert "fullscreen" not in page.evaluate("JSON.parse(localStorage.getItem('paper-review:keymap'))")
    # 新组合真的生效：Alt+W 关闭焦点的帮助窗口
    page.keyboard.press("Alt+KeyW")
    wait_until(page, "!document.querySelector('.win .help-pane')")
    # 重新打开：改动还在；单条恢复默认、全部恢复默认
    page.keyboard.press("Shift+Slash")
    page.wait_for_selector(".win .help-pane .kedit")
    page.click('.help-pane .k-reset[data-id="float"]')
    wait_until(page, "!JSON.parse(localStorage.getItem('paper-review:keymap')).float")
    more = page.locator(".win:has(.help-pane) .win-more")
    reset = page.locator("#win-menu button", has_text="全部恢复默认")
    more.click()
    messages = []
    page.once("dialog", lambda dialog: (messages.append(dialog.message), dialog.dismiss()))
    reset.click()
    assert "本浏览器" in messages[0] and "1 个命令" in messages[0]
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:keymap')).close") == ["Alt+KeyW"]
    more.click()
    page.once("dialog", lambda dialog: dialog.accept())
    reset.click()
    wait_until(page, "localStorage.getItem('paper-review:keymap') === '{}'")
    assert page.locator(close_row + ' .kchip[data-chord="Alt+KeyQ"]').count() == 1
    more.click()
    assert not reset.count()
    assert errors == []
    ctx.close()


def test_arrow_defaults_restore_and_identical_override(browser, live_url):
    """阅读窗口四个命令默认带字母与方向键；与新默认相同的已保存覆盖不标已修改；恢复默认后两个键都在。"""
    ctx, page, errors = open_shell(browser, live_url)
    page.evaluate("""localStorage.setItem('paper-review:keymap', JSON.stringify({
      'app:KeyU': ['KeyU', 'ArrowDown'],
      'app:KeyP': ['ArrowUp', 'KeyP'],
      'app:KeyD': ['KeyD', 'ArrowLeft'],
      'app:KeyR': ['KeyR', 'ArrowRight'],
    }))""")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(".win .doc-root > .row")
    page.keyboard.press("Shift+Slash")
    page.wait_for_selector(".win .help-pane .kedit")
    expected = {
        "app:KeyU": ["KeyU", "ArrowDown"],
        "app:KeyP": ["KeyP", "ArrowUp"],
        "app:KeyD": ["KeyD", "ArrowLeft"],
        "app:KeyR": ["KeyR", "ArrowRight"],
        "app:Shift+KeyD": ["Shift+KeyD"],
    }
    for cid, chords in expected.items():
        dt = page.locator(f'.help-pane dt[data-id="{cid}"]')
        assert dt.locator(".kchip").evaluate_all("els => els.map(e => e.dataset.chord)") == chords
        assert "changed" not in (dt.get_attribute("class") or "")
        assert page.locator(f'.help-pane .k-reset[data-id="{cid}"]').count() == 0
    # 没有任何实际修改时，菜单里不出现“全部恢复默认”
    page.locator(".win:has(.help-pane) .win-more").click()
    assert page.locator("#win-menu button", has_text="全部恢复默认").count() == 0
    page.keyboard.press("Escape")
    # 删掉一个方向键后显示已修改，点“恢复默认”两个键一起回来
    page.click('.help-pane .k-del[data-id="app:KeyU"][data-chord="ArrowDown"]')
    wait_until(page, "document.querySelector('.help-pane dt[data-id=\"app:KeyU\"]').classList.contains('changed')")
    assert page.locator('.help-pane dt[data-id="app:KeyU"] .kchip').evaluate_all("els => els.map(e => e.dataset.chord)") == ["KeyU"]
    page.click('.help-pane .k-reset[data-id="app:KeyU"]')
    wait_until(page, "!document.querySelector('.help-pane dt[data-id=\"app:KeyU\"]').classList.contains('changed')")
    assert page.locator('.help-pane dt[data-id="app:KeyU"] .kchip').evaluate_all("els => els.map(e => e.dataset.chord)") == ["KeyU", "ArrowDown"]
    assert errors == []
    ctx.close()


def test_settings_button_floats_launcher_tiles(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url)
    page.click("#settings-btn")
    page.wait_for_selector(".win[data-id=w2] .settings-pane")
    assert [f["id"] for f in ws_state(page)["floats"]] == ["w2"], "按钮打开的设置默认浮动"
    assert errors == []
    ctx.close()
    ctx, page, errors = open_shell(browser, live_url)
    launch(page, "设置")
    page.wait_for_selector(".win .settings-pane")
    st = ws_state(page)
    assert st["floats"] == [] and len(page.evaluate("Object.keys(Tiling.state.windows)")) == 2, "启动器 Enter/点击平铺"
    assert errors == []
    ctx.close()


def test_workspace_close_button_and_undo(browser, rich_url):
    """顶栏编号悬停出 ×：空工作区没有；点 × 关闭整个工作区且不切换、不触发拖动排序；提示里“撤销”恢复。"""
    ctx, page, errors = open_shell(browser, rich_url, paper="demo")
    launch(page, "补充材料")                      # 1：w1 + w2，绑定 demo
    page.keyboard.press("Alt+Shift+Digit2")      # w2 移到 2（跟过去）
    page.keyboard.press("Alt+Digit1")
    dot1, dot2, dot3 = ('#ws-list [data-ws="%d"]' % n for n in (1, 2, 3))
    assert page.locator(f"{dot3} .ws-close").count() == 0, "空工作区不出 ×"
    assert not page.locator(f"{dot2} .ws-close").is_visible(), "不悬停不显示"
    width = page.locator(dot2).bounding_box()["width"]
    page.hover(dot2)
    assert page.locator(f"{dot2} .ws-close").is_visible() and page.locator(dot2).bounding_box()["width"] == width
    assert page.get_attribute(f"{dot2} .ws-close", "aria-label") == "关闭工作区 2"

    # 点 2 的 ×：关掉它的窗口与论文，仍停在工作区 1
    page.click(f"{dot2} .ws-close")
    assert page.evaluate("Tiling.state.active") == 1 and ws_state(page, 2)["paper"] is None
    assert ws_state(page, 2)["tree"] is None and "w2" not in page.evaluate("Object.keys(Tiling.state.windows)")
    assert "已关闭工作区 2（1 个窗口）" in page.inner_text("#toast")
    page.click("#toast button")
    assert ws_state(page, 2)["paper"] == "demo" and ws_state(page, 2)["focus"] == "w2"
    assert page.evaluate("Tiling.state.windows.w2.app") == "doc" and page.evaluate("Tiling.state.active") == 1

    # 当前工作区：留在原地成空工作区，不弹启动器；撤销后窗口重新实例化
    page.hover(dot1)
    page.click(f"{dot1} .ws-close")
    assert page.evaluate("Tiling.state.active") == 1 and ws_state(page)["paper"] is None and ws_state(page)["tree"] is None
    assert page.locator("#launcher").is_hidden() and page.locator(f"{dot1} .ws-close").count() == 0
    page.click("#toast button")
    page.wait_for_selector(".win[data-id=w1] .row")
    assert ws_state(page)["paper"] == "demo" and page.evaluate("Object.keys(Tiling.state.windows).length") == 2

    # 在 × 上按下再拖开不触发排序
    snap = "JSON.stringify(Object.entries(Tiling.state.workspaces).map(([n, w]) => [n, w.paper]))"
    order = page.evaluate(snap)
    page.hover(dot2)
    b = page.locator(f"{dot2} .ws-close").bounding_box()
    page.mouse.move(b["x"] + 6, b["y"] + 6)
    page.mouse.down()
    page.mouse.move(b["x"] - 120, b["y"] + 6, steps=6)
    page.mouse.up()
    assert page.evaluate("document.body.classList.contains('ws-reordering')") is False
    assert page.evaluate(snap) == order
    assert errors == []
    ctx.close()


def test_split_buttons_keyboard_and_narrow_window(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url, reduced_motion="reduce")
    pane = page.locator(".win[data-id=w1]")
    more = pane.locator(".win-more")
    more.focus()
    for action, label, key, prompt in [
        ("split-v", "上下切开新开…", "Space", "在下方新开…"),
        ("split-h", "左右切开新开…", "Enter", "在右侧新开…"),
    ]:
        page.keyboard.press("Shift+Tab")
        button = pane.locator(f'[data-wm="{action}"]')
        assert button.get_attribute("aria-label") == button.get_attribute("title") == label
        assert button.evaluate("b => b.matches(':focus-visible') && getComputedStyle(b).boxShadow !== 'none'")
        page.keyboard.press(key)
        page.wait_for_selector(f'#launcher-input[placeholder="{prompt}"]:focus')
        page.keyboard.press("Escape")
        assert button.evaluate("b => b === document.activeElement")

    # 全屏窗的启动器仍可点击。宽窗默认左右分，新开单例应用也要按指定方向上下分。
    pane.locator(".win-title").dblclick()
    assert ws_state(page)["fullscreen"] == "w1"
    pane.locator('[data-wm="split-v"]').click()
    page.click('#launcher-list li:has-text("帮助")')
    assert ws_state(page)["tree"]["split"] == "v"
    assert ws_state(page)["focus"] == "w2"
    for width in (360, 240):
        pane.evaluate("(w, width) => w.style.width = width + 'px'", width)
        actions = pane.locator(".win-ctl button:visible").evaluate_all("""buttons => buttons.map(b => {
            const r = b.getBoundingClientRect(), head = b.closest('.win-head').getBoundingClientRect();
            const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
            if (r.right > head.right || Math.abs(cy - (head.y + head.height / 2)) > 1 ||
                !b.contains(document.elementFromPoint(cx, cy))) return null;
            return b.dataset.wm;
        })""")
        assert actions == ["split-h", "split-v", "menu", "close"]
    assert pane.locator(".win-tools .seg").is_hidden()
    more.press("Enter")
    assert not page.locator('#win-menu [data-wm^="split-"]').count()
    assert "切换分割方向" in page.inner_text("#win-menu")
    view = page.locator("#win-menu .menu-app .menu-commands select")
    assert view.locator("option").all_text_contents() == ["中", "双", "英"]
    view.select_option(label="英")
    assert page.is_visible("#win-menu") and pane.locator(".view-en").count() == 1
    page.keyboard.press("Escape")
    # 键盘操作非焦点窗，切开的仍然是该窗。
    pane.locator('[data-wm="split-h"]').press("Enter")
    page.click('#launcher-list li:has-text("目录")')
    assert ws_state(page)["tree"]["a"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w3"}}
    assert not errors
    ctx.close()


def test_window_menu_click_without_button_focus(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url)
    more = page.locator(".win-more")
    menu = page.locator("#win-menu")
    more.click()
    # 模拟 Safari：按下另一项时原项失焦（relatedTarget 为 null），按钮本身不获焦。
    assert menu.locator(":focus").count() == 1
    fullscreen = menu.locator('[data-wm="fullscreen"]')
    fullscreen.evaluate("""button => button.addEventListener('mousedown', ev => {
        ev.preventDefault();
        document.activeElement.blur();
    }, {once: true})""")
    fullscreen.click()
    assert ws_state(page)["fullscreen"] == "w1"
    assert menu.is_hidden() and more.evaluate("e => e === document.activeElement")
    assert not errors
    ctx.close()


def test_window_menu_outside_click(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url)
    more = page.locator(".win-more")
    more.click()
    assert page.is_visible("#win-menu")
    page.click("#wbar", position={"x": 2, "y": 2})
    assert page.is_hidden("#win-menu") and more.get_attribute("aria-expanded") == "false"
    assert not errors
    ctx.close()


def test_window_menu_keyboard(browser, live_url):
    ctx, page, errors = open_shell(browser, live_url)
    more = page.locator(".win-more")
    menu = page.locator("#win-menu")
    items = menu.locator("button:enabled, a, select:enabled, input:enabled")
    more.press("Enter")
    assert more.get_attribute("aria-expanded") == "true"
    assert items.first.evaluate("e => e === document.activeElement")
    for key, index in [("ArrowDown", 1), ("ArrowUp", 0), ("ArrowUp", -1), ("ArrowDown", 0)]:
        page.keyboard.press(key)
        assert items.nth(index).evaluate("e => e === document.activeElement")
    page.keyboard.press("Escape")
    assert more.evaluate("e => e === document.activeElement")
    assert more.get_attribute("aria-expanded") == "false"
    more.press("Space")
    page.keyboard.press("Tab")
    assert items.nth(1).evaluate("e => e === document.activeElement")
    more.focus()
    assert menu.is_visible()
    page.locator(".win-ctl [data-wm=close]").focus()
    assert menu.is_hidden()
    more.press("Enter")
    items.last.press("Tab")
    menu.wait_for(state="hidden")
    assert more.get_attribute("aria-expanded") == "false"
    assert not errors
    ctx.close()


APP_NAMES = {
    "doc": "阅读", "toc": "目录", "pdf": "PDF", "notes": "批注列表", "briefs": "简报", "skeleton": "骨架",
    "settings": "设置", "evidence": "证据", "style": "写作倾向", "docs": "文档管理", "help": "帮助",
}


LAUNCHER_NAMES = {**APP_NAMES, "history": "操作历史", "image": "图片审阅",
                  "search": "全局搜索", "video": "视频审阅"}

def test_launcher_and_reader_title(browser, rich_url):
    ctx, page, errors = open_shell(browser, rich_url, paper="demo", reduced_motion="reduce")
    assert page.evaluate("Object.fromEntries(Tiling.apps().map(a => [a.name, a.label]))") == LAUNCHER_NAMES
    assert page.get_attribute("#help-btn", "aria-label") == "帮助"
    page.click("#launch-btn")
    page.wait_for_selector("#launcher-list li")
    labels = page.locator("#launcher-list .li-label").all_text_contents()
    assert set(labels) == (set(LAUNCHER_NAMES.values()) - {"阅读"}) | {"阅读 · 正文", "阅读 · 补充材料", "阅读 · 扩展结果"}
    page.keyboard.press("Escape")
    pane = page.locator(".win[data-id=w1]")
    picker = pane.locator(".doc-picker")
    picker.locator("select").select_option("supp")
    expect(picker.locator(".picker-label")).to_have_text("补充材料")
    assert pane.evaluate("w => Tiling.windowTitle(w)") == "阅读 · 补充材料"
    assert picker.evaluate("p => getComputedStyle(p, '::after').content") == '"▾"'
    for width in (360, 240, 800):
        pane.evaluate("(w, n) => w.style.width = n + 'px'", width)
        assert pane.locator(".win-title").is_visible() == (width == 800)
        assert picker.locator("select").is_visible()
        assert picker.locator(".picker-label").evaluate("e => e.scrollWidth <= e.clientWidth")
        assert pane.locator(".win-ctl button:visible").count() == 4
    pane.locator(".win-more").click()
    assert page.inner_text(".menu-app h3") == "阅读"
    assert not errors
    ctx.close()


def test_menu_sections_across_apps(browser, live_url):
    """同形态窗口共用上节，下节由发起窗口决定。"""
    ctx, page, errors = open_shell(browser, live_url, reduced_motion="reduce")
    menu = page.locator("#win-menu")
    # 没有构建产物时只有应用名。多语言文件选择另见 test_ui_pdf。
    page.route("**/api/papers/example/pdf", lambda route: route.fulfill(json={"files": []}))
    baseline = None
    for app, label in APP_NAMES.items():
        wid = "w1" if app == "doc" else page.evaluate("app => Tiling.open({app, state:{}})", app)
        win = page.locator(f'.win[data-id="{wid}"]')
        assert win.locator(".win-title").inner_text() == label
        assert win.locator(".win-head").get_attribute("aria-label") == label
        if app == "pdf":
            expect(win.locator(".pdf-status")).to_contain_text("还没有构建出的 PDF")
        if app in ("help", "settings", "pdf"):
            assert win.evaluate("w => Tiling.windowTitle(w)") == label
        elif app == "briefs":   # 当前对象是会话筛选
            assert win.evaluate("w => Tiling.windowTitle(w)") == f"{label} · 全部会话"
        else:
            obj = win.locator(".win-current:not(:empty)")
            expect(obj).to_have_text("DEMO" if app in ("notes", "docs", "style") else "正文")
            assert win.evaluate("w => Tiling.windowTitle(w)") == f"{label} · {obj.inner_text()}"
            assert win.evaluate("""w => ['.win-title', '.win-current:not(:empty)'].some(sel =>
                ['::before', '::after'].some(p => getComputedStyle(w.querySelector(sel), p).content === '"·"'))""")
        win.locator(".win-more").click()
        assert menu.locator(":scope > section").evaluate_all("els => els.map(el => el.className)") == ["menu-window", "menu-app"]
        assert menu.locator(".menu-app h3").inner_text() == label
        assert menu.locator(".menu-app").get_attribute("aria-label") == label
        actions = menu.locator(".menu-window button").evaluate_all("bs => bs.map(b => b.dataset.wm)")
        assert actions == ["float", "fullscreen", "togglesplit", *(["movetows"] * 9), "close"]
        upper = menu.locator(".menu-window").inner_text()
        if baseline is None:
            baseline = upper
        assert upper == baseline
        if app == "doc":
            assert not win.locator(".f-btn, .doc-panel").count()
            page.keyboard.press("Escape")
        else:
            menu.locator('[data-wm="close"]').click()
            assert menu.is_hidden()
    assert not errors
    ctx.close()
