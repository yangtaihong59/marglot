"""临时文档声明、API 和真实启动器的图标选择。"""
from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path

from conftest import serve, single_doc_layout
from marglot.config import DOC_ICON_RE, declaration_toml
from marglot.server import create_app


def test_icon_catalog():
    root = Path(__file__).resolve().parents[1]
    js = (root / "static/shell/launcher-icons.js").read_text()
    icons = js.split("window.LauncherIcons = Object.freeze({", 1)[1].split("});", 1)[0]
    names = re.findall(r"^  '?([a-z-]+)'?:", icons, re.M)
    assert names and all(DOC_ICON_RE.fullmatch(name) for name in names)
    docs = (root / "docs/guide/manuscript.md").read_text()
    assert set(re.findall(r"`([a-z-]+)`", docs.split("可用的内置名称为", 1)[1].split("。", 1)[0])) == set(names)


def test_doc_icons(demo_cfg, tmp_path, browser):
    paper = demo_cfg.paper("demo")
    docs = [
        ("main", "正文", "manuscript", None, "doc"),
        ("supp", "补充材料", "supplement", None, "supplement"),
        ("charts", "实验图表", "attachment", "chart", "chart"),
        ("cover", "投稿信", "cover-letter", "__proto__", "cover-letter"),
        ("reply", "审稿回复", "response", "https://invalid.test/a", "response"),
        ("appendix", "附件", "attachment", "<img src=x>", "attachment"),
        ("extra", "附加说明", "other", ["doc"], "doc"),
        ("photos", "照片", "other", "image", "image"),
    ]
    manifest = paper.dir / "paper-review.toml"
    entries = []
    for key, name, kind, icon, _ in docs:
        if key != "main":
            (paper.manuscript / f"{key}.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n%%¶ row-01\nExample.\n\\end{document}\n")
        entry = f'[[docs]]\nid="{key}"\nname="{name}"\nkind="{kind}"\nroot="manuscript-ieee"\nen="{key}.tex"\n'
        if key == "main":
            entry += 'zh="zh/main.tex"\n'
        if icon is not None:
            entry += f"icon={json.dumps(icon)}\n"
        entries.append(entry)
    manifest.write_text("\n".join(entries))
    exported = tomllib.loads(declaration_toml(paper))["docs"]
    assert [d.get("icon") for d in exported] == [None, None, "chart", None, None, None, None, "image"]
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    try:
        with browser.new_context(viewport={"width": 1400, "height": 972}, color_scheme="light") as ctx:
            single_doc_layout(ctx, "demo")
            page = ctx.new_page()
            page.set_default_timeout(5000)
            page.goto(url + "?paper=demo", wait_until="networkidle")
            page.wait_for_selector(".doc-root .row")
            api = url + "api/papers/demo/docs"
            items = page.request.get(api).json()["docs"]
            assert [d.get("icon") for d in items] == [d.get("icon") for d in exported]
            page.click("#launch-btn")
            page.fill("#launcher-input", "阅读 ·")
            menu = page.locator("#launcher-list")
            icons = menu.locator("li > svg.li-icon")
            assert icons.evaluate_all("els=>els.map(e=>e.dataset.icon)") == [r[-1] for r in docs]
            assert not menu.locator("img").count()
            assert icons.nth(2).locator("path").evaluate("p=>p.getTotalLength()>30")
            if output := os.environ.get("MARGLOT_DOC_ICON_SHOT"):
                page.wait_for_timeout(260)
                page.screenshot(path=output)
            page.keyboard.press("Escape")
            manifest.write_text(manifest.read_text().replace('icon="chart"', 'icon="missing"'))
            page.reload(wait_until="networkidle")
            page.click("#launch-btn")
            chart = menu.locator("li").filter(has_text="实验图表")
            assert chart.locator("svg").get_attribute("data-icon") == "attachment"
            chart.click()
            page.wait_for_selector('.row[data-pid="row-01"]')
    finally:
        server.should_exit = True
        thread.join(timeout=6)
