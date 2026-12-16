"""内置插件 pdf-view：构建产物 PDF 的清单（各已登记文档）、原文件、SyncTeX 段落映射与路径约束。

用 demo 稿件（tests/fixtures/demo-repo 的临时副本）：清单与路径用现写的小 PDF；SyncTeX 用合成的 .synctex.gz
（坐标、偏移、页眉与分栏规则）和 pdflatex -synctex=1 真编译 demo（没有 pdflatex 时跳过），不读真实稿件。
"""

from __future__ import annotations

import gzip
import os
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from marglot.ext.pdf_view import synctex
from marglot.server import create_app
from conftest import tbl

needs_pdfinfo = pytest.mark.skipif(not shutil.which("pdfinfo"), reason="需要 poppler-utils（页数）")
needs_pdflatex = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex")


def tiny_pdf(pages: int) -> bytes:
    """pages 页的空白 PDF（美式信纸，每页画一个灰框），手写对象与 xref。"""
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(pages))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>"]
    for i in range(pages):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R >>")
        stream = f"0.5 g 72 {600 - 40 * i} 200 100 re f"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FILLER = ("Sentence {k} of paragraph {i:02d} describes how the demo workshop sorts colored tiles under a lamp. "
          "The worksheet records color names and lighting adjustments. ")


def build_demo(ms, filler: int = 0) -> None:
    """用 pdflatex -synctex=1 编译 demo 英文稿（build/main.pdf 与 .synctex.gz）；filler 段额外的英文段落把它撑到多页。"""
    if filler:
        intro = ms / "sections" / "intro.tex"
        extra = "".join(f"%%¶ fill-{i:02d}\nParagraph {i:02d} opens here. " + "".join(FILLER.format(i=i, k=k) for k in range(4)) + "\n"
                        for i in range(filler))
        intro.write_text(intro.read_text(encoding="utf-8") + extra, encoding="utf-8")
    (ms / "build").mkdir(exist_ok=True)
    for _ in range(2):
        subprocess.run(["pdflatex", "-synctex=1", "-interaction=nonstopmode", "-output-directory=build", "main.tex"],
                       cwd=ms, check=True, capture_output=True, timeout=120)


@pytest.fixture
def demo(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    for path, pages in ((ms / "build" / "main.pdf", 3), (ms / "build" / "supplementary.pdf", 2),
                        (ms / "zh" / "build" / "main.pdf", 2)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tiny_pdf(pages))
    # 补充材料要有主文件才算登记的文档
    (ms / "supplementary.tex").write_text("\\documentclass{article}\n\\begin{document}\nS\n\\end{document}\n", encoding="utf-8")
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()), base_url="http://127.0.0.1")
    return client, ms


@needs_pdfinfo
def test_listing_raw_pdf_and_documents(demo):
    client, ms = demo
    files = client.get("/api/papers/demo/pdf").json()["files"]
    got = {(f["doc"], f["lang"]): (f["file"], f["pages"], f["synctex"]) for f in files}
    assert got == {("main", "zh"): ("main.pdf", 2, False), ("main", "en"): ("main.pdf", 3, False),
                   ("supp", "en"): ("supplementary.pdf", 2, False)}
    assert {f["doc_name"] for f in files} == {"正文", "补充材料"}
    raw = client.get("/api/papers/demo/pdf/en.pdf?doc=supp")
    assert raw.status_code == 200 and raw.headers["content-type"] == "application/pdf"
    assert raw.content == (ms / "build" / "supplementary.pdf").read_bytes()
    assert raw.headers["content-disposition"].startswith("inline")
    assert client.get("/api/papers/demo/pdf/zh.pdf").content == (ms / "zh" / "build" / "main.pdf").read_bytes()
    assert client.get("/api/papers/demo/pdf/zh.pdf?doc=supp").status_code == 404  # 补充材料没有中文
    # 逐页 PNG 已经去掉
    assert client.get("/api/papers/demo/pdf/en/main/1.png").status_code == 404
    # 没有 SyncTeX 时同步映射为空并说明
    sync = client.get("/api/papers/demo/pdf/en/sync").json()
    assert sync["paras"] == {} and "SyncTeX" in sync["note"]


