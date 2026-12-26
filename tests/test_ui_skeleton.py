# SPDX-License-Identifier: MPL-2.0

"""浏览器端：应用“骨架”的两个视图、问题标记、盲读对照和旧页签偏好映射。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402
from conftest import serve, single_doc_layout, wait_until  # noqa: E402
from test_ui_shell import launch, open_shell  # noqa: E402
from marglot.cli import main  # noqa: E402
from marglot.ext.skeleton import blind_file, skeleton as sk, story  # noqa: E402
from marglot.server import create_app  # noqa: E402

APP = ".skel-app"
PARA = "front-03"  # 示例摘要前的段落，带逐句骨架
FILTER = ".win-tools .skel-filter"
BLIND_FIXTURE = Path(__file__).with_name("fixtures") / "skeleton-blind.json"


def open_skeleton(browser, skeleton_url, prefs: dict | None = None):
    """打开示例稿件正文后在旁边开“骨架”（跟随的阅读窗口仍是 w1）；prefs 为先写入 localStorage 的偏好（键不带前缀）。"""
    ctx, page, errors = open_shell(browser, skeleton_url, paper="demo")
    for key, value in (prefs or {}).items():
        page.evaluate("([k, v]) => localStorage.setItem('paper-review:' + k, v)", [key, value])
    launch(page, "骨架")
    page.wait_for_selector(".win-tools .skel-tabs")
    return ctx, page, errors


@pytest.fixture
def skeleton_url(demo_cfg, tmp_path):
    """带前置段、嵌套节、逐句骨架和单个检查问题的虚构稿件。"""
    paper = demo_cfg.paper("demo")
    doc = paper.doc()
    (doc.lang_dir("zh") / "sections" / "intro.tex").write_text(
        "%%¶ front-03\n记录测试样本。随后校验两次读数。\n"
        "\\section{准备}\\label{sec:setup}\n"
        "%%¶ prep-01\n把空容器放在桌面。\n"
        "\\subsection{编号}\\label{sec:labels}\n"
        "%%¶ prep-02\n给容器贴上虚构样本编号。\n"
        "\\section{记录}\\label{sec:record}\n"
        "%%¶ rec-01\n先记下容器编号。再记录两次读数。\n",
        encoding="utf-8",
    )
    skeleton = yaml.safe_load(sk.extract(sk.parse_doc(doc), doc.id, sentences=True))
    skeleton["thesis"] = "为样本测量保存可复核的记录。"
    sections = {section["ref"]: section for section in skeleton["sections"]}
    for section in sections.values():
        section.update(question="本节准备什么？", answer="为下一步记录准备材料。")
        for para in section["paras"]:
            para.update(role="方法", claim=f"记录步骤 {para['id']}。")
            for index, sentence in enumerate(para.get("sentences", [])):
                sentence.update(role="主张" if not index else "解释", gist=sentence["hint"])
                if index:
                    sentence["rel"] = "展开"
    front = next(para for para in sections["front"]["paras"] if para["id"] == PARA)
    front["claim"] = "给每份样本分配编号，分别记录两次测量读数，再将编号与读数一同写入登记表，方便复核。"
    sections["sec:record"]["paras"][0]["sentences"][1].pop("rel")
    sk.skeleton_path(doc, "skeleton.yaml").write_text(yaml.safe_dump(skeleton, allow_unicode=True), encoding="utf-8")
    (paper.manuscript / "supplementary.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nSample records.\n\\end{document}\n", encoding="utf-8"
    )
    server, thread, url = serve(create_app(demo_cfg, paper.id, tmp_path / "state"))
    try:
        yield url
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def blind_demo(demo_cfg, tmp_path, browser, request):
    """临时 demo 稿件、骨架和批注库，通过实际 API 读取虚构盲读文件。"""
    report = json.loads(BLIND_FIXTURE.read_text())
    paper = demo_cfg.paper("demo")
    doc = paper.doc()
    (doc.lang_dir("zh") / "sections" / "intro.tex").write_text(
        "\\section{测量}\\label{sec:measure}\n"
        "%%¶ blind-01\n首次测量是核对的基准。\n"
        "%%¶ blind-02\n复测采用同一设置。\n"
        "%%¶ blind-03\n先取得复测值。然后与基准比较。\n"
        "%%¶ blind-04\n最后保留原始记录。\n",
        encoding="utf-8",
    )
    skeleton = yaml.safe_load(sk.extract(sk.parse_doc(doc), doc.id, only="sec:measure", sentences=True))
    skeleton["thesis"] = report["thesis"]["skeleton"]
    section = skeleton["sections"][0]
    section.update({key: report["sections"][0][key] for key in ("takes", "gives", "question", "answer")})
    for para, reading in zip(section["paras"], report["paras"], strict=True):
        assert para["id"] == reading["id"]
        para.update(role="方法", claim=reading["claim"])
        for i, sent in enumerate(para["sentences"]):
            sent.update(role="主张" if not i else "解释", gist=sent["hint"])
            if i:
                sent["rel"] = "展开"
    section["paras"][0].update(reader={"next": "作者预期的疑问"}, focus="先确定参照", stop_when="知道比较基准")
    if getattr(request, "param", False):
        skeleton.update(frame={"F": "统一测量"}, questions={"Q1": {"q": "怎样复测", "a": "同一设置"}, "Q2": "怎样比较"},
                        parts=["F", "Q1", "Q2"])
        section.update(parts=["Q1"], supports="F")
        section["paras"][1].update(supports="Q1", sentences_sha="00000000")
    sk.skeleton_path(doc, "skeleton.yaml").write_text(yaml.safe_dump(skeleton, allow_unicode=True), encoding="utf-8")
    state_root = tmp_path / "state"
    output = blind_file(paper.state_dir(state_root), doc.id)
    output.parent.mkdir(parents=True)
    server, thread, url = serve(create_app(demo_cfg, paper.id, state_root))
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, paper.id)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        yield page, url, output
        assert not errors
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def skeleton_menu(page, label):
    if page.is_hidden("#win-menu"):
        page.click(".win:has(.skel-app) .win-more")
    return page.locator("#win-menu .menu-app :is(button, label)", has_text=label)


def launch_blind_demo(page, url):
    page.goto(url, wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    launch(page, "骨架")
    page.wait_for_selector(".win-tools .skel-tabs")


def test_tabs_without_blind_report(blind_demo):
    page, url, _ = blind_demo
    launch_blind_demo(page, url)
    tabs = page.eval_on_selector_all(".win-tools .skel-tabs button", "els => els.map((e) => e.textContent)")
    assert tabs == ["主旨", "文本", "导图", "顺读"]
    assert page.get_attribute(".win-tools .skel-tabs [data-tab=text]", "aria-pressed") == "true"
    page.wait_for_load_state("networkidle")
    expect(skeleton_menu(page, "盲读对照")).to_have_count(0)
    expect(page.locator("#win-menu")).to_contain_text("skeleton blind-compare")
    expect(page.get_by_role("button", name="盲读", exact=True)).to_have_count(0)


def test_story_card_new_edit_and_stale(blind_demo, demo_cfg):
    page, url, _ = blind_demo
    launch_blind_demo(page, url)
    skeleton = sk.skeleton_path(demo_cfg.paper("demo").doc(), "skeleton.yaml")
    path = skeleton.with_name("story.md")
    card = page.get_by_role("region", name="主旨", exact=True)
    expect(card).to_be_hidden()  # 主旨与文本、导图并列，是一个视图，不再压在文本上方
    page.locator(".win-tools .skel-tabs [data-tab=story]").click()
    expect(page.locator(f"{APP} .skel-tree")).to_be_hidden()
    expect(card.get_by_text("还没有主旨文件")).to_be_visible()
    page.locator(".win-tools").get_by_role("button", name="新建", exact=True).click()
    editor = card.get_by_role("textbox", name="主旨 Markdown")
    expect(editor).to_have_value(story.TEMPLATE)
    assert path.read_text(encoding="utf-8") == story.TEMPLATE
    pane = page.locator(".win:has(.skel-story)")
    pane.evaluate("el => el.style.width = '360px'")
    expect(pane.locator(".win-ctl .win-split:visible")).to_have_count(2)
    expect(pane.locator(".skel-tabs")).to_be_hidden()
    for action in ("save", "cancel"):
        pane.locator(f'[data-story="{action}"]').click(trial=True)
    pane.evaluate("el => el.style.width = '780px'")
    expect(pane.locator(".skel-tabs")).to_be_visible()
    page.locator(".win-tools").get_by_role("button", name="取消", exact=True).click()
    expect(card.get_by_role("heading", name="一句话主旨")).to_be_visible()
    expect(card.get_by_text("用一句话写清文章要让读者接受什么。")).to_have_count(0)

    page.locator(".win-tools").get_by_role("button", name="编辑", exact=True).click()
    text = ("## 一句话主旨\n\n复测采用同一设置。\n\n## 故事怎么展开\n\n"
            "- 保存原始测量\n- 保留复测记录\n- 比较两次结果\n- 报告差异\n- 说明限度\n- 复核结论\n")
    editor.fill(text)
    asked = []

    def dismiss(dialog):
        asked.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", dismiss)
    page.keyboard.press("Alt+q")
    page.click(".win:has(.skel-story) [data-wm=close]")
    page.locator(".win-tools").get_by_role("button", name="取消", exact=True).click()
    assert len(asked) == 3 and all("未保存" in msg for msg in asked)
    expect(editor).to_have_value(text)
    page.remove_listener("dialog", dismiss)
    page.locator(".win-tools").get_by_role("button", name="保存", exact=True).click()
    expect(card.get_by_text("复测采用同一设置。")).to_be_visible()
    expect(card.get_by_text("骨架待对齐")).to_be_visible()
    expect(card.get_by_role("listitem")).to_have_count(6)
    expect(page.locator(".win-tools .skel-tabs [data-tab=story] .skel-tab-stale")).to_have_count(1)
    assert path.read_text(encoding="utf-8") == text

    story.ack(skeleton, text)
    page.reload(wait_until="networkidle")
    expect(card.get_by_text("复测采用同一设置。")).to_be_visible()
    expect(card.get_by_text("骨架待对齐")).to_have_count(0)
    expect(page.locator(f"{APP} .skel-tab-stale")).to_have_count(0)
    page.locator(".win-tools .skel-tabs [data-tab=mind]").click()
    expect(card).to_be_hidden()
    expect(page.locator(f"{APP} .skel-tree")).to_be_visible()


@pytest.mark.parametrize("blind_demo", [True], indirect=True)
def test_part_labels_and_stale_sentences_in_both_views(blind_demo):
    page, url, _ = blind_demo
    launch_blind_demo(page, url)
    expect(page.locator(f"{APP} .skel-sec-outline").first).to_contain_text("F 统一测量 · Q1 同一设置 · Q2 怎样比较")
    expect(page.locator(f"{APP} .skel-qs")).to_contain_text("Q1 怎样复测")
    skeleton_menu(page, "显示标注").click()
    stale = page.locator(f'{APP} details[data-open="p:blind-02"]')
    expect(stale.locator(".skel-links")).to_contain_text("支撑：Q1 同一设置")
    stale.locator("summary .skel-rb").click()
    stale_sentence = stale.locator(".skel-sents li.skel-sent-stale")
    expect(stale_sentence.locator(".skel-stale-tag")).to_have_text("过期")
    expect(stale_sentence).to_have_css("opacity", "0.55")
    fresh = page.locator(f'{APP} details[data-open="p:blind-01"]')
    fresh.locator("summary .skel-rb").click()
    expect(fresh.locator(".skel-sents li")).to_have_css("opacity", "1")

    page.click(".win-tools .skel-tabs [data-tab=mind]")
    expect(page.locator(f'{APP} [data-key="root"] > title')).to_contain_text("分：F 统一测量 · Q1 同一设置 · Q2 怎样比较")
    para = page.locator(f'{APP} [data-key="p:blind-02"]')
    expect(para.locator("title")).to_contain_text("支撑：Q1 同一设置")
    para.locator(".skel-mt").click()
    node = page.locator(f'{APP} [data-key="t:blind-02:1"].skel-sent-stale')
    expect(node).to_have_css("opacity", "0.55")


def test_blind_overlay_in_text_and_mind(blind_demo):
    page, url, output = blind_demo
    output.write_bytes(BLIND_FIXTURE.read_bytes())
    launch_blind_demo(page, url)
    expect(page.locator(f"{APP} .skel-reader")).to_have_count(0)
    skeleton_menu(page, "盲读对照 · 中文").click()
    text = page.locator(f"{APP} .skel-tree")
    expect(text.locator(".skel-thesis + .skel-reader")).to_contain_text("读者认为全文")
    expect(text.locator(".skel-qa .skel-reader")).to_have_text([
        "读者接：从待核实的观测开始。", "读者交：给出复测的步骤。",
    ])
    low = text.locator('[data-para="blind-01"]', has=page.locator(".skel-pbody"))
    expect(low.locator(".skel-reader")).to_have_text("读者：读者把采样间隔当成本段的要点。")
    expect(low.locator(".skel-blind-tag")).to_have_text("可能读偏")
    text.locator('[data-open="p:blind-02"] > summary .skel-rb').click()
    loose = text.locator(".skel-blind-detail.skel-blind-loose")
    loose.locator("summary").click()
    expect(loose.get_by_text("读者看不出两项设置为何放在一起。")).to_be_visible()
    text.locator('[data-open="p:blind-03"] > summary .skel-rb').click()
    gap = text.locator('li[data-sent="1"] + .skel-blind-gap:has(+ li[data-sent="2"])')
    gap.locator("summary").click()
    for line in ("两次观测之间少了比较条件。", "前句：先取得复测值。", "后句：然后与基准比较。"):
        expect(gap.get_by_text(line, exact=True)).to_be_visible()

    page.click(".win-tools .skel-tabs [data-tab=mind]")
    mind = page.locator(f"{APP} .skel-mind")
    node = mind.locator('[data-key="p:blind-01"]')
    expect(node).to_have_class("skel-mn k-para blind-low")
    assert node.locator("rect").evaluate("(r) => getComputedStyle(r).stroke") == mind.locator(".skel-mblind.skel-blind-low").evaluate("(t) => getComputedStyle(t).fill")
    tip = node.locator("title").text_content()
    assert "骨架：首次测量是核对的基准。" in tip and "读者：读者把采样间隔当成本段的要点。" in tip
    section_tip = mind.locator('[data-key="s:sec:measure"] title').text_content()
    assert "骨架接：前置的测量问题" in section_tip and "读者接：从待核实的观测开始。" in section_tip
    expect(mind.locator('[data-key="p:blind-02"] .skel-mblind.skel-blind-loose')).to_have_count(1)
    expect(mind.locator('[data-key="p:blind-04"].blind-match')).to_have_count(1)
    broken = mind.locator('[data-key="p:blind-03"]')
    expect(broken.locator(".skel-mblind.skel-blind-break")).to_have_count(1)
    broken.locator(".skel-mt").click()
    expect(mind.locator(".skel-mbreak title")).to_contain_text("句 1 → 2 有断裂")

    page.click(FILTER)
    expect(mind.locator(".skel-mn.k-para")).to_have_count(3)
    expect(mind.locator('[data-para="blind-03"].k-sent')).to_have_count(2)
    page.click(".win-tools .skel-tabs [data-tab=text]")
    assert text.locator(".skel-para > summary").evaluate_all("(els) => els.map((e) => e.dataset.para)") == [
        "blind-01", "blind-02", "blind-03",
    ]
    page.reload(wait_until="networkidle")
    expect(page.locator(".skel-blind-legend")).to_contain_text("中文盲读")
    expect(page.locator(FILTER)).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("localStorage.getItem('paper-review:plugin:skeleton:blind')") == "true"
    expect(text.locator(".skel-thesis + .skel-reader")).to_be_visible()
    skeleton_menu(page, "盲读对照 · 中文").click()
    assert text.locator(".skel-para > summary").evaluate_all("(els) => els.map((e) => e.dataset.para)") == [
        "blind-02", "blind-03",
    ]


def test_blind_issue_marks_in_both_views(blind_demo):
    page, url, output = blind_demo
    report = json.loads(BLIND_FIXTURE.read_text(encoding="utf-8"))
    report["breaks"].append({**report["breaks"][0], "id": "blind-04", "why": "旧报告标出的衔接。"})
    output.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    launch_blind_demo(page, url)
    expect(page.locator(".skel-blind-legend")).to_have_count(0)

    text = page.locator(f"{APP} .skel-tree")
    expect(text.locator('summary[data-para="blind-01"] .skel-dot')).to_have_count(0)
    for pid, message in (("blind-02", "读着散"), ("blind-03", "第 1→2 句接不上"), ("blind-04", "旧报告标出的衔接")):
        dot = text.locator(f'summary[data-para="{pid}"] .skel-dot.warn')
        expect(dot).to_be_visible()
        assert message in dot.get_attribute("title")
    text.locator('summary[data-para="blind-03"] .skel-rb').click()
    expect(text.locator('li[data-para="blind-03"][data-sent="1"] .skel-dot')).to_have_count(0)
    expect(text.locator('li[data-para="blind-03"][data-sent="2"] .skel-dot.warn')).to_be_visible()

    page.click(".win-tools .skel-tabs [data-tab=mind]")
    mind = page.locator(f"{APP} .skel-mind")
    for pid in ("blind-02", "blind-03", "blind-04"):
        expect(mind.locator(f'[data-key="p:{pid}"] .skel-mdot.warn')).to_be_visible()
    mind.locator('[data-key="p:blind-03"] .skel-mt').click()
    expect(mind.locator('[data-key="t:blind-03:1"] .skel-mdot')).to_have_count(0)
    expect(mind.locator('[data-key="t:blind-03:2"] .skel-mdot.warn')).to_be_visible()
    mind.locator('[data-key="p:blind-04"] .skel-mt').click()
    expect(mind.locator('[data-key="p:blind-04"] .skel-mdot.warn')).to_be_visible()


def test_dismissed_blind_marks_in_both_views(blind_demo, demo_cfg, tmp_path):
    page, url, output = blind_demo
    output.write_bytes(BLIND_FIXTURE.read_bytes())
    for target in ("blind-02", "blind-03/2"):
        assert main(["skeleton", "dismiss", "--config", str(demo_cfg.path), "--paper", "demo",
                     "--state-dir", str(tmp_path / "state"), "--para", target, "--reason", "前文已说明"]) == 0
    launch_blind_demo(page, url)
    skeleton_menu(page, "盲读对照 · 中文").click()
    text = page.locator(f"{APP} .skel-tree")
    for pid in ("blind-02", "blind-03"):
        summary = text.locator(f'summary[data-para="{pid}"]')
        assert "误报：前文已说明" in summary.locator(".skel-dot.info").get_attribute("title")
        summary.locator(".skel-rb").click()
    expect(text.locator('li[data-sent="2"] .skel-dot.info')).to_be_visible()
    expect(text.locator(".skel-blind-loose, .skel-blind-break, .skel-blind-gap")).to_have_count(0)

    page.click(".win-tools [data-tab=mind]")
    mind = page.locator(f"{APP} .skel-mind")
    expect(mind.locator('[data-key="p:blind-02"] .skel-mdot.info')).to_be_visible()
    mind.locator('[data-key="p:blind-03"] .skel-mt').click()
    expect(mind.locator('[data-key="t:blind-03:2"] .skel-mdot.info')).to_be_visible()
    expect(mind.locator(".skel-blind-loose, .skel-blind-break, .skel-mbreak, [data-para] .skel-mdot.warn")).to_have_count(0)


@pytest.mark.parametrize("delayed", ["zh", "en"])
@pytest.mark.parametrize(("view", "has_zh", "expected"), [
    ("dual", True, "中文"),
    ("en", True, "英文"),
    ("dual", False, "英文"),
])
def test_blind_initial_language_ignores_response_order(blind_demo, delayed, view, has_zh, expected):
    page, url, output = blind_demo
    if has_zh:
        output.write_bytes(BLIND_FIXTURE.read_bytes())
    english = json.loads(BLIND_FIXTURE.read_text())
    english["lang"] = "en"
    output.with_name("blind-main-en.json").write_text(json.dumps(english), encoding="utf-8")
    page.add_init_script(f"""
        localStorage.setItem('paper-review:view', JSON.stringify('{view}'));
        localStorage.setItem('paper-review:plugin:skeleton:blind', 'true');
    """)
    held = []
    path = "/skeleton/blind?doc=main&lang="
    first = "en" if delayed == "zh" else "zh"
    page.route("**" + path + delayed, lambda route: held.append(route))
    with page.expect_request_finished(predicate=lambda r: r.url.endswith(path + first)):
        launch_blind_demo(page, url)
    legend = page.locator(".skel-blind-legend")
    if delayed == ("en" if view == "en" else "zh"):
        expect(legend).to_have_count(0)
    with page.expect_request_finished(predicate=lambda r: r.url.endswith(path + delayed)):
        held[0].continue_()
    expect(legend).to_contain_text(expected + "盲读")


def test_blind_language_and_unaligned_english_break(blind_demo):
    page, url, output = blind_demo
    output.write_bytes(BLIND_FIXTURE.read_bytes())
    english = json.loads(BLIND_FIXTURE.read_text())
    english["lang"] = "en"
    english["thesis"]["reader"] = "The reader describes a second measurement."
    english["breaks"][0].update(prev="Measure again.", cur="Compare the results.", rel="")
    output.with_name("blind-main-en.json").write_text(json.dumps(english), encoding="utf-8")
    launch_blind_demo(page, url)
    # 两份报告并行载入，先到的语言不固定。先选定中文，再验证切换到英文。
    page.wait_for_load_state("networkidle")
    to_zh = skeleton_menu(page, "切换到中文盲读")
    if to_zh.is_visible():
        to_zh.click()
    else:
        page.keyboard.press("Escape")
    skeleton_menu(page, "盲读对照 · 中文").click()
    expect(page.locator(f"{APP} .skel-thesis + .skel-reader")).to_contain_text("读者认为全文")
    skeleton_menu(page, "切换到英文盲读").click()
    expect(page.locator(f"{APP} .skel-thesis + .skel-reader")).to_contain_text("The reader")
    assert "词面重叠" in page.locator(f"{APP} .skel-blind-legend .skel-blind-low").get_attribute("title")
    page.locator(f'{APP} [data-open="p:blind-03"] > summary .skel-rb').click()
    detail = page.locator(f'{APP} [data-open="p:blind-03"] > .skel-blind-break')
    detail.locator("summary").click()
    expect(detail.get_by_text("前句：Measure again.")).to_be_visible()
    expect(page.locator(f"{APP} .skel-blind-gap")).to_have_count(0)
    page.click(".win-tools .skel-tabs [data-tab=mind]")
    broken = page.locator(f'{APP} .skel-mn[data-key="p:blind-03"]')
    expect(broken.locator(".skel-mblind.skel-blind-break")).to_have_count(1)
    broken.locator(".skel-mt").click()
    expect(page.locator(f"{APP} .skel-mbreak")).to_have_count(0)


@pytest.mark.parametrize("old", ["read", "tree", "map", "issues", "question", "claims", "blind"])
def test_old_view_pref_maps_to_text(browser, skeleton_url, old):
    ctx, page, _ = open_skeleton(browser, skeleton_url, {"plugin:skeleton:view": f'"{old}"'})
    assert page.get_attribute(".win-tools .skel-tabs [data-tab=text]", "aria-pressed") == "true"
    assert page.locator(f"{APP} .skel-mind").count() == 0
    ctx.close()


def test_text_view_hierarchy_and_folding(browser, skeleton_url):
    ctx, page, _ = open_skeleton(browser, skeleton_url)
    secs = page.locator(f"{APP} details.skel-sec")
    assert secs.count() == 4
    # 默认：节展开、段折叠；段作用徽标直接可见。
    assert page.locator(f"{APP} details.skel-sec:not([open])").count() == 0
    assert page.locator(f"{APP} details.skel-para[open]").count() == 0
    assert page.locator(f"{APP} .skel-para .skel-rb").count() == 6
    assert page.locator(f"{APP} .skel-sec .skel-sec").count() > 0, "子节嵌套在父节里"
    # 展开一段看到逐句，折叠一节；记住状态，重新载入后仍然如此。
    para = page.locator(f'{APP} details.skel-para[data-open="p:{PARA}"] > summary')
    para.locator(".skel-rb").click()
    wait_until(page, f"!!document.querySelector('{APP} details.skel-para[data-open=\"p:{PARA}\"][open] .skel-sents li')")
    first = page.locator(f"{APP} details.skel-sec >> nth=0")
    ref = first.get_attribute("data-open")
    first.locator("> summary .skel-title").click()
    wait_until(page, f"!document.querySelector('{APP} details.skel-sec[data-open=\"{ref}\"]').open")
    wait_until(page, "Object.keys(localStorage).some((k) => k.includes('skeleton:fold:text') && localStorage[k].includes('s:front'))")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{APP} .skel-thesis")
    assert page.locator(f'{APP} details.skel-sec[data-open="{ref}"][open]').count() == 0
    assert page.locator(f'{APP} details.skel-para[data-open="p:{PARA}"][open]').count() == 1
    ctx.close()


def test_issue_marks_in_both_views(browser, skeleton_url):
    ctx, page, _ = open_skeleton(browser, skeleton_url)
    assert page.locator(f"{APP} .skel-dot").count() > 0
    title = page.get_attribute(f"{APP} .skel-dot >> nth=0", "title")
    assert title.startswith("[")
    # 按当前稿件的标记逐段核对，问题总数随改稿而变。
    ids = "(els) => els.map(e => (e.dataset.para || e.querySelector('summary').dataset.para))"
    flagged = page.locator(f"{APP} .skel-para:has(.skel-dot)").evaluate_all(ids)
    # “只看有问题的”：只留有问题的节 / 段，并把问题文字直接展开。
    page.click(FILTER)
    wait_until(page, f"document.querySelectorAll('{APP} .skel-issue').length > 0")
    assert page.locator(f"{APP} .skel-para").evaluate_all(ids) == flagged
    page.click(".win-tools .skel-tabs [data-tab=mind]")
    page.wait_for_selector(f"{APP} .skel-mn")
    assert page.locator(f"{APP} .skel-mdot").count() > 0
    assert page.locator(f"{APP} .skel-mn.has-info, {APP} .skel-mn.has-warn, {APP} .skel-mn.has-error").count() > 0
    ctx.close()


def test_mind_map_render_toggle_and_jump(browser, skeleton_url):
    ctx, page, errors = open_skeleton(browser, skeleton_url)
    page.click(".win-tools .skel-tabs [data-tab=mind]")
    page.wait_for_selector(f"{APP} .skel-mn")
    assert page.locator(f"{APP} .skel-mn.k-root").count() == 1
    sections = page.locator(f"{APP} .skel-mn.k-sec").count()
    assert sections >= 3 and page.locator(f"{APP} .skel-mn.k-para").count() > 0
    assert page.locator(f"{APP} .skel-mn.k-sent").count() == 0, "句默认折叠"
    # 适应窗口后整棵树在窗口内；节点文字过长时截断并带完整 title。
    box = page.eval_on_selector(f"{APP} .skel-mind-g", "g => { const r = g.getBoundingClientRect(), s = g.ownerSVGElement.getBoundingClientRect();"
                                " return [r.left >= s.left - 1, r.right <= s.right + 1, r.top >= s.top - 1, r.bottom <= s.bottom + 1]; }")
    assert box == [True, True, True, True]
    assert page.eval_on_selector_all(f"{APP} .skel-mn.k-para text.skel-mtext", "els => els.some((e) => e.textContent.endsWith('…'))")
    # 点段节点右缘的小圆展开到句。
    page.click(f'{APP} .skel-mn[data-key="p:{PARA}"] .skel-mt')
    wait_until(page, f"document.querySelectorAll('{APP} .skel-mn.k-sent').length > 0")
    # 点节节点收起它的子节点。
    count = page.locator(f"{APP} .skel-mn").count()
    page.click(f"{APP} .skel-mn.k-sec >> nth=0")
    wait_until(page, f"document.querySelectorAll('{APP} .skel-mn').length !== {count}")
    # 点段节点跳到阅读窗口的该段。
    page.click(f"{APP} .skel-mn.k-para >> nth=0")
    page.wait_for_selector(".win[data-id=w1] .row.flash")
    assert not errors
    ctx.close()


def test_mind_map_pan_and_zoom(browser, skeleton_url):
    ctx, page, _ = open_skeleton(browser, skeleton_url)
    page.click(".win-tools .skel-tabs [data-tab=mind]")
    page.wait_for_selector(f"{APP} .skel-mn")
    g = f"{APP} .skel-mind-g"
    before = page.get_attribute(g, "transform")
    page.click(".win-tools [data-mind=in]")
    zoomed = page.get_attribute(g, "transform")
    assert zoomed != before
    # 拖动平移；拖动结束时落在节点上不触发点击。
    svg = page.locator(f"{APP} .skel-mind-svg").bounding_box()
    page.mouse.move(svg["x"] + 40, svg["y"] + 40)
    page.mouse.down()
    page.mouse.move(svg["x"] + 120, svg["y"] + 90, steps=4)
    page.mouse.up()
    assert page.get_attribute(g, "transform") != zoomed
    page.click(".win-tools [data-mind=fit]")
    assert page.get_attribute(g, "transform") == before
    page.mouse.move(svg["x"] + svg["width"] / 2, svg["y"] + svg["height"] / 2)
    page.mouse.wheel(0, -300)
    wait_until(page, f"document.querySelector('{g}').getAttribute('transform') !== {before!r}")
    ctx.close()


def test_margin_click_opens_text_view_at_para(browser, skeleton_url):
    """从正文段首的骨架主张点过来：切到文本视图并展开到该段（即使上次停在导图）。"""
    ctx, page, _ = open_skeleton(browser, skeleton_url, {"plugin:skeleton:view": '"mind"'})
    page.wait_for_selector(f"{APP} .skel-mn")
    page.click(f'.win[data-id=w1] .skel-margin[data-skel-para="{PARA}"]')
    page.wait_for_selector(f'{APP} .skel-para > summary[data-para="{PARA}"].skel-flash, {APP} .skel-para[data-para="{PARA}"].skel-flash')
    assert page.get_attribute(".win-tools .skel-tabs [data-tab=text]", "aria-pressed") == "true"
    ctx.close()


def test_skeleton_progressive_loading_and_document_change(browser, skeleton_url):
    ctx, page, errors = open_shell(browser, skeleton_url, paper="demo")
    story_requests = []
    blind_requests = []
    main_requests = []
    page.route("**/skeleton/story?doc=main", lambda r: story_requests.append(r))
    page.route("**/skeleton/blind?doc=main*", lambda r: blind_requests.append(r))
    page.route("**/skeleton?doc=supp", lambda r: main_requests.append(r))
    launch(page, "骨架")
    page.wait_for_selector(".skel-thesis")
    page.click(".skel-tabs [data-tab=story]")
    expect(page.locator(".skel-story")).to_contain_text("正在载入主旨")
    page.select_option(".doc-picker select", "supp")
    expect(page.locator(".skel-tree")).to_contain_text("正在载入骨架")
    expect(page.locator(".skel-story")).to_be_hidden()
    main_requests[0].fulfill(status=503, json={"detail": "补充材料暂不可用"})
    expect(page.locator(".skel-tree")).to_contain_text("补充材料暂不可用")
    assert page.locator(".win:has(.skel-app)").evaluate("w => Tiling.windowTitle(w)") == "骨架 · 补充材料"
    assert len(blind_requests) == 2
    for r in blind_requests:
        r.continue_()
    story_requests[0].fulfill(json={"text": "上一份文档的主旨"})
    page.wait_for_load_state("networkidle")
    expect(page.locator(".skel-story")).not_to_contain_text("上一份文档")
    assert not errors
    ctx.close()


def test_flow_and_step_by_step_reading(blind_demo):
    page, url, output = blind_demo
    launch_blind_demo(page, url)
    page.locator(".win-tools [data-tab=flow]").click()
    page.get_by_label("顺读范围").select_option("sec:measure")
    page.get_by_label("盲读会话名").fill("试读")
    start = page.get_by_role("button", name="逐段盲读")
    results = page.locator(".skel-sequence-results")
    expect(results).not_to_contain_text("作者预期的疑问")
    start.click()
    dialog = page.get_by_role("dialog", name="逐段盲读")
    expect(dialog).to_contain_text("首次测量")
    expect(dialog).not_to_contain_text("复测")
    expect(dialog).not_to_contain_text("作者预期的疑问")
    dialog.locator("[name=learns]").fill("有一个基准")
    dialog.locator("[name=next]").fill("怎么比较？")
    dialog.get_by_text("记下并读下一段").click()
    expect(dialog).to_contain_text("复测采用")
    dialog.get_by_text("退出").click()
    start.click()
    expect(dialog).to_contain_text("复测采用")
    dialog.locator("[name=learns]").fill("同一设置")
    dialog.locator("[name=why]").fill("还在等比较方法")
    dialog.get_by_text("记下并读下一段").click()
    expect(dialog).to_contain_text("取得复测值")
    dialog.get_by_label("怎么比较？").check()
    dialog.locator("[name=learns]").fill("与基准比")
    dialog.get_by_text("记下并读下一段").click()
    expect(dialog).to_contain_text("原始记录")
    dialog.locator("[name=learns]").fill("存档")
    dialog.get_by_text("提交并对照").click()
    expect(dialog).to_have_count(0)
    expect(results).to_contain_text("作者预期的疑问")
    expect(results).to_contain_text("怎么比较？ → blind-03")
    expect(results).to_contain_text("还在等比较方法")
    page.get_by_text("看作者思路").click()
    expect(results).to_contain_text("先确定参照")
    expect(results).to_contain_text("知道比较基准")
    expect(results).not_to_contain_text("有一个基准")
    page.get_by_text("读段落首尾").click()
    expect(results).not_to_contain_text("作者预期的疑问")
    expect(results).to_contain_text("然后与基准比较")
    assert not output.exists()


def test_budget_and_lock_from_the_window(blind_demo, demo_cfg):
    """套用画像、锁定一节、锁后改动、写理由解锁；没设预算也没锁时界面不多出字数。"""
    page, url, _ = blind_demo
    intro = demo_cfg.paper("demo").doc().lang_dir("zh") / "sections" / "intro.tex"
    launch_blind_demo(page, url)
    expect(page.locator(".skel-total")).to_have_count(0)
    expect(page.locator(".skel-locked")).to_have_count(0)

    skeleton_menu(page, "套用期刊画像").click()
    page.locator('.skel-sheet select[data-ref="sec:measure"]').select_option(index=1)
    page.click(".skel-sheet [type=submit]")
    expect(page.locator(".skel-total")).to_be_visible()

    page.click('[data-lock="s:sec:measure"]')
    expect(page.locator(".win[data-id=w1] .skel-locked")).to_have_text(["已锁"] * 4)
    expect(page.locator(f"{APP} [data-lock][aria-pressed=true]")).to_have_count(5)

    intro.write_text(intro.read_text(encoding="utf-8").replace("首次测量", "第一次测量"), encoding="utf-8")
    page.reload(wait_until="networkidle")
    expect(page.locator(".win[data-id=w1] .skel-locked.bad")).to_have_text(["锁后有改"])

    page.click('[data-lock="p:blind-01"]')
    submit = page.locator(".skel-sheet .composer-submit, .skel-sheet [type=submit]").last
    expect(submit).to_be_disabled()
    page.fill(".skel-sheet textarea", "作者要改开头")
    submit.click()
    expect(page.locator('[data-lock="p:blind-01"]')).to_have_attribute("aria-pressed", "false")
    expect(page.locator('[data-lock="p:blind-02"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".win[data-id=w1] .skel-locked")).to_have_count(3)


def test_length_against_the_range(blind_demo, demo_cfg):
    """骨架窗口直接写出差多少；阅读窗口的节标题旁默认不显示，勾选后显示并记住。"""
    page, url, _ = blind_demo
    path = sk.skeleton_path(demo_cfg.paper("demo").doc(), "skeleton.yaml")
    skel = yaml.safe_load(path.read_text(encoding="utf-8"))
    # 四段共 39 字，超出 30 字上限 9 字；第三段 13 字，超过长段界线
    skel["sections"][0]["budget"] = {"min": 10, "target": 20, "max": 30, "convert": {"zh": 1}, "para": {"min": 5, "max": 10, "long": 12}}
    path.write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    launch_blind_demo(page, url)

    gauge = page.locator('details[data-open="s:sec:measure"] > summary .skel-len')
    expect(gauge).to_have_class(re.compile("is-over"))
    expect(gauge.locator(".skel-now")).to_have_text("39 字 / 10–30")
    expect(gauge.locator("b")).to_have_text("多 9 字 · +30%")
    expect(page.locator(f"{APP} .skel-len b", has_text="长段")).to_have_count(1)

    beside = page.locator(".win[data-id=w1] .skel-rowlen")
    expect(beside).to_have_count(1)
    expect(beside).to_be_hidden()
    page.click(".win[data-id=w1] .win-more")
    page.locator("#win-menu .skel-lengths-box").check()
    expect(beside).to_be_visible()
    expect(beside).to_contain_text("多 9 字 · +30%")
    page.reload(wait_until="networkidle")
    expect(page.locator(".win[data-id=w1] .skel-rowlen")).to_be_visible()
