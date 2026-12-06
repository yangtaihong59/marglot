"""插件 figures：PDF 插图由浏览器里的 pdf.js 按显示宽度 × 像素密度画到 canvas（懒加载，尺寸变了重画），
接口按登记的编号与扩展名发送源文件；PNG 插图仍是 <img>。用 demo 稿件与现写的小 PDF / PNG，不读真实稿件。"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from conftest import tbl
from marglot.server import create_app
from test_pdf_view import tiny_pdf

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def add_figures(ms) -> None:
    (ms / "figures").mkdir(exist_ok=True)
    (ms / "figures" / "vec.pdf").write_bytes(tiny_pdf(1))
    (ms / "figures" / "dot.png").write_bytes(PNG)
    for lang_dir in (ms, ms / "zh"):
        intro = lang_dir / "sections" / "intro.tex"
        intro.write_text(intro.read_text(encoding="utf-8") + "%%¶ fig-01\n\\begin{figure}[t]\n\\includegraphics{figures/vec}\n"
                         "\\caption{Vector}\n\\end{figure}\n%%¶ fig-02\n\\begin{figure}[t]\n\\includegraphics{figures/dot}\n"
                         "\\caption{Raster}\n\\end{figure}\n", encoding="utf-8")


def test_figure_route_sends_registered_sources(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    add_figures(ms)
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()), base_url="http://127.0.0.1")
    rows = {r.get("id"): r for r in client.get("/api/papers/demo/document").json()["rows"]}
    vec, dot = rows["fig-01"]["media"][0], rows["fig-02"]["media"][0]
    assert vec["pdf"] is True and ".pdf?" in vec["url"] and dot["pdf"] is False and ".png?" in dot["url"]
    assert 'class="fig-img fig-pdf"' in rows["fig-01"]["en"]["html"] and "<img" in rows["fig-02"]["en"]["html"]
    got = client.get("/" + vec["url"])
    assert got.status_code == 200 and got.headers["content-type"] == "application/pdf" and got.content == (ms / "figures" / "vec.pdf").read_bytes()
    assert client.get("/" + dot["url"]).headers["content-type"] == "image/png"
    fid = vec["id"]
    assert client.get(f"/api/papers/demo/figures/{fid}.png").status_code == 404, "扩展名须与登记的一致"
    assert client.get(f"/api/papers/demo/figures/{fid}.tex").status_code == 404
    assert not (tmp_path / "state" / "demo" / "previews").exists(), "不再生成 PNG 预览"


def test_pdf_figure_renders_at_display_width(demo_cfg, tmp_path, browser):
    pytest.importorskip("playwright.sync_api")
    from test_ui_plugins import serve
    from test_ui_pdf_view import wait_until

    add_figures(demo_cfg.papers[0].manuscript)
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        ctx = browser.new_context(viewport={"width": 1200, "height": 900}, device_scale_factor=2)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        page.wait_for_selector("#doc .row")
        page.click("#view-toggle [data-view=en]")
        page.evaluate("document.querySelector('[data-pid=\"fig-01\"]').scrollIntoView({block: 'center'})")
        wait_until(page, "!!document.querySelector('[data-pid=\"fig-01\"] .cell[data-lang=en] .fig-pdf canvas')")
        size = page.evaluate("""() => { const e = document.querySelector('[data-pid="fig-01"] .cell[data-lang="en"] .fig-pdf'); const c = e.querySelector('canvas');
          return [e.clientWidth, c.width, e.clientHeight, c.height]; }""")
        assert abs(size[1] - 2 * size[0]) <= 2 and abs(size[3] - 2 * size[2]) <= 3, size
        assert abs(size[0] / size[2] - 612 / 792) < 0.02, "宽高比取自 PDF 页面"
        # 版心变窄（窗口变小）后按新宽度重画
        page.set_viewport_size({"width": 700, "height": 900})
        wait_until(page, """(() => { const e = document.querySelector('[data-pid="fig-01"] .cell[data-lang="en"] .fig-pdf');
          return Math.abs(e.querySelector('canvas').width - 2 * e.clientWidth) <= 2 && e.clientWidth < %d; })()""" % size[0])
        assert page.evaluate("document.querySelector('[data-pid=\"fig-02\"] .cell[data-lang=en] img.fig-img').naturalWidth") == 1
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