@needs_pdfinfo
def test_rebuilt_pdf_gets_new_version(demo):
    client, ms = demo
    before = {f["lang"]: f for f in client.get("/api/papers/demo/pdf").json()["files"] if f["doc"] == "main"}
    pdf = ms / "build" / "main.pdf"
    pdf.write_bytes(tiny_pdf(4))
    os.utime(pdf, ns=(pdf.stat().st_atime_ns, pdf.stat().st_mtime_ns + 10**9))
    after = {f["lang"]: f for f in client.get("/api/papers/demo/pdf").json()["files"] if f["doc"] == "main"}
    assert after["en"]["version"] != before["en"]["version"] and after["en"]["pages"] == 4
    assert after["zh"]["version"] == before["zh"]["version"]


def test_only_declared_documents_no_paths(demo):
    client, _ = demo
    for url in ("/api/papers/demo/pdf/fr.pdf", "/api/papers/demo/pdf/en/../../x.pdf", "/api/papers/demo/pdf/main.tex.pdf",
                "/api/papers/demo/pdf/fr/sync"):
        assert client.get(url).status_code in (404, 422), url
    assert client.get("/api/papers/demo/pdf/en.pdf?doc=../x").status_code == 400
    assert client.get("/api/papers/demo/pdf/en.pdf?doc=nope").status_code == 404
    assert client.get("/api/papers/other/pdf").status_code == 404
    # Host 守卫照常生效（DNS 重绑定）
    assert client.get("/api/papers/demo/pdf", headers={"Host": "evil.example"}).status_code in (400, 403, 421)


def test_missing_build_lists_nothing(demo_cfg, tmp_path):
    client = TestClient(create_app(demo_cfg, "demo", tmp_path, plugin_table=tbl()), base_url="http://127.0.0.1")
    assert client.get("/api/papers/demo/pdf").json() == {"files": [], "annotations": True}
    assert client.get("/api/papers/demo/pdf/en.pdf").status_code == 404
    assert client.get("/api/papers/demo/pdf/en/sync").status_code == 404


def write_synctex(path, body: str, offset: int = 0, output: str = "pdf") -> None:
    head = (f"SyncTeX Version:1\nInput:1:{path.parent}/./main.tex\nInput:2:{path.parent}/./sections/a.tex\n"
            f"Output:{output}\nMagnification:1000\nUnit:1\nX Offset:{offset}\nY Offset:{offset}\nContent:\n")
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write(head + body)


def sp(bp: float) -> int:
    return round(bp / synctex.BP_PER_SP)


