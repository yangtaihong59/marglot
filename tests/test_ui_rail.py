"""浏览器端：阅读窗口的批注旁注（doc-rail.js）。宽窗口下卡片在正文右侧、与引文同高、连线两端落在引文与卡片上，
多张卡片不重叠；窄窗口退回段后；设置里切换“批注位置”生效并被记住；旁注里回复（再改）、接受照常。
只用 tests/fixtures/demo-repo 的虚构稿件与临时 state 里的虚构批注。"""

from __future__ import annotations

import shutil
import subprocess

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import DEMO_REPO, serve, single_doc_layout, tbl, wait_until  # noqa: E402

from marglot import config as configmod  # noqa: E402
from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
ROOT = f"{W1} .doc-root"


@pytest.fixture
def demo(demo_cfg, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    ids = {
        "quoted": store.create(para_id="intro-04", lang="zh", quote="稳定的编号", text="引文批注")["id"],
        "a": store.create(para_id="intro-01", text="同段第一条")["id"],
        "b": store.create(para_id="intro-01", lang="zh", quote="并排阅读", text="同段第二条")["id"],
    }
    store.reply(ids["a"], "replied", "已改")
    server, thread, url = serve(app)
    yield url, ids
    server.should_exit = True
    thread.join(timeout=10)


def open_doc(browser, url, width=1600, ctx=None):
    ctx = ctx or browser.new_context(viewport={"width": width, "height": 900})
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector(f"{ROOT} .note")
    return ctx, page, errors


def card_geometry(page, nid: int) -> dict:
    """卡片、所在段正文、引文与连线的位置（视口坐标）。"""
    return page.evaluate("""([root, id]) => {
        const r = document.querySelector(root);
        const card = r.querySelector(`.note[data-id="${id}"]`);
        const row = card.closest('.row');
        const rect = (el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
        const mark = r.querySelector(`mark.qmark[data-note="${id}"]`);
        const path = r.querySelector(`.rail-lines path[data-key="${id}"]:not(.leg)`);
        const leg = r.querySelector(`.rail-lines path.leg[data-key="${id}"]`);
        const pt = (el, len) => { const p = el.getPointAtLength(len); const svg = el.ownerSVGElement.getBoundingClientRect(); return { x: p.x + svg.left, y: p.y + svg.top }; };
        const line = mark && mark.getClientRects()[0];
        return { card: rect(card), cells: rect(row.querySelector('.cells, .heading-cells')),
                 markLine: line && { right: line.right, bottom: line.bottom, top: line.top },
                 start: path && pt(path, 0), end: path && pt(path, path.getTotalLength()),
                 quoteEnd: path && pt(leg || path, 0), strong: !!path && path.classList.contains('strong') };
    }""", [ROOT, nid])


def wait_side(page, on: bool) -> None:
    wait_until(page, f"document.querySelector('{ROOT}').classList.contains('notes-side') === {str(on).lower()}")
    page.wait_for_timeout(120)  # 等一帧排版


def test_side_cards_align_and_connect(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    for view in ("dual", "zh"):
        page.click(f'{W1} .win-tools [data-view="{view}"]')
        wait_side(page, True)
        # 常态下不画满屏灰线（仅悬停 / 激活且两端同屏时才画唯一强调单线）
        page.mouse.move(10, 10)
        wait_until(page, f"document.querySelectorAll('{ROOT} .rail-lines path').length === 0")
        quoted = card_geometry(page, ids["quoted"])
        # 卡片在正文右侧（整行之外），与引文同高
        assert quoted["card"]["left"] > quoted["cells"]["right"] + 20
        assert abs(quoted["card"]["top"] - quoted["markLine"]["top"]) < 2
        # 同段两张卡片不重叠：后一张依次下推
        a, b = card_geometry(page, ids["a"]), card_geometry(page, ids["b"])
        first, second = sorted([a, b], key=lambda g: g["card"]["top"])
        assert second["card"]["top"] >= first["card"]["bottom"] + 8
        # 悬停带引文卡片：绘制唯一强调曲线，起点落引文首行末端，终点落卡片左缘
        page.hover(f'{ROOT} .note[data-id="{ids["quoted"]}"] .note-text')
        wait_until(page, f"document.querySelectorAll('{ROOT} .rail-lines path:not(.leg)').length === 1")
        quoted = card_geometry(page, ids["quoted"])
        assert quoted["strong"]
        assert abs(quoted["quoteEnd"]["x"] - quoted["markLine"]["right"]) < 1.5
        assert abs(quoted["quoteEnd"]["y"] - quoted["markLine"]["bottom"]) < 1.5
        assert abs(quoted["start"]["y"] - quoted["markLine"]["bottom"]) < 1.5
        if view == "zh":
            assert abs(quoted["start"]["x"] - quoted["markLine"]["right"]) < 1.5
        else:
            leg = f'{ROOT} .rail-lines path.leg[data-key="{ids["quoted"]}"]'
            assert page.locator(leg).count() == 1
            assert page.evaluate(f"getComputedStyle(document.querySelector('{leg}')).display !== 'none'")
        assert quoted["card"]["left"] - 8 < quoted["end"]["x"] <= quoted["card"]["left"]
        assert quoted["card"]["top"] < quoted["end"]["y"] < quoted["card"]["bottom"]
        assert not card_geometry(page, ids["a"])["strong"]
        # 悬停无引文卡片：切为唯一强调曲线，起点落在段落右缘外 6 px
        page.hover(f'{ROOT} .note[data-id="{ids["a"]}"] .note-text')
        wait_until(page, f"!!document.querySelector('{ROOT} .rail-lines path.strong[data-key=\"{ids['a']}\"]')")
        assert page.locator(f"{ROOT} .rail-lines path:not(.leg)").count() == 1
        assert page.locator(f'{ROOT} .rail-lines path.leg[data-key="{ids["quoted"]}"]').count() == 0
        a = card_geometry(page, ids["a"])
        assert abs(a["start"]["x"] - (a["cells"]["right"] + 6)) < 1.5
        assert a["cells"]["top"] <= a["start"]["y"] <= a["cells"]["bottom"]
    # 移出卡片后连线消失
    page.mouse.move(10, 10)
    wait_until(page, f"document.querySelectorAll('{ROOT} .rail-lines path').length === 0")
    assert errors == []
    ctx.close()


def test_narrow_window_falls_back_below(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url, width=1100)
    wait_side(page, False)  # 双栏放不下旁注栏
    g = card_geometry(page, ids["quoted"])
    assert g["card"]["top"] >= g["cells"]["bottom"]
    assert not page.is_visible(f"{ROOT} .rail-lines path")
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)   # 单语放得下
    page.set_viewport_size({"width": 760, "height": 900})
    wait_side(page, False)
    assert errors == []
    ctx.close()


def test_setting_switches_and_is_remembered(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    def choose(value):
        page.click("#settings-btn")
        group = page.locator('.settings-pane [data-pref="notesPlace"]')
        button = group.locator(f'[data-v="{value}"]')
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        assert page.evaluate("localStorage.getItem('paper-review:notesPlace')") == f'"{value}"'
        page.click('.win:has(.settings-pane) [data-wm="close"]')

    choose("below")
    wait_side(page, False)
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{ROOT} .note")
    wait_side(page, False)
    g = card_geometry(page, ids["quoted"])
    assert g["card"]["top"] >= g["cells"]["bottom"]
    choose("side")
    wait_side(page, True)
    page.set_viewport_size({"width": 1100, "height": 900})
    wait_side(page, False)
    assert errors == []
    ctx.close()


def test_rail_interactions(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    card = f'{ROOT} .note[data-id="{ids["a"]}"]'
    # 再改：追问框在旁注卡片里打开，发送后卡片回到待处理，仍在旁注栏且不与同段卡片重叠
    page.click(card + " .act-redo")
    page.fill(card + " .followup-form textarea", "旁注里的追问")
    page.keyboard.press("Enter")
    page.wait_for_selector(card + " .note-child")
    page.wait_for_selector(card + " .chip.st-open")
    page.wait_for_timeout(150)
    a, b = card_geometry(page, ids["a"]), card_geometry(page, ids["b"])
    assert a["card"]["left"] > a["cells"]["right"]
    first, second = sorted([a, b], key=lambda g: g["card"]["top"])
    assert second["card"]["top"] >= first["card"]["bottom"] + 8
    # 点选被下推的卡片：它对齐自己的引文，线加强
    pushed = ids["b"] if b["card"]["top"] > a["card"]["top"] else ids["a"]
    page.click(f'{ROOT} .note[data-id="{pushed}"] .note-text')
    page.wait_for_timeout(450)
    g = card_geometry(page, pushed)
    anchor = g["markLine"]["top"] if g["markLine"] else g["cells"]["top"]
    assert abs(g["card"]["top"] - anchor) < 2
    assert g["strong"]
    # 新建批注：编辑框也在旁注栏里
    row = f'{ROOT} > .row[data-pid="intro-04"]'
    page.hover(row + " .row-head")
    page.click(row + " .act-note")
    page.wait_for_selector(row + " .note-editor")
    ed = page.evaluate(f"document.querySelector('{row} .note-editor').getBoundingClientRect().left")
    cells = page.evaluate(f"document.querySelector('{row} .cells').getBoundingClientRect().right")
    assert ed > cells
    page.fill(row + " .note-editor textarea", "旁注里新建")
    page.keyboard.press("Enter")
    wait_until(page, f"document.querySelectorAll('{row} .note').length === 2")
    assert errors == []
    ctx.close()


def test_collapsed_notes_release_rail(demo, browser):
    """全部收起后正文占满（不再预留旁注栏）；单段展开时旁注栏回来；再全部展开恢复。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    narrow = card_geometry(page, ids["quoted"])["cells"]["right"]
    page.click(f"{ROOT} .row-head")  # 焦点给阅读窗口，快捷键才归它
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    wait_side(page, False)
    wide = page.evaluate(f"document.querySelector('{ROOT} .row[data-pid=\"intro-04\"] .cells').getBoundingClientRect().right")
    assert wide > narrow + 100
    page.click(f'{ROOT} > .row[data-pid="intro-04"] .note-count')
    wait_side(page, True)
    page.click(f'{ROOT} > .row[data-pid="intro-04"] .note-count')
    wait_side(page, False)
    page.keyboard.press("n")
    wait_side(page, True)
    assert errors == []
    ctx.close()


def test_history_expands_while_collapsed(demo, browser):
    """全部收起时点“历史批注”，历史卡片照样展开、旁注栏让出；按 n 时历史与单段展开一并复位。"""
    url, _ = demo
    ctx = browser.new_context(viewport={"width": 1600, "height": 900})
    ctx.add_init_script("try { localStorage.setItem('paper-review:noteFilter', JSON.stringify({round: 'all', status: 'open'})); } catch {}")
    ctx, page, errors = open_doc(browser, url, ctx=ctx)
    page.click(f"{ROOT} .row-head")
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    row = f'{ROOT} > .row[data-pid="intro-01"]'
    page.click(row + " .hist-count")
    page.wait_for_selector(row + " .note.hist", state="visible")
    wait_side(page, True)
    # 历史卡片就是普通卡片：同样的回复 / 操作区，按 n 时与其他批注一起复位
    assert page.locator(row + " .note.hist .note-actions").count() >= 1
    page.keyboard.press("n")
    wait_until(page, "!document.body.classList.contains('notes-collapsed')")
    assert page.locator(row + " .note.hist").count() == 0
    page.click(row + " .hist-count")
    page.wait_for_selector(row + " .note.hist", state="visible")
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    assert page.locator(row + " .note.hist").count() == 0
    assert not page.evaluate(f"document.querySelector('{row}').classList.contains('notes-open')")
    assert errors == []
    ctx.close()


def test_composer_layout_and_auto_height(demo, browser):
    """新建批注与追问共用卡片。旁注、窄格和再放宽时，提示和按钮始终在同一行。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)
    row = page.locator(f'{ROOT} > .row[data-pid="intro-01"]')
    for action in ("保存", "发送"):
        if action == "保存":
            row.locator(".row-head").hover()
            row.locator(".act-note").click()
        else:
            row.locator(f'.note[data-id="{ids["a"]}"] .act-redo').click()
        card = row.locator(".composer")
        field = card.locator("textarea")
        bar = card.locator(".composer-bar")
        submit = bar.get_by_role("button", name=f"{action}（Enter）")
        assert submit.get_attribute("title") == f"{action}（Enter）"
        assert submit.is_disabled() and field.evaluate("t => t === document.activeElement")
        assert field.evaluate("t => getComputedStyle(t).boxShadow === 'none' && getComputedStyle(t).borderWidth === '0px'")
        assert bar.locator(".composer-hint").is_visible()
        start = field.bounding_box()["height"]
        field.fill("换行\n" * 6)
        grown = field.bounding_box()["height"]
        field.fill("长文\n" * 80)
        assert start < grown < field.bounding_box()["height"]
        assert field.evaluate("t => t.scrollHeight > t.clientHeight")
        field.fill("草稿")
        assert field.bounding_box()["height"] == start
        for width in (360, 240, 1580):
            page.locator(W1).evaluate("(w, width) => w.style.width = width + 'px'", width)
            wait_side(page, width == 1580)
            assert card.evaluate("""el => {
              const rect = sel => el.querySelector(sel).getBoundingClientRect();
              const hint = rect('.composer-hint'), cancel = rect('.composer-cancel'), submit = rect('[type=submit]');
              const box = el.getBoundingClientRect();
              return el.scrollWidth <= el.clientWidth && box.left <= cancel.left && cancel.right <= submit.left &&
                submit.right <= box.right && submit.bottom <= box.bottom && cancel.top === submit.top &&
                (!hint.width || (hint.top >= submit.top && hint.bottom <= submit.bottom && hint.right <= cancel.left));
            }""")
            assert field.input_value() == "草稿"
        field.press("Escape")
        assert card.count() == 0
    assert errors == []
    ctx.close()


def test_composer_ime_and_retry(demo, browser):
    """输入法确认不提交，⌘+Enter 发送。请求期间防连发，失败后原文和请求 ID 都保留。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    note = page.locator(f'{ROOT} .note[data-id="{ids["a"]}"]')
    note.locator(".act-redo").click()
    field = note.locator(".composer textarea")
    field.fill("第一行")
    field.press("Shift+Enter")
    page.keyboard.insert_text("第二行")
    pending = []
    route = "**/annotations/*/followup"
    page.route(route, lambda r: pending.append(r))
    for ime in ({"isComposing": True}, {"keyCode": 229}):
        field.dispatch_event("keydown", {"key": "Enter", "code": "Enter", **ime})
    assert note.locator("[type=submit]").is_enabled()
    with page.expect_request(route):
        field.press("Meta+Enter")
    field.press("Enter")
    assert len(pending) == 1 and note.locator(".composer button:enabled").count() == 0
    pending[0].fulfill(status=400, json={"detail": "发送失败"})
    note.locator("[type=submit]:enabled").wait_for()
    assert field.input_value() == "第一行\n第二行"
    with page.expect_request(route):
        note.get_by_role("button", name="发送（Enter）").click()
    assert pending[0].request.post_data_json == pending[1].request.post_data_json
    pending[1].continue_()
    note.locator(".note-child").wait_for()
    assert errors == []
    ctx.close()


@pytest.fixture
def long_demo(tmp_path):
    """含长双语段落与 6 条以上批注的 demo 副本：前几条占满栏高，最后一条引文在段首附近，另有一条引文在段尾。"""
    repo = tmp_path / "demo-repo"
    shutil.copytree(DEMO_REPO, repo)
    zh_intro = repo / "2026-demo-paper/manuscript-ieee/zh/sections/intro.tex"
    en_intro = repo / "2026-demo-paper/manuscript-ieee/sections/intro.tex"
    zh_intro.write_text(
        "%%¶ intro-00\n"
        "\\section{引言}\n"
        "%%¶ intro-01\n"
        "卡尔曼指出估计与控制互为对偶，此后学习式策略通过把感知证据直接映射为动作重塑了控制。"
        "然而，学习并未同样重塑滤波：模型驱动的滤波器仍依据假设模型推断噪声再更新估计，其可靠性取决于所设模型族，模型失配时常需重选模型或重调参数。"
        "本文把卡尔曼滤波器当作被控对象，仿照足式机器人运动控制提出可解释的滤波器控制框架 Example："
        "小型循环策略的传感器是无量纲新息统计量，执行器是对解析卡尔曼滤波器的有界调节，被控对象是滤波器的误差动力学；"
        "噪声机制如同足式机器人脚下的地形，是策略看不到、只能从感知中推断的隐状态。"
        "策略经滤波器反传训练，主损失只需状态参考值，不用强化学习，把推断摊销到训练中；运行时只需名义噪声协方差，不需噪声族模型与在线推断。"
        "Example 用一套参数覆盖 15 个训练噪声族，其中 14 族胜过 54 个对照配置中事后逐族挑出的最好者；"
        "三种规模在 480 MHz 微控制器上的每步耗时依次短于 20 种默认变分贝叶斯递推中的 19、17、3 种。"
        "泛化上，从四状态线性模型到 40 维非线性系统，Example 在噪声机制多样的场景中多数胜过调参或事后挑出的最好对照；"
        "训练族外，它与逐测试条件最好者整体相当。可解释性上，对量测野值学到的单步权重比传统鲁棒加权更接近贝叶斯参考；"
        "证据不足以区分量测偏置与估计扰动时，策略倾向哪一种解释随训练数据分布而变。\n"
        "%%¶ intro-04\n"
        "每一段都带一个稳定的编号。\n",
        encoding="utf-8",
    )
    en_intro.write_text(
        "%%¶ intro-00 zh=654ca6dd\n"
        "\\section{Introduction}\n"
        "%%¶ intro-01 zh=d225ac1c\n"
        "Kalman established the duality between estimation and control, and learned policies later reshaped control by mapping sensory evidence directly to actions. "
        "Yet learning has not reshaped filtering in the same way: model-driven filters still infer noise from assumed models before updating estimates, and their reliability hinges on the chosen model family. "
        "We treat the Kalman filter as a controlled plant and propose Example, an interpretable filter-control framework inspired by legged locomotion: "
        "a small recurrent policy senses dimensionless innovation statistics and applies bounded actuation to an analytic Kalman filter whose error dynamics form the plant. "
        "Noise regimes act like unseen terrain inferred only through perception. "
        "Trained by backpropagating through the filter using only state references without reinforcement learning, the policy amortizes inference into training and needs only nominal covariances at runtime. "
        "A single parameter set covers 15 training noise families, outperforming the best per-family hindsight baseline on 14 of them across 54 configurations. "
        "Across linear and forty-dimensional nonlinear systems, the learned policy matches or exceeds tuned baselines, and its single-step outlier weights closely track the Bayesian reference at the end of the paragraph.\n"
        "%%¶ intro-04 zh=491c22a3\n"
        "Each paragraph carries a stable identifier.\n",
        encoding="utf-8",
    )
    for args in (
        ["init", "-q"], ["add", "-A"],
        ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "demo"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        f'repo = "{repo}"\n[[papers]]\nid = "demo"\nname = "示例论文"\ndir = "2026-demo-paper"\nmanuscript = "manuscript-ieee"\n',
        encoding="utf-8",
    )
    app = create_app(configmod.load(cfg_path), "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    # 上一轮 1 条已完结历史批注 + 1 条已提交待处理批注（用于测试历史批注展开与键盘 j/k 跳转）
    hist = store.create(para_id="intro-01", lang="zh", quote="卡尔曼指出估计与控制互为对偶", text="第一轮历史批注")["id"]
    store.reply(hist, "replied", "第一轮已改完并接受")
    store.accept(hist)
    submitted_open = store.create(para_id="intro-01", lang="zh", quote="480 MHz 微控制器", text="已提交待处理批注")["id"]
    store.submit_round(commit="HEAD")
    # 本轮 5 条批注（共 6 条可见），覆盖长回复、英文引文、段尾引文、以及排在栏底但引文在段首附近的最后一条
    long_reply = "已按意见精简并核对全部数值细节。" * 14
    n1 = store.create(para_id="intro-01", lang="zh", quote="小型循环策略的传感器是无量纲新息统计量", text="说明传感器输入量纲")["id"]
    store.reply(n1, "replied", long_reply)
    n2 = store.create(para_id="intro-01", lang="en", quote="dimensionless innovation statistics", text="Check phrasing of innovation statistics")["id"]
    store.reply(n2, "replied", "已润色英文措辞")
    n3 = store.create(para_id="intro-01", lang="zh", quote="策略倾向哪一种解释随训练数据分布而变", text="段尾最后一句的措辞再收紧一下")["id"]
    n4 = store.create(para_id="intro-01", lang="en", quote="model-driven filters still infer noise", text="English quote near top of paragraph")["id"]
    last_zh = store.create(para_id="intro-01", lang="zh", quote="模型驱动的滤波器仍依据假设模型推断噪声再更新估计", text="栏底卡片但引文在第二行")["id"]
    ids = {"hist": hist, "open": submitted_open, "n1": n1, "n2": n2, "tail": n3, "last_en": n4, "last_zh": last_zh}
    server, thread, url = serve(app)
    yield url, ids
    server.should_exit = True
    thread.join(timeout=10)


def rail_state(page, pid: str, nid: int) -> dict:
    return page.evaluate("""([root, pid, id]) => {
        const row = document.querySelector(`${root} > .row[data-pid="${pid}"]`);
        const cells = row.querySelector(':scope > .cells').getBoundingClientRect();
        const box = row.querySelector(':scope > .notes');
        const br = box.getBoundingClientRect();
        const card = box.querySelector(`.note[data-id="${id}"]`);
        const cr = card && card.getBoundingClientRect();
        const marks = [...row.querySelectorAll(`mark.qmark[data-note="${id}"]`)];
        const mark = marks.find((m) => m.getClientRects().length);
        const mr = mark && mark.getClientRects()[0];
        return {
            cellsH: cells.height, boxH: br.height,
            scrollTop: box.scrollTop, scrollHeight: box.scrollHeight, clientHeight: box.clientHeight,
            boxTop: br.top, boxBottom: br.bottom,
            cardTop: cr && cr.top, cardBottom: cr && cr.bottom,
            markTop: mr && mr.top,
        };
    }""", [ROOT, pid, nid])


def wait_scroll_settled(page, pid: str) -> None:
    """等主文档定位和连续旁注排布停稳。"""
    prev = -1
    stable = 0
    for _ in range(30):
        cur = page.evaluate(f"document.querySelector('{ROOT} > .row[data-pid=\"{pid}\"] > .notes').getBoundingClientRect().top")
        if abs(cur - prev) < 0.5:
            stable += 1
            if stable >= 3:
                return
        else:
            stable = 0
            prev = cur
        page.wait_for_timeout(50)


def assert_continuous_frames(page, count: int) -> None:
    """每张卡片均有外框空间、互不遮挡且文档内可达；连线至多保留 1 条强调单线，绝不出现多线束。"""
    result = page.locator(ROOT).evaluate("""root => {
        const s = root.parentElement, origin = s.getBoundingClientRect().top - s.scrollTop;
        const cards = [...root.querySelectorAll(':scope > .row > .notes > .note-frame')].filter(c => c.offsetHeight);
        let end = origin;
        const failures = [];
        for (const c of cards) {
            const b = c.parentElement, box = b.getBoundingClientRect(), r = c.getBoundingClientRect();
            const key = c.dataset.id || 'editor';
            if (r.top < end + 3 || r.top < box.top + 3 || r.bottom > box.bottom - 3 ||
                r.bottom > origin + s.scrollHeight - 3 || b.scrollHeight !== b.clientHeight ||
                getComputedStyle(b).overflowY !== 'visible') failures.push(key);
            end = r.bottom + 5;
        }
        const paths = [...root.querySelectorAll('.rail-lines path:not(.leg)')];
        if (paths.length > 1 || paths.some(p => !p.classList.contains('strong'))) failures.push('rail-lines');
        return {count: cards.length, failures};
    }""")
    assert result == {"count": count, "failures": []}


def test_long_para_continuous_rail_aligns_on_focus(long_demo, browser):
    """长段多批注：旁注延伸超过段高，只有文档滚动；中/双/英三视图下点高亮、点卡片、键盘 j 与批注列表跳转均对齐引文并完整可见。"""
    url, ids = long_demo
    ctx, page, errors = open_doc(browser, url, width=1600)
    # 逐视图验证：中、双、英
    for view, target_id in (("zh", ids["last_zh"]), ("dual", ids["last_zh"]), ("en", ids["last_en"])):
        page.click(f'{W1} .win-tools [data-view="{view}"]')
        wait_side(page, True)
        # 点击空白清除焦点：无焦点时按锚点顺排
        heading_lang = "en" if view == "en" else "zh"
        page.click(f'{ROOT} > .row[data-pid="intro-00"] h2.{heading_lang}')
        wait_scroll_settled(page, "intro-01")
        st0 = rail_state(page, "intro-01", target_id)
        assert st0["boxH"] > st0["cellsH"]
        assert st0["scrollHeight"] == st0["clientHeight"]
        assert st0["scrollTop"] == 0
        # 点最后一条的高亮：卡片顶边靠近引文顶边（<= 24 px）且卡片在栏内完整可见
        page.click(f'{ROOT} > .row[data-pid="intro-01"] mark.qmark[data-note="{target_id}"]')
        wait_scroll_settled(page, "intro-01")
        st1 = rail_state(page, "intro-01", target_id)
        assert st1["cellsH"] == st0["cellsH"]
        assert st1["scrollTop"] == 0
        assert_continuous_frames(page, 6)
        assert abs(st1["cardTop"] - st1["markTop"]) <= 24
        assert st1["cardTop"] >= st1["boxTop"] - 1 and st1["cardBottom"] <= st1["boxBottom"] + 1
    # 段尾引文卡片可以伸到下段旁边，外框完整且仍然对齐
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)
    page.click(f'{ROOT} > .row[data-pid="intro-01"] mark.qmark[data-note="{ids["tail"]}"]')
    wait_scroll_settled(page, "intro-01")
    st_tail = rail_state(page, "intro-01", ids["tail"])
    assert abs(st_tail["cardTop"] - st_tail["markTop"]) <= 2
    assert st_tail["cardTop"] >= st_tail["boxTop"] - 1 and st_tail["cardBottom"] <= st_tail["boxBottom"] + 1
    # 键盘 j 跳转到待确认批注、Shift+J 跳转到已提交待处理批注：均在栏内完整对齐引文
    page.click(f'{ROOT} > .row[data-pid="intro-00"] h2.zh')
    wait_scroll_settled(page, "intro-01")
    page.keyboard.press("j")
    wait_scroll_settled(page, "intro-01")
    st_j = rail_state(page, "intro-01", ids["n1"])
    assert abs(st_j["cardTop"] - st_j["markTop"]) <= 24
    assert st_j["cardTop"] >= st_j["boxTop"] - 1 and st_j["cardBottom"] <= st_j["boxBottom"] + 1
    page.keyboard.press("Shift+KeyJ")
    wait_scroll_settled(page, "intro-01")
    st_open = rail_state(page, "intro-01", ids["open"])
    assert abs(st_open["cardTop"] - st_open["markTop"]) <= 24
    assert st_open["cardTop"] >= st_open["boxTop"] - 1 and st_open["cardBottom"] <= st_open["boxBottom"] + 1
    # 从批注列表跳转过来（宽屏并排保持旁注栏开启）
    page.set_viewport_size({"width": 1920, "height": 900})
    page.keyboard.press("Alt+Enter")
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click('#launcher-list li:has(.li-label:text-is("批注列表"))')
    page.wait_for_selector(f'.notes-pane .nl-item[data-id="{ids["last_zh"]}"]')
    wait_side(page, True)
    page.click(f'.notes-pane .nl-item[data-id="{ids["last_zh"]}"]')
    wait_scroll_settled(page, "intro-01")
    st_nl = rail_state(page, "intro-01", ids["last_zh"])
    assert abs(st_nl["cardTop"] - st_nl["markTop"]) <= 24
    assert st_nl["cardTop"] >= st_nl["boxTop"] - 1 and st_nl["cardBottom"] <= st_nl["boxBottom"] + 1
    assert errors == []
    ctx.close()


def test_rail_editing_reply_history_and_reduced_motion(long_demo, browser):
    """编辑表单不被焦点对齐滚走；展开回复、展开历史批注均在栏内工作且不撑高段；reducedMotion 下立即滚动。"""
    url, ids = long_demo
    ctx = browser.new_context(viewport={"width": 1600, "height": 900}, reduced_motion="reduce")
    ctx, page, errors = open_doc(browser, url, ctx=ctx)
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)
    row_sel = f'{ROOT} > .row[data-pid="intro-01"]'
    # reducedMotion：点最后一条高亮后无需等待动画即完成对齐
    page.click(f'{row_sel} mark.qmark[data-note="{ids["last_zh"]}"]')
    st_rm = rail_state(page, "intro-01", ids["last_zh"])
    assert abs(st_rm["cardTop"] - st_rm["markTop"]) <= 24
    assert st_rm["cardTop"] >= st_rm["boxTop"] - 1 and st_rm["cardBottom"] <= st_rm["boxBottom"] + 1
    # 展开回复和历史：旁注自然长高，不改变正文段高
    page.click(f'{row_sel} mark.qmark[data-note="{ids["n1"]}"]')
    reply_more = page.locator(f'{row_sel} .note[data-id="{ids["n1"]}"] .reply-more')
    assert reply_more.inner_text() == "展开回复"
    reply_more.click()
    assert reply_more.inner_text() == "收起回复"
    assert rail_state(page, "intro-01", ids["n1"])["cellsH"] == st_rm["cellsH"]
    assert_continuous_frames(page, 6)
    page.click(f"{row_sel} .hist-count")
    page.wait_for_selector(f'{row_sel} .note.hist[data-id="{ids["hist"]}"]')
    # 历史卡先插入 DOM，下一帧统一排布（未悬停不画常态线）。
    wait_scroll_settled(page, "intro-01")
    st_hist = rail_state(page, "intro-01", ids["hist"])
    assert st_hist["cellsH"] == st_rm["cellsH"]
    assert_continuous_frames(page, 7)
    # 打开写批注表单并输入内容：再点同段高亮，编辑中的表单不能被滚走
    page.hover(f"{row_sel} .row-head")
    page.click(f"{row_sel} .act-note")
    page.wait_for_selector(f"{row_sel} .note-editor textarea")
    page.fill(f"{row_sel} .note-editor textarea", "正在输入中的草稿内容")
    page.wait_for_timeout(100)
    before_ed = page.evaluate("""([root]) => {
        const box = document.querySelector(`${root} > .row[data-pid="intro-01"] > .notes`);
        const ed = box.querySelector('.note-editor').getBoundingClientRect();
        const br = box.getBoundingClientRect();
        return { scrollTop: box.scrollTop, inBox: ed.top >= br.top - 1 && ed.bottom <= br.bottom + 1 };
    }""", [ROOT])
    assert before_ed["inBox"]
    page.click(f'{row_sel} mark.qmark[data-note="{ids["open"]}"]')
    page.wait_for_timeout(150)
    after_ed = page.evaluate("""([root]) => {
        const box = document.querySelector(`${root} > .row[data-pid="intro-01"] > .notes`);
        const ed = box.querySelector('.note-editor').getBoundingClientRect();
        const br = box.getBoundingClientRect();
        return { scrollTop: box.scrollTop, inBox: ed.top >= br.top - 1 && ed.bottom <= br.bottom + 1 };
    }""", [ROOT])
    assert after_ed["inBox"] and abs(after_ed["scrollTop"] - before_ed["scrollTop"]) < 2
    assert page.input_value(f"{row_sel} .note-editor textarea") == "正在输入中的草稿内容"
    assert_continuous_frames(page, 8)
    assert errors == []
    ctx.close()


def test_short_reply_rail(demo_cfg, tmp_path, browser):
    """短段旁注的头尾、操作和长回复预览均应完整可见。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    nid = store.create(para_id="intro-04", lang="zh", quote="三个条件", text="这里的三个条件指的是什么？",
                       shas={"zh": "old"})["id"]
    store.reply(nid, "replied", "已核实，三个条件分别是样本独立、编号稳定、结果可复查。" * 50, "示例论文写作")
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url)
        wait_side(page, True)
        card = page.locator(f'{ROOT} .note[data-id="{nid}"]')
        card.locator(".note-text").click()
        wait_scroll_settled(page, "intro-04")
        assert card.locator(".note-body").evaluate("b => b.scrollHeight <= b.clientHeight + 1")
        assert card.locator(".reply-preview").evaluate("""p =>
            p.clientHeight <= 2 * parseFloat(getComputedStyle(p).lineHeight) + 1
        """)
        for label in ("展开回复", "收起回复"):
            assert card.evaluate("""c => {
                const b = c.parentElement.getBoundingClientRect(), r = c.getBoundingClientRect();
                return r.top >= b.top + 2 && r.bottom <= b.bottom - 2;
            }""")
            toggle = card.locator(".reply-more")
            assert toggle.inner_text() == label
            toggle.click()
            if label == "展开回复":
                assert card.locator(".note-body").evaluate("b => b.scrollHeight > b.clientHeight")
        assert not errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_short_rail_frame_across_modes(demo_cfg, tmp_path, browser):
    """同段多卡，读写切换后都显示整个外框，长引文与光标各自滚动。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    pid = "intro-04"
    text = "长内容，分行输入。\n" * 60 + "末尾"
    first = store.create(para_id=pid, text="第一条")["id"]
    store.reply(first, "replied", text)
    second = store.create(para_id=pid, lang="zh", quote="引文" * 200, text=text)["id"]
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url)
        wait_side(page, True)
        row = page.locator(f'{ROOT} > .row[data-pid="{pid}"]')
        note = row.locator(f'.note[data-id="{second}"]')
        reply = row.locator(f'.note[data-id="{first}"]')

        def assert_frame(card):
            wait_scroll_settled(page, pid)
            assert_continuous_frames(page, 3 if row.locator(".note-editor:not([data-note-id])").count() else 2)
            assert card.evaluate("""c => {
                const r = c.getBoundingClientRect(), b = c.parentElement.getBoundingClientRect();
                const controls = c.querySelectorAll('.note-meta,.ed-head,.note-actions,textarea,.composer-bar,button');
                return c.parentElement.scrollHeight === c.parentElement.clientHeight &&
                    r.top >= b.top + 3 && r.bottom <= b.bottom - 3 &&
                    c.scrollHeight <= c.clientHeight + 1 && [...controls].every(el => {
                        if (!el.offsetHeight || el.closest('.note-body')) return true;
                        const x = el.getBoundingClientRect();
                        return x.top >= r.top && x.bottom <= r.bottom && x.left >= r.left && x.right <= r.right;
                    });
            }""")

        assert note.get_attribute("data-source") == "doc"
        assert note.get_attribute("data-mode") == "read"
        note.locator(".when").click()
        assert_frame(note)
        assert note.locator(".note-body").evaluate("b => b.scrollHeight > b.clientHeight")
        for mode in ("编辑", "新建", "再改"):
            if mode == "编辑":
                note.locator(".act-edit").click()
            elif mode == "新建":
                row.locator(".row-head").hover()
                row.locator(".act-note").click()
            else:
                reply.locator(".act-redo").click()
            frame = row.locator(".note-frame:has(.composer)")
            field = frame.locator("textarea")
            expected = {"编辑": "edit", "新建": "new", "再改": "reply"}[mode]
            assert field.evaluate("el => el.closest('form.review-card').dataset.mode") == expected
            if mode == "编辑":
                assert_frame(frame)
                assert frame.locator(".note-body").evaluate("b => b.scrollHeight > b.clientHeight && b.clientHeight > 0")
                assert field.evaluate("t => t.selectionEnd === t.value.length && t.scrollTop > 0")
            field.fill("短")
            assert_frame(frame)
            if mode == "新建":
                # 从视口底部输入，外框增高后按钮仍可点击。
                frame.evaluate("""c => {
                    const s = c.closest('.doc-root').parentElement;
                    s.scrollTop += c.getBoundingClientRect().bottom - s.getBoundingClientRect().bottom + 6;
                }""")
            field.fill(text)
            field.press("End")
            page.keyboard.insert_text("继续输入")
            assert_frame(frame)
            assert field.evaluate("""t => t === document.activeElement && t.selectionEnd === t.value.length &&
                t.scrollHeight > t.clientHeight &&
                t.scrollTop + t.clientHeight >= t.scrollHeight - parseFloat(getComputedStyle(t).paddingBottom) - 1""")
            assert frame.locator("[type=submit]").evaluate("""b => {
                const r = b.getBoundingClientRect();
                return b.contains(document.elementFromPoint(r.left + r.width / 2, r.bottom - 4));
            }""")
            assert frame.evaluate("c => getComputedStyle(c).boxShadow !== 'none'")
            field.press("Control+Home")
            page.wait_for_function(
                "t => t.selectionStart === 0 && t.scrollTop <= parseFloat(getComputedStyle(t).paddingTop) + 1",
                arg=field.element_handle(), timeout=3000,
            )
            field.press("Escape")
            assert not frame.count()
            if mode != "新建":
                assert_frame(note if mode == "编辑" else reply)
        assert not errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_continuous_frames_across_paragraphs(demo_cfg, tmp_path, browser):
    """跨段让位时，正文不跳动，焦点前后的每张卡都可通过文档滚到。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    for i in range(6):
        store.create(para_id="intro-01", text=f"前一段的第 {i + 1} 条批注")
    nid = store.create(para_id="intro-02", lang="zh", quote="更新规则", text="说明公式")["id"]
    for i in range(2):
        store.create(para_id="intro-04", text=f"后一段的第 {i + 1} 条批注")
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url)
        wait_side(page, True)
        root = page.locator(ROOT)
        assert_continuous_frames(page, 9)
        mark = root.locator(f'mark.qmark[data-note="{nid}"]').first
        mark.evaluate("m => m.scrollIntoView({block:'center', behavior:'instant'})")
        initial = mark.bounding_box()["y"]
        body_gap = root.evaluate("""r => {
            const first = r.querySelector('[data-pid="intro-01"]');
            const last = r.querySelector('[data-pid="intro-04"]');
            return last.offsetTop - first.offsetTop;
        }""")
        before_scroll = root.evaluate("r => r.parentElement.scrollTop")
        mark.click()
        wait_scroll_settled(page, "intro-02")
        assert root.evaluate("r => r.parentElement.scrollTop") > before_scroll
        assert abs(mark.bounding_box()["y"] - initial) < 2
        assert abs(card_geometry(page, nid)["card"]["top"] - initial) < 2
        assert_continuous_frames(page, 9)
        root.locator(f'.note[data-id="{nid}"] .act-edit').click()
        editor = root.locator(".note-editor")
        field = editor.locator("textarea")
        following = root.locator('.row[data-pid="intro-04"] .note').first
        before = following.bounding_box()["y"]
        field.fill("补充推导过程。\n" * 30)
        wait_scroll_settled(page, "intro-02")
        assert abs(mark.bounding_box()["y"] - initial) < 2
        assert abs(editor.bounding_box()["y"] - initial) < 2
        assert following.bounding_box()["y"] > before + 50
        assert root.evaluate("""r => r.querySelector('[data-pid="intro-04"]').offsetTop -
            r.querySelector('[data-pid="intro-01"]').offsetTop""") == body_gap
        assert_continuous_frames(page, 9)
        field.press("Escape")
        wait_scroll_settled(page, "intro-02")
        assert_continuous_frames(page, 9)
        for end in ("first", "last"):
            assert root.evaluate("""(r, end) => {
                const s = r.parentElement;
                s.scrollTop = end === 'first' ? 0 : s.scrollHeight;
                const cards = r.querySelectorAll(':scope > .row > .notes > .note-frame');
                const c = cards[end === 'first' ? 0 : cards.length - 1].getBoundingClientRect();
                const view = s.getBoundingClientRect();
                return c.top >= view.top + 2 && c.bottom <= view.bottom - 2;
            }""", end)
        assert not errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_note_card_registry_and_draft(demo, browser):
    """重复来源不覆盖，禁用来源不挂载，未声明的动作与已注销的处理函数不会被执行。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    try:
        assert page.evaluate("""() => {
          const { register, get } = NoteCards;
          const disabled = register('example', {owner:'not-installed', actions:[]});
          const kit = register('example', {actions:['followup']});
          let duplicate = false, unknown = false, calls = 0;
          try { register('example', {actions:[]}); } catch { duplicate = true; }
          try { kit.bind({close(){}}); } catch { unknown = true; }
          const root = document.createElement('div');
          root.innerHTML = kit.frame({id:'55', head:'', body:'', footer:kit.button('followup')});
          const run = kit.bind({followup(){ calls++; }});
          const btn = root.querySelector('button');
          run(btn, {id:'other'});
          run(btn, {id:'55'});
          kit.unregister();
          run(btn, {id:'55'});
          return disabled === null && duplicate && unknown && !get('example') && calls === 1;
        }""")
        note = page.locator(f'{ROOT} .note[data-id="{ids["a"]}"]')
        note.locator('[data-note-action=followup]').click()
        field = note.locator(".followup-form textarea")
        field.fill("保留输入中的追问")
        page.evaluate("Tiling.env.review('demo').refreshNotes()")
        assert field.input_value() == "保留输入中的追问"
        assert field.evaluate("t => t === document.activeElement")
        field.press("Escape")
        assert not note.locator("form").count()
        assert not errors
    finally:
        ctx.close()


def test_dense_rail_collapse_single_line_and_bidirectional_links(demo_cfg, tmp_path, browser):
    """密集长引文 + 已完结 + 跨段挤压：常态无竖线束、卡片默认瘦身/点选展开、.note-loc 屏外方向角标与跳回、.row.linked 与 .notes-far 反查。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    long_quote = "这是一段很长的引文测试内容，用来验证未激活卡片折叠为两行、激活后展开。" * 6
    long_body = "第一行批注意见，需要仔细核对上下文推导。\n" * 24 + "末尾意见"
    # intro-01 放 1 条长内容普通卡、1 条已完结卡（含未采纳子追问）与 5 条普通卡，将后续段的卡片挤偏超半屏
    long_id = store.create(para_id="intro-01", lang="zh", quote=long_quote, text=long_body)["id"]
    closed_id = store.create(para_id="intro-01", lang="zh", quote="并排阅读", text="已完成的第一条修改意见\n第二行详细说明")["id"]
    store.reply(closed_id, "replied", "已修改并核对")
    child_id = store.create(para_id="intro-01", text="再追问一句细节", parent_id=closed_id)["id"]
    store.reply(child_id, "replied", "保留原句说明", declined=True)
    store.accept(closed_id)
    tail_ids = [
        store.create(para_id="intro-01", text=f"挤压卡片 #{i + 1}：说明这一段与后续公式之间的衔接关系。\n补充说明行")["id"]
        for i in range(6)
    ]
    p2_id = store.create(para_id="intro-02", lang="zh", quote="更新规则", text="检查更新规则的符号定义")["id"]
    p4_id = store.create(para_id="intro-04", lang="zh", quote="稳定的编号", text="核对段落稳定编号描述")["id"]
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url, width=1600)
        wait_side(page, True)
        page.mouse.move(10, 10)
        wait_until(page, f"document.querySelectorAll('{ROOT} .rail-lines path').length === 0")

        # 1. 常态下无满屏灰线束；普通长卡与已完结卡均处于瘦身态
        assert page.locator(f"{ROOT} .rail-lines path").count() == 0
        long_card = page.locator(f'{ROOT} .note[data-id="{long_id}"]')
        closed_card = page.locator(f'{ROOT} .note[data-id="{closed_id}"]')
        assert long_card.locator(".note-body").evaluate("el => getComputedStyle(el).overflowY === 'hidden'")
        collapsed_h = long_card.bounding_box()["height"]
        assert closed_card.locator("blockquote").evaluate("el => getComputedStyle(el).display === 'none'")
        assert closed_card.locator(".note-child .tagchip").is_visible()
        assert closed_card.locator(".act-reopen").is_visible()
        closed_h = closed_card.bounding_box()["height"]

        # 2. 卡片头 .note-loc 显示段号（旁注可见，段后隐藏）
        assert long_card.locator(".note-loc").is_visible()
        assert long_card.locator(".note-loc").inner_text().strip() == "intro-01"
        assert page.locator(f'{ROOT} .note[data-id="{p2_id}"] .note-loc').inner_text().strip() == "intro-02"

        # 3. 悬停同屏卡片：标出 .row.linked、画出唯一强调单线、且不展开抖动卡片高度
        closed_card.locator(".note-text").first.hover()
        wait_until(page, f"document.querySelector('{ROOT} > .row[data-pid=\"intro-01\"]').classList.contains('linked')")
        assert page.locator(f"{ROOT} .rail-lines path:not(.leg)").count() == 1
        assert abs(closed_card.bounding_box()["height"] - closed_h) < 1
        assert page.evaluate(f"getComputedStyle(document.querySelector('{ROOT} > .row[data-pid=\"intro-01\"]')).boxShadow !== 'none'")

        # 4. 点击长卡激活：解除限行并恢复 .note-body 滚动；点击已完结卡可展开，.act-reopen 始终可点击
        long_card.locator(".note-text").click()
        wait_scroll_settled(page, "intro-01")
        assert long_card.evaluate("c => c.classList.contains('active')")
        assert long_card.locator(".note-body").evaluate("el => getComputedStyle(el).overflowY === 'auto' && el.scrollHeight > el.clientHeight")
        assert long_card.bounding_box()["height"] > collapsed_h + 60
        # 清除激活，测已完结卡 .act-reopen 可直接点击
        page.click(f'{ROOT} > .row[data-pid="intro-00"] h2.zh')
        wait_scroll_settled(page, "intro-01")
        closed_card.locator(".act-reopen").click()
        page.wait_for_selector(f'{ROOT} .note[data-id="{closed_id}"] .act-accept')
        page.click(f'{ROOT} .note[data-id="{closed_id}"] .act-accept')
        page.wait_for_selector(f'{ROOT} .note[data-id="{closed_id}"].st-closed')

        # 5. intro-02 与 intro-04 被挤偏超半屏：段头 .notes-far 展示 .note-count，点击直接拉回对齐
        page.evaluate(f"document.querySelector('{ROOT}').parentElement.scrollTop = 0")
        page.wait_for_timeout(120)
        row_p2 = page.locator(f'{ROOT} > .row[data-pid="intro-02"]')
        wait_until(page, f"document.querySelector('{ROOT} > .row[data-pid=\"intro-02\"]').classList.contains('notes-far')")
        assert row_p2.locator(".note-count").is_visible()
        row_p2.locator(".note-count").click()
        wait_scroll_settled(page, "intro-02")
        assert page.locator(f'{ROOT} .note[data-id="{p2_id}"].active').count() == 1
        g_p2 = card_geometry(page, p2_id)
        assert abs(g_p2["card"]["top"] - g_p2["markLine"]["top"]) <= 4
        wait_until(page, f"!document.querySelector('{ROOT} > .row[data-pid=\"intro-02\"]').classList.contains('notes-far')")

        # 6. 滚到下方使 intro-01 原段出视口上方：挤在下方的 intro-01 卡片 .note-loc 显示 data-dir="up"，且不画跨屏长竖线
        page.click(f'{ROOT} > .row[data-pid="intro-00"] h2.zh')
        wait_scroll_settled(page, "intro-01")
        last_p1 = page.locator(f'{ROOT} .note[data-id="{tail_ids[-1]}"]')
        last_p1.evaluate("""c => {
            const s = c.closest('.doc-root').parentElement;
            const r = c.getBoundingClientRect();
            const sr = s.getBoundingClientRect();
            s.scrollTop += (r.top - sr.top) - 120;
        }""")
        wait_until(page, f"document.querySelector('{ROOT} .note[data-id=\"{tail_ids[-1]}\"] .note-loc').dataset.dir === 'up'")
        last_p1.locator(".note-text").hover()
        page.wait_for_timeout(120)
        assert page.locator(f"{ROOT} .rail-lines path").count() == 0, "锚点在屏外时不得绘制跨屏长竖线"

        # 7. 点击 .note-loc 跳回原段并对齐，方向角标清除且同屏强调单线恢复
        last_p1.locator(".note-loc").click()
        wait_scroll_settled(page, "intro-01")
        wait_until(page, f"!document.querySelector('{ROOT} .note[data-id=\"{tail_ids[-1]}\"] .note-loc').dataset.dir")
        assert page.locator(f'{ROOT} .note[data-id="{tail_ids[-1]}"].active').count() == 1
        assert page.locator(f"{ROOT} .rail-lines path.strong:not(.leg)").count() == 1

        # 8. 退回段后模式时 .note-loc 自动隐藏
        page.set_viewport_size({"width": 1100, "height": 900})
        wait_side(page, False)
        assert not page.locator(f'{ROOT} .note[data-id="{p4_id}"] .note-loc').is_visible()
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_explicit_row_pivot_and_wheel_no_jump(demo_cfg, tmp_path, browser):
    """显式点击正文段就近对齐该段旁注；自由滚轮滚动后旁注坐标纹丝不动、绝不跳卡。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    for i in range(6):
        store.create(para_id="intro-01", text=f"首段批注 #{i + 1}")
    p2_id = store.create(para_id="intro-02", lang="zh", quote="更新规则", text="第二段批注")["id"]
    store.create(para_id="intro-04", text="第四段批注")
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url, width=1600)
        wait_side(page, True)
        # 初始状态 intro-02 的卡片被 intro-01 挤偏很远
        g0 = card_geometry(page, p2_id)
        assert g0["card"]["top"] - g0["markLine"]["top"] > 100

        # 显式点击 intro-02 正文（非高亮、非旁注）：intro-02 卡片自动就近对齐到 intro-02
        p2_row = page.locator(f'{ROOT} > .row[data-pid="intro-02"]')
        p2_row.locator(".cell.en .content").click()
        wait_scroll_settled(page, "intro-02")
        g1 = card_geometry(page, p2_id)
        assert abs(g1["card"]["top"] - g1["markLine"]["top"]) <= 2

        # 记录所有旁注箱体与卡片的排布样式后，用真实鼠标滚轮上下滚动，旁注绝不重排跳卡
        snap_before = page.evaluate(f"""() => [...document.querySelectorAll('{ROOT} > .row > .notes')].map(b => [
            b.parentElement.dataset.pid, b.style.getPropertyValue('--rail-top'),
            [...b.children].map(c => c.style.getPropertyValue('--rail-gap-before'))
        ])""")
        body_box = page.locator(f"{W1} .win-body").bounding_box()
        page.mouse.move(body_box["x"] + body_box["width"] / 2, body_box["y"] + body_box["height"] / 2)
        page.mouse.wheel(0, 320)
        page.wait_for_timeout(200)
        page.mouse.wheel(0, -180)
        page.wait_for_timeout(200)
        snap_after = page.evaluate(f"""() => [...document.querySelectorAll('{ROOT} > .row > .notes')].map(b => [
            b.parentElement.dataset.pid, b.style.getPropertyValue('--rail-top'),
            [...b.children].map(c => c.style.getPropertyValue('--rail-gap-before'))
        ])""")
        assert snap_after == snap_before
        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_combined_rail_and_read_focus_integration(demo_cfg, tmp_path, browser):
    """旁注 + 阅读焦点联合验收：i/Shift+i 跳到读后改动焦点段并展开差异、就近对齐旁注、悬停/点选 .row.read-focus.linked
    无旧 -5px 0 阴影、.rail-lines 层叠顺序不压盖 .notes 卡片、左缘琥珀胶囊与右上角常显 .row-actions 均可点。"""
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    closed_id = store.create(para_id="intro-01", lang="zh", quote="并排阅读", text="已完结紧凑卡")["id"]
    store.reply(closed_id, "replied", "已核对修订")
    store.accept(closed_id)
    focus_note_id = store.create(
        para_id="intro-01",
        lang="zh",
        quote="并排阅读",
        text="第一行批注正文。\n第二行补充说明。\n第三行详细核对。\n第四行上下文说明。\n第五行额外细节。",
    )["id"]
    for i in range(4):
        store.create(para_id="intro-01", text=f"首段附加批注 #{i + 1}")
    p2_id = store.create(para_id="intro-02", lang="zh", quote="更新规则", text="检查迭代更新规则")["id"]
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_doc(browser, url, width=1600)
        wait_side(page, True)

        # 先把 intro-01 与 intro-02 标为已读，再改稿制造两处读后有改动（.is-stale）
        for pid in ("intro-01", "intro-02"):
            page.locator(f'{ROOT} > .row[data-pid="{pid}"] .act-read').click(force=True)
            wait_until(page, f"document.querySelector('{ROOT} > .row[data-pid=\"{pid}\"]').classList.contains('is-read')")

        tex = demo_cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
        tex.write_text(
            tex.read_text(encoding="utf-8")
            .replace("并排阅读", "逐段并排阅读")
            .replace("更新规则为", "迭代更新规则为"),
            encoding="utf-8",
        )
        page.reload(wait_until="networkidle")
        wait_side(page, True)
        page.wait_for_selector("#stale-next:not([hidden])")

        row1 = f'{ROOT} > .row[data-pid="intro-01"]'
        row2 = f'{ROOT} > .row[data-pid="intro-02"]'

        # 1. 按 i 跳到首处读后有改动段（intro-01）并展开读后差异；不悬停时右上角操作栏常显可点、左缘为琥珀圆头胶囊
        page.mouse.move(10, 10)
        page.keyboard.press("i")
        wait_until(page, f"document.querySelector('{row1}').classList.contains('read-focus')")
        wait_until(page, f"document.querySelector('{row1}').classList.contains('view-diff')")
        wait_until(page, f"parseFloat(getComputedStyle(document.querySelector('{row1} > .row-head .row-actions')).opacity) >= 0.8")

        stale_state = page.evaluate(f"""() => {{
            const row = document.querySelector('{row1}');
            const head = row.querySelector(':scope > .row-head');
            const actions = head.querySelector('.row-actions');
            const btn = actions.querySelector('.act-read');
            const br = btn.getBoundingClientRect();
            const hit = document.elementFromPoint(br.left + br.width / 2, br.top + br.height / 2);
            const bar = getComputedStyle(row, '::before');
            const surf = getComputedStyle(row, '::after');
            return {{
                cls: row.className,
                barBg: bar.backgroundColor,
                barRadius: parseFloat(bar.borderRadius),
                surfRadius: parseFloat(surf.borderRadius),
                surfZ: surf.zIndex,
                actionsOpacity: parseFloat(getComputedStyle(actions).opacity),
                btnHit: !!(hit && hit.closest('.act-read')),
                dotContent: getComputedStyle(head, '::before').content,
            }};
        }}""")
        assert "read-focus" in stale_state["cls"] and "is-stale" in stale_state["cls"], stale_state
        assert stale_state["barRadius"] >= 99 and stale_state["surfRadius"] >= 10, stale_state
        assert stale_state["surfZ"] == "-1" and stale_state["dotContent"] == "none", stale_state
        assert stale_state["actionsOpacity"] >= 0.8 and stale_state["btnHit"], stale_state

        # 2. 按 i 跳到 intro-02，再按 Shift+i 回到 intro-01：验证键盘跳段（含 Shift+KeyI）同步更新 rowPivot 并对齐该段旁注
        page.keyboard.press("i")
        wait_until(page, f"document.querySelector('{row2}').classList.contains('read-focus')")
        wait_scroll_settled(page, "intro-02")
        g_p2 = card_geometry(page, p2_id)
        anchor_p2 = g_p2["markLine"]["top"] if g_p2["markLine"] else g_p2["cells"]["top"] + 4
        assert abs(g_p2["card"]["top"] - anchor_p2) <= 4, g_p2

        page.keyboard.press("Shift+I")
        wait_until(page, f"document.querySelector('{row1}').classList.contains('read-focus')")
        wait_scroll_settled(page, "intro-01")
        g_p1 = card_geometry(page, closed_id)
        anchor_p1 = g_p1["markLine"]["top"] if g_p1["markLine"] else g_p1["cells"]["top"] + 4
        assert abs(g_p1["card"]["top"] - anchor_p1) <= 4, g_p1

        # 3. 悬停并点选焦点段上的密集旁注卡：验证 .row.read-focus.linked 无旧 -5px 0 阴影、层叠顺序 .notes > .rail-lines > ::after
        card = page.locator(f'{ROOT} .note[data-id="{focus_note_id}"]')
        card.locator(".note-text").hover()
        wait_until(page, f"document.querySelector('{row1}').classList.contains('linked')")
        assert page.locator(f"{ROOT} .rail-lines path:not(.leg)").count() == 1

        card.locator(".note-text").click()
        wait_scroll_settled(page, "intro-01")
        assert card.evaluate("c => c.classList.contains('active')")

        stack = page.evaluate("""([rootSel, rowSel, nid]) => {
            const root = document.querySelector(rootSel);
            const row = document.querySelector(rowSel);
            const cardEl = root.querySelector(`.note[data-id="${nid}"]`);
            const svg = root.querySelector(':scope > .rail-lines');
            const cr = cardEl.getBoundingClientRect();
            const rr = root.getBoundingClientRect();
            const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            rect.setAttribute('x', String(cr.left - rr.left));
            rect.setAttribute('y', String(cr.top - rr.top));
            rect.setAttribute('width', String(cr.width));
            rect.setAttribute('height', String(cr.height));
            rect.style.pointerEvents = 'all';
            svg.style.pointerEvents = 'auto';
            svg.appendChild(rect);
            const hitCard = document.elementFromPoint(cr.left + cr.width / 2, cr.top + cr.height / 2);
            rect.remove();
            svg.style.pointerEvents = '';
            return {
                rowShadow: getComputedStyle(row).boxShadow,
                rowIsolation: getComputedStyle(row).isolation,
                rootIsolation: getComputedStyle(root).isolation,
                hitInsideNotes: !!(hitCard && hitCard.closest('.notes')),
                hitTag: hitCard ? hitCard.tagName : null,
            };
        }""", [ROOT, row1, focus_note_id])
        assert "-5px" not in stack["rowShadow"] and "8px" in stack["rowShadow"], stack
        assert stack["rootIsolation"] == "isolate" and stack["rowIsolation"] == "auto", stack
        assert stack["hitInsideNotes"] is True, f".rail-lines 不得压盖 .read-focus 段的 .notes 卡片: {stack}"

        # 4. 不悬停正文直接点击右上角“重新标为已读”，切回已读焦点态（.read-focus.is-read）
        page.mouse.move(10, 10)
        page.locator(f"{row1} .act-read").click()
        wait_until(page, f"document.querySelector('{row1}').classList.contains('is-read')")
        read_bar_bg = page.evaluate(f"getComputedStyle(document.querySelector('{row1}'), '::before').backgroundColor")
        assert read_bar_bg != stale_state["barBg"]

        assert errors == []
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
