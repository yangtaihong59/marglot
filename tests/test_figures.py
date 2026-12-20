"""插件 figures 的后端：接口按登记的编号与扩展名发送插图源文件（PDF 插图由浏览器里的 pdf.js 画，见 test_ui_reading）。
用 demo 稿件与现写的小 PDF / PNG，不读真实稿件。"""

from __future__ import annotations

import base64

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
    assert 'class="fig-img fig-pdf"' in rows["fig-01"]["cells"]["en"]["html"] and "<img" in rows["fig-02"]["cells"]["en"]["html"]
    got = client.get("/" + vec["url"])
    assert got.status_code == 200 and got.headers["content-type"] == "application/pdf" and got.content == (ms / "figures" / "vec.pdf").read_bytes()
    assert client.get("/" + dot["url"]).headers["content-type"] == "image/png"
    fid = vec["id"]
    assert client.get(f"/api/papers/demo/figures/{fid}.png").status_code == 404, "扩展名须与登记的一致"
    assert client.get(f"/api/papers/demo/figures/{fid}.tex").status_code == 404
    assert not (tmp_path / "state" / "demo" / "previews").exists(), "不再生成 PNG 预览"