def test_synctex_positions_offsets_headline_and_columns(tmp_path):
    (tmp_path / "sections").mkdir()
    (tmp_path / "sections" / "a.tex").write_text("x\n" * 40)
    blocks = {"p1": [(tmp_path / "sections" / "a.tex", 1)], "p2": [(tmp_path / "sections" / "a.tex", 10)],
              "p3": [(tmp_path / "sections" / "a.tex", 20)]}
    # 双栏：左栏左缘 49 bp、右栏左缘 312 bp；p1 在第 1 页左栏，p2 从左栏底跨到右栏顶，p3 在第 2 页；
    # 页眉（纵坐标 < 40 bp）与左缘为 0 的输出例程记录不算；p3 另有一条孤立地落在第 5 页的记录（书签之类）。
    lines = ["{1"]
    lines += [f"(2,{2 + i}:{sp(49)},{sp(100 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(5)]
    lines += [f"(2,{11 + i}:{sp(49)},{sp(600 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(3)]
    lines += [f"(2,{14 + i}:{sp(312)},{sp(80 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(3)]
    lines += [f"x2,{3}:{sp(200)},{sp(20)}", f"x2,{12}:0,{sp(300)}", "}1", "{2"]
    lines += [f"(2,{21 + i}:{sp(49)},{sp(200 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(4)]
    lines += ["}2", "{5", f"x2,22:{sp(100)},{sp(400)}", "}5"]
    path = tmp_path / "main.synctex.gz"
    write_synctex(path, "\n".join(lines) + "\n")
    paras, mid = synctex.para_positions(path, [tmp_path], blocks)
    assert mid == pytest.approx(307, abs=1)
    p1, p2, p3 = paras["p1"], paras["p2"], paras["p3"]
    assert p1[:4] == [1, pytest.approx(92, abs=0.5), 1, pytest.approx(150, abs=0.5)]
    assert [b[:2] for b in p2[6]] == [[1, 0], [1, 1]] and p2[0] == 1 and p2[2] == 1
    assert p3[0] == p3[2] == 2, "孤立在第 5 页的记录不算进范围"
    # XeTeX：坐标相对 TeX 原点，头部记着 1 英寸偏移
    write_synctex(path, "{1\n" + f"(2,2:{sp(49 - 72)},{sp(100 - 72)}:{sp(250)},{sp(8)},{sp(2)}\n" + "}1\n",
                  offset=sp(72), output="xdv")
    paras, _ = synctex.para_positions(path, [tmp_path], blocks)
    assert paras["p1"][:2] == [1, pytest.approx(92, abs=0.5)] and paras["p1"][4] == pytest.approx(49, abs=0.5)


def test_synctex_heading_inside_paragraph_block(tmp_path):
    """标题写在段落标记之后（%%¶ p2 / \\subsubsection{…} / 正文）：标题只占自己那一行，正文的记录仍归段 p2。"""
    (tmp_path / "sections").mkdir()
    (tmp_path / "sections" / "a.tex").write_text("x\n" * 40)
    a = tmp_path / "sections" / "a.tex"
    blocks = {"p1": [(a, 1)], "p2": [(a, 10)], "h:subsubsection:p2": [(a, 11)], "p3": [(a, 20)]}
    lines = ["{1"]
    lines += [f"(2,{2 + i}:{sp(49)},{sp(100 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(3)]
    lines += [f"(2,11:{sp(49)},{sp(200)}:{sp(250)},{sp(8)},{sp(2)}"]
    lines += [f"(2,12:{sp(49)},{sp(220 + 12 * i)}:{sp(250)},{sp(8)},{sp(2)}" for i in range(4)]
    lines += [f"(2,21:{sp(49)},{sp(400)}:{sp(250)},{sp(8)},{sp(2)}", "}1"]
    path = tmp_path / "main.synctex.gz"
    write_synctex(path, "\n".join(lines) + "\n")
    paras, _ = synctex.para_positions(path, [tmp_path], blocks)
    assert paras["h:subsubsection:p2"][1:4:2] == [pytest.approx(192, abs=0.5), pytest.approx(202, abs=0.5)], "标题只有它那一行"
    assert paras["p2"][:4] == [1, pytest.approx(212, abs=0.5), 1, pytest.approx(258, abs=0.5)], "其后的正文归段 p2"
    assert paras["p3"][1] == pytest.approx(392, abs=0.5)


@needs_pdflatex
def test_sync_map_from_real_build(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    build_demo(ms, filler=12)
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()), base_url="http://127.0.0.1")
    files = {(f["doc"], f["lang"]): f for f in client.get("/api/papers/demo/pdf").json()["files"]}
    assert files[("main", "en")]["synctex"] is True
    data = client.get("/api/papers/demo/pdf/en/sync").json()
    paras = data["paras"]
    fills = [paras[f"fill-{i:02d}"] for i in range(12)]
    assert {"intro-01", "intro-04", "abs-01"} <= paras.keys()
    # 段落按顺序排在 PDF 上：（页，栏，顶）单调递增，最后几段到了后面的页
    order = [(p[0], p[6][0][1], p[6][0][2]) for p in fills]
    assert order == sorted(order) and fills[-1][2] >= 2
    # 缓存命中时结果一致
    assert client.get("/api/papers/demo/pdf/en/sync").json() == data
