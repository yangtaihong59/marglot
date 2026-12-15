# SPDX-License-Identifier: MPL-2.0

"""浏览器端测试：简报列表分组与会话筛选、打开简报划句批注、AI 用 CLI 回复后自动呈现并接受、
简报改写后自动刷新保留位置且被删段落的批注进入“原段落已删除的批注”。"""

from __future__ import annotations

import base64
import json

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, wait_until  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from marglot import cli  # noqa: E402
from marglot.briefs import BriefsStore, briefs_dir, open_briefs_store  # noqa: E402
from marglot.server import create_app  # noqa: E402
from marglot.store import open_store  # noqa: E402
from marglot.ui_cli import call  # noqa: E402

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def open_briefs_app(page):
    page.click("#launch-btn")
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click('#launcher-list li:has(.li-label:text-is("简报"))')
    page.wait_for_selector(".briefs-pane")


def test_briefs_list_grouping_filtering_annotate_reply_and_accept(demo_cfg, tmp_path, browser):
    """完整闭环：状态分组（waiting 置顶、done 默认折叠）→ 会话筛选 → 点开简报 → 划句批注 → CLI 回复 → 网页接受 → 自动刷新与孤儿批注。"""
    root = briefs_dir()
    bstore = BriefsStore(root)
    png = tmp_path / "curve.png"
    png.write_bytes(TINY_PNG)
    img_info = bstore.add_image(png)

    bstore.set("b-wait", {
        "area": "example",
        "title": "门控阈值消融结果待确认",
        "state": "waiting",
        "summary": "新阈值下 RMSE 降了 11%，但计算量增加 8%，需要拍板是否采用。",
        "next": "确认后更新主表与正文第三节",
        "paths": ["experiments/gate_ablation.csv", "scripts/plot_gate.py"],
        "detail": (
            "## 关键指标\n\n"
            "第一段：新门控方案在全部三个种子上均取得更低误差，其中长时序场景收益最明显。\n\n"
            "| 方案 | RMSE | 耗时 |\n|---|---:|---:|\n| 基线 | 0.42 | 1.0x |\n| 新门控 | 0.37 | 1.08x |\n\n"
            "第二段：即将被改写的一段临时说明。\n\n"
            f"{img_info['markdown']}\n\n"
            "<script>window.__xss = 1</script>![外图](https://evil.invalid/x.png)"
        ),
    }, session="agent-exp")
    bstore.set("b-run", {
        "title": "夜间长跑训练进度",
        "state": "running",
        "summary": "已完成 120/200 轮",
        "next": "完成后自动评估",
    }, session="agent-train")
    bstore.set("b-done", {
        "title": "环境依赖清理完成",
        "state": "done",
        "summary": "已移除旧缓存",
    }, session="agent-exp")

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1440, "height": 820}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        page.wait_for_selector(".win[data-id=w1] .doc-root > .row")
        open_briefs_app(page)

        # 1. 状态分组顺序：waiting 置顶，running 在后，done 默认折叠
        groups = page.locator(".briefs-pane .br-group")
        expect(groups).to_have_count(3)
        states = page.eval_on_selector_all(".briefs-pane .br-group", "els => els.map(e => e.dataset.state)")
        assert states == ["waiting", "running", "done"]
        done_group = page.locator(".briefs-pane details.br-done")
        assert done_group.get_attribute("open") is None
        expect(done_group.locator('.br-card[data-id="b-done"]')).to_be_hidden()

        # 展开 done 分组可以看到已完成简报
        done_group.locator("summary").click()
        expect(done_group.locator('.br-card[data-id="b-done"]')).to_be_visible()

        # 2. 按会话筛选
        page.locator(".win .br-session").select_option("agent-train")
        expect(page.locator(".briefs-pane .br-card")).to_have_count(1)
        expect(page.locator('.briefs-pane .br-card[data-id="b-run"]')).to_be_visible()
        page.locator(".win .br-session").select_option("")
        expect(page.locator(".briefs-pane .br-card")).to_have_count(3)

        # 3. 点开 waiting 简报，检查页头字段、Markdown 渲染（表、图）与安全过滤
        page.locator('.briefs-pane .br-card[data-id="b-wait"]').click()
        brief_win = page.locator('.win:has(.doc-root.is-brief)')
        expect(brief_win.locator(".bh-title")).to_have_text("门控阈值消融结果待确认")
        expect(brief_win.locator(".brief-head")).to_contain_text("agent-exp")
        expect(brief_win.locator(".brief-head")).to_contain_text("等用户决定")
        expect(brief_win.locator(".brief-head")).to_contain_text("experiments/gate_ablation.csv")
        expect(brief_win.locator(".brief-table")).to_contain_text("0.37")
        expect(brief_win.locator(".brief-fig img")).to_have_count(1)
        assert page.evaluate("window.__xss === undefined")
        assert brief_win.locator('img[src*="evil.invalid"]').count() == 0

        # 4. 在简报正文划句批注
        first_para = brief_win.locator(".doc-root > .row.kind-para").first
        selected_ok = first_para.evaluate("""row => {
            const target = '新门控方案在全部三个种子上均取得更低误差';
            const walker = document.createTreeWalker(row.querySelector('.content'), NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                const idx = node.data.indexOf(target);
                if (idx >= 0) {
                    const r = document.createRange();
                    r.setStart(node, idx);
                    r.setEnd(node, idx + target.length);
                    const sel = window.getSelection();
                    sel.removeAllRanges();
                    sel.addRange(r);
                    return true;
                }
            }
            return false;
        }""")
        assert selected_ok
        first_para.dispatch_event("mouseup")
        sel_btn = page.locator("#sel-note")
        expect(sel_btn).to_be_visible()
        sel_btn.click()

        editor = first_para.locator(".note-editor textarea")
        expect(editor).to_be_visible()
        editor.fill("三个种子的方差有多大？")
        page.keyboard.press("Enter")
        card = first_para.locator(".note")
        expect(card.locator(".note-text")).to_have_text("三个种子的方差有多大？")
        expect(card.locator("blockquote")).to_have_text("新门控方案在全部三个种子上均取得更低误差")
        expect(first_para.locator("mark.qmark")).to_have_count(1)
        # 简报列表同步显示待处理批注数
        expect(page.locator('.br-card[data-id="b-wait"] .chip.st-open')).to_have_text("待处理 1")

        # 给即将被删除的第二段也加一条批注
        second_para = brief_win.locator(".doc-root > .row.kind-para").nth(1)
        second_para.hover()
        second_para.locator(".act-note").click()
        second_para.locator(".note-editor textarea").fill("这段临时说明后续可以删掉")
        page.keyboard.press("Enter")
        expect(second_para.locator(".note-text")).to_have_text("这段临时说明后续可以删掉")

        note_id = int(card.get_attribute("data-id"))

        # 5. AI 通过 CLI 回复第一条批注，页面通过 SSE 自动出现回复与接受按钮
        cfg_path = tmp_path / "config.toml"
        assert cli.main([
            "reply", "--paper", "_briefs", "--id", str(note_id), "--status", "replied",
            "--reply", "三组种子标准差为 0.004，收益稳定。", "--by", "agent-exp", "--config", str(cfg_path),
        ]) == 0
        expect(card.locator(".note-reply")).to_contain_text("三组种子标准差为 0.004，收益稳定。", timeout=6000)
        expect(card.locator(".act-accept")).to_be_visible()

        # 用户点“接受”，状态变为已完结
        card.locator(".act-accept").click()
        expect(card.locator(".chip.st-closed")).to_have_text("已完结")

        # 6. AI 通过 CLI 改写简报（删除第二段），打开着的简报窗口自动刷新，原第二段批注进入“原段落已删除的批注”
        patch_file = tmp_path / "patch.json"
        patch_file.write_text(json.dumps({
            "summary": "已按反馈补充方差并精简正文",
            "detail": (
                "## 关键指标\n\n"
                "第一段：新门控方案在全部三个种子上均取得更低误差，其中长时序场景收益最明显。\n\n"
                "| 方案 | RMSE | 耗时 |\n|---|---:|---:|\n| 基线 | 0.42 | 1.0x |\n| 新门控 | 0.37 | 1.08x |\n\n"
                f"{img_info['markdown']}"
            ),
        }), encoding="utf-8")
        assert cli.main([
            "brief", "update", "b-wait", "--file", str(patch_file),
            "--session", "agent-exp", "--if-version", "1", "--config", str(cfg_path),
        ]) == 0
        expect(brief_win.locator(".brief-head")).to_contain_text("已按反馈补充方差并精简正文", timeout=6000)
        # 第一段编号稳定，原批注仍在第一段
        expect(brief_win.locator(".doc-root > .row.kind-para").first.locator(".note")).to_have_count(1)
        # 被删第二段的批注落到“原段落已删除的批注”
        orphan = brief_win.locator(".orphan-notes")
        expect(orphan.locator("h3")).to_have_text("原段落已删除的批注（1）")
        expect(orphan.locator(".note-text")).to_have_text("这段临时说明后续可以删掉")
        wait_until(page, "true")
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_brief_auto_refresh_preserves_scroll_position(demo_cfg, tmp_path, browser):
    """长简报滚动到中部后，AI 更新简报触发自动刷新时保留阅读位置。"""
    bstore = BriefsStore(briefs_dir())
    paras = [f"第 {i:02d} 段：这是用于验证自动刷新时保留阅读位置的足够长的一段实验分析说明。" * 2 for i in range(1, 25)]
    bstore.set("b-long", {
        "title": "长简报滚动位置保持测试",
        "state": "running",
        "summary": "初始版本",
        "detail": "\n\n".join(paras),
    }, session="agent-scroll")

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1440, "height": 720}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        page.wait_for_selector(".win[data-id=w1] .doc-root > .row")
        open_briefs_app(page)
        page.locator('.briefs-pane .br-card[data-id="b-long"]').click()
        brief_win = page.locator('.win:has(.doc-root.is-brief)')
        expect(brief_win.locator(".doc-root > .row.kind-para")).to_have_count(24)

        scroller = brief_win.locator(".win-body")
        scroller.evaluate("el => { el.scrollTop = 700; }")
        before_top = scroller.evaluate("el => el.scrollTop")
        assert before_top >= 650

        # 更新末尾段落与摘要，窗口自动刷新后滚动位置应保持接近原值
        paras[-1] = "第 24 段：末尾已更新的新结论。"
        bstore.update("b-long", {"summary": "第二版摘要", "detail": "\n\n".join(paras)}, session="agent-scroll", if_version=1)
        expect(brief_win.locator(".brief-head")).to_contain_text("第二版摘要", timeout=6000)
        after_top = scroller.evaluate("el => el.scrollTop")
        assert abs(after_top - before_top) < 80, f"scroll drifted: {before_top} -> {after_top}"
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_brief_in_app_links_and_broken_link_ui(demo_cfg, tmp_path, browser):
    """简报站内链接（论文段/批注/轮次/另一简报）点击在 Marglot 内打开、不新开浏览器页；失效链接带样式与提示。"""
    state_root = tmp_path / "state"
    demo_store = open_store(demo_cfg.paper("demo"), state_root)
    note = demo_store.create(doc="main", para_id="intro-02", text="请核对引言第二段的误差描述")

    bstore = BriefsStore(briefs_dir())
    bstore.set("b-other", {
        "title": "关联简报：基线复现记录",
        "state": "running",
        "summary": "用于验证简报间站内跳转",
        "detail": "这是关联简报的正文段落。",
    }, session="agent-a")
    bstore.set("b-main", {
        "title": "夜间实验汇总（含站内链接）",
        "state": "waiting",
        "summary": "所有关键位置已附站内链接",
        "detail": (
            f"1. 查看正文：[引言首段](marglot:paper/demo/main#intro-01)\n"
            f"2. 查看批注：[批注 #{note['id']}](marglot:note/demo/{note['id']})\n"
            f"3. 查看轮次：[第 1 轮批注](marglot:round/demo/1)\n"
            f"4. 查看简报：[基线复现记录](marglot:brief/b-other)\n"
            f"5. 失效链接：[缺失段落](marglot:paper/demo/main#nonexistent-99) 与 [缺失论文](marglot:paper/ghost/main)"
        ),
    }, session="agent-a")

    app = create_app(demo_cfg, "demo", state_root)
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1440, "height": 840}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        page.wait_for_selector(".win[data-id=w1] .doc-root > .row")

        # 点顶栏提示打开简报（左简报列表、右 b-main）
        chip = page.locator("#briefs-chip")
        expect(chip).to_be_visible()
        expect(chip).to_have_text("简报 待决 1")
        chip.click()

        brief_win = page.locator('.win:has(.doc-root.is-brief)')
        expect(brief_win.locator(".bh-title")).to_have_text("夜间实验汇总（含站内链接）")

        # 失效链接：带 is-broken 类、无 href、title 含“链接失效”、点击出错误 toast 不跳页
        broken = brief_win.locator("a.brief-link.is-broken")
        expect(broken).to_have_count(2)
        assert broken.first.get_attribute("href") is None
        assert "链接失效" in (broken.first.get_attribute("title") or "")
        broken.first.click()
        expect(page.locator("#toast")).to_contain_text("链接失效")
        assert len(ctx.pages) == 1

        # 1. 点击另一简报链接：在当前工作区打开目标简报
        brief_win.locator('a.brief-link[data-marglot-kind="brief"]').click()
        expect(page.locator('.win:has(.doc-root.is-brief) .bh-title', has_text="关联简报：基线复现记录")).to_be_visible()
        assert len(ctx.pages) == 1

        # 切回原简报窗口（b-main）测试跳转到论文段
        main_brief_win = page.locator('.win:has(.bh-title:text-is("夜间实验汇总（含站内链接）"))')
        main_brief_win.locator('a.brief-link[data-marglot-kind="paper"]:not(.is-broken)').click()
        # 切回论文 demo 所在工作区 1 并聚焦 intro-01
        expect(page.locator('.ws-dot.current')).to_have_attribute("data-ws", "1")
        expect(page.locator('.win .doc-root > .row[data-pid="intro-01"]')).to_be_visible()
        assert len(ctx.pages) == 1

        # 回到简报工作区，点击批注链接 → 跳到 demo 的批注卡片并高亮
        chip.click()
        main_brief_win.locator('a.brief-link[data-marglot-kind="note"]').click()
        expect(page.locator('.ws-dot.current')).to_have_attribute("data-ws", "1")
        expect(page.locator(f'.win .doc-root .note[data-id="{note["id"]}"]')).to_be_visible()
        assert len(ctx.pages) == 1

        # 回到简报工作区，点击轮次链接 → 打开批注列表并筛到第 1 轮
        chip.click()
        main_brief_win.locator('a.brief-link[data-marglot-kind="round"]').click()
        expect(page.locator('.ws-dot.current')).to_have_attribute("data-ws", "1")
        notes_win = page.locator('.win:has(.notes-pane)')
        expect(notes_win).to_be_visible()
        expect(notes_win.locator(".nl-round")).to_have_value("1")
        expect(notes_win.locator(f'.nl-item[data-id="{note["id"]}"]')).to_be_visible()
        assert len(ctx.pages) == 1
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_briefs_workspace_topbar_chip_narrow_overflow_and_remote(demo_cfg, tmp_path, browser):
    """顶栏待决/待确认提示显隐、启动器与 ⋯ 入口、打开简报（有/无 waiting 及重复打开只聚焦）、窄屏收进 ⋯、遥控 ui briefs。"""
    root = briefs_dir()
    bstore = BriefsStore(root)
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1440, "height": 840}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        # 1. 没有 waiting 也没有待确认 AI 回复时，顶栏提示隐藏
        page.goto(url)
        page.wait_for_selector(".win[data-id=w1] .doc-root > .row")
        chip = page.locator("#briefs-chip")
        expect(chip).to_be_hidden()

        # 2. 写入 2 条 waiting + 1 条 running，SSE 自动更新顶栏提示为“简报 待决 2”
        bstore.set("b-w1", {"title": "待决一：门控阈值", "state": "waiting", "order": 1, "detail": "待决一正文。"}, session="s1")
        bstore.set("b-w2", {"title": "待决二：消融权重", "state": "waiting", "order": 2, "detail": "待决二正文。"}, session="s2")
        bstore.set("b-r1", {"title": "运行中任务", "state": "running", "detail": "运行中正文。"}, session="s1")
        expect(chip).to_be_visible(timeout=6000)
        expect(chip).to_have_text("简报 待决 2")
        assert "早晨" not in (chip.get_attribute("title") or "")

        # 启动器只有“简报”入口（无“早晨”项），点击打开左简报列表 + 右首条 waiting 简报
        page.click("#launch-btn")
        page.wait_for_selector("#launcher:not([hidden]) li")
        labels = page.locator("#launcher-list .li-label").all_text_contents()
        assert "简报" in labels
        assert not any("早晨" in t for t in labels)
        page.click('#launcher-list li:has(.li-label:text-is("简报"))')
        expect(page.locator(".briefs-pane")).to_be_visible()
        brief_doc = page.locator('.win:has(.doc-root.is-brief)')
        expect(brief_doc.locator(".bh-title")).to_have_text("待决一：门控阈值")

        # 确认左右排布：简报列表在左，阅读窗口在右
        left_box = page.locator('.win:has(.briefs-pane)').bounding_box()
        right_box = brief_doc.bounding_box()
        assert left_box and right_box and left_box["x"] < right_box["x"]

        # 已开着简报列表时再次从启动器打开“简报”：只聚焦简报列表，不重复开窗
        page.click("#launch-btn")
        page.wait_for_selector("#launcher:not([hidden]) li")
        page.click('#launcher-list li:has(.li-label:text-is("简报"))')
        expect(page.locator(".win:has(.briefs-pane)")).to_have_count(1)
        expect(page.locator(".win:has(.doc-root.is-brief)")).to_have_count(1)
        expect(page.locator(".win.focused:has(.briefs-pane)")).to_have_count(1)

        # 简报窗口 ⋯ 菜单不再出现“早晨”入口
        page.locator('.win:has(.briefs-pane) .win-more').click()
        expect(page.locator('#win-menu button:text-is("刷新简报")')).to_be_visible()
        assert page.locator("#win-menu button", has_text="早晨").count() == 0
        page.keyboard.press("Escape")

        # 3. 遥控协议 ui briefs：关掉简报工作区后经遥控重建；旧指令 morning 被拒绝
        briefs_ws = int(page.locator(".ws-dot.current").get_attribute("data-ws"))
        wait_until(page, "true")
        res = call(url, "ui/command", {"action": "close-workspace", "args": {"n": briefs_ws}})
        assert res["result"]["closed"] == 2
        with pytest.raises(ValueError, match="不支持的指令 morning"):
            call(url, "ui/command", {"action": "morning", "args": {}})
        res_b = call(url, "ui/command", {"action": "briefs", "args": {}})
        assert res_b["result"]["brief"] == "b-w1"
        assert res_b["result"]["doc"] is not None
        expect(page.locator('.win:has(.doc-root.is-brief) .bh-title')).to_have_text("待决一：门控阈值")

        # 4. 给 running 简报加一条批注并 AI 回复 → 同时存在待决与待确认，显示“简报 待决 2 · 待确认 1”
        note_store = open_briefs_store(root)
        n1 = note_store.create(doc="b-r1", para_id="p-test", text="进度如何？")
        note_store.reply(n1["id"], "replied", "已跑完 80%", reply_by="s1")
        expect(chip).to_have_text("简报 待决 2 · 待确认 1", timeout=6000)

        # 全部改为非 waiting → 顶栏提示“简报 待确认 1”
        bstore.update("b-w1", {"state": "done"}, session="s1", if_version=1)
        bstore.update("b-w2", {"state": "done"}, session="s2", if_version=1)
        expect(chip).to_have_text("简报 待确认 1", timeout=6000)

        # 关闭简报工作区，再次触发 ui briefs：没有 waiting 简报时右侧不打开阅读窗口
        briefs_ws = int(page.locator(".ws-dot.current").get_attribute("data-ws"))
        call(url, "ui/command", {"action": "close-workspace", "args": {"n": briefs_ws}})
        res_empty = call(url, "ui/command", {"action": "briefs", "args": {}})
        assert res_empty["result"]["brief"] is None
        assert res_empty["result"]["doc"] is None
        expect(page.locator(".briefs-pane")).to_be_visible()
        expect(page.locator('.win:has(.doc-root.is-brief)')).to_have_count(0)

        # 5. 窄屏（手机视口 430×840）：顶栏 #briefs-chip 隐藏，切回论文工作区点 ⋯ 菜单可见收纳项（无“早晨”）
        page.set_viewport_size({"width": 430, "height": 840})
        expect(chip).to_be_hidden()
        call(url, "ui/command", {"action": "workspace", "args": {"n": 1}})
        page.locator('.win[data-id=w1] .win-more').click()
        overflow_btn = page.locator('#win-menu button:text-is("简报 待确认 1")')
        expect(overflow_btn).to_be_visible()
        overflow_btn.click()
        expect(page.locator(".briefs-pane")).to_be_visible()
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)
