"""插件 block-edit：块的定位、预览、写回（只替换该块）、乐观锁冲突、路径限制，以及不改变正文块的编号与指纹。"""

from __future__ import annotations

import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from conftest import tbl
from marglot.ext.block_edit import body_span, chunks, editable, loose_ends, marker_span, splice
from marglot.server import create_app

H = {"X-Paper-Review": "1"}


@pytest.fixture
def demo(demo_cfg, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    root = demo_cfg.paper("demo").manuscript
    return TestClient(app, base_url="http://127.0.0.1"), root


def row_of(client, pid):
    return next(r for r in client.get("/api/papers/demo/document").json()["rows"] if r.get("id") == pid)


def block(client, row, lang):
    return client.get("/api/papers/demo/blocks", params={"lang": lang, "file": row["cells"][lang]["file"],
                                                         "line": row["cells"][lang]["line"]}).json()


def git_diff(root) -> str:
    return subprocess.run(["git", "-C", str(root), "diff", "-U0", "--", "."], capture_output=True, text=True,
                          check=True).stdout


def test_spans():
    lines = ["\\documentclass{x}\n", "\\begin{document}\n", "\\section{A}\n", "%%¶ a-1\n", "one\n", "\n",
             "%%¶ a-2\n", "two\n"]
    assert body_span(lines, 4, True) == (4, 6, "a-1")      # 编号行
    assert body_span(lines, 3, True) == (2, 3, None)       # 第一个编号行之前的标题
    assert body_span(lines, 1, True) is None               # 导言区不是正文块
    assert marker_span(lines, "a-2", True) == (7, 8)
    assert marker_span(lines, None, True) == (2, 3)
    long = [f"x{i}\n" if i % 5 else "\n" for i in range(80)]
    parts = chunks(long, 0, 80)
    assert parts[0][0] == 0 and parts[-1][1] == 80 and len(parts) > 1
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))
    assert chunks(long, 0, 20) == [(0, 20)]


def test_edit_one_block_only(demo):
    client, root = demo
    row = row_of(client, "intro-01")
    got = block(client, row, "en")
    unit = got["unit"]
    assert unit["kind"] == "body" and unit["id"] == "intro-01" and unit["file"] == "sections/intro.tex"
    assert unit["text"] == "Reviewers read the Chinese and English versions side by side.\n"
    new = unit["text"].replace("side by side", "together")
    preview = client.post("/api/papers/demo/blocks/preview", headers=H,
                          json={"lang": "en", "file": unit["file"], "start": unit["start"], "end": unit["end"], "text": new}).json()
    assert [i["type"] for i in preview["items"]] == ["block"] and "together" in preview["items"][0]["html"]
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": unit["text"], "text": new})
    assert res.status_code == 200, res.text
    assert res.json()["unit"]["text"] == new and set(res.json()["after"]) == {"zh", "en"}
    changed = [line for line in git_diff(root).splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    assert changed == ["-Reviewers read the Chinese and English versions side by side.",
                       "+Reviewers read the Chinese and English versions together."]
    assert "%%¶ intro-01" in (root / "sections/intro.tex").read_text()
    after = row_of(client, "intro-01")
    assert "together" in after["cells"]["en"]["html"] and after["changed"]["en"] == "modified"


def test_zh_side_and_heading(demo):
    client, root = demo
    got = block(client, row_of(client, "intro-02"), "zh")
    assert got["unit"]["file"] == "zh/sections/intro.tex" and "\\begin{equation}" in got["unit"]["text"]
    preview = client.post("/api/papers/demo/blocks/preview", headers=H, json={
        "lang": "zh", "file": got["unit"]["file"], "start": got["unit"]["start"], "end": got["unit"]["end"],
        "text": got["unit"]["text"]}).json()
    assert 'class="math' in preview["items"][0]["html"]
    heading = next(r for r in client.get("/api/papers/demo/document").json()["rows"] if r["type"] == "heading")
    unit = block(client, heading, "en")["unit"]
    assert unit["text"] == "\\section{Introduction}\n"
    preview = client.post("/api/papers/demo/blocks/preview", headers=H, json={
        "lang": "en", "file": unit["file"], "start": unit["start"], "end": unit["end"], "text": "\\section{Intro}\n"}).json()
    assert preview["items"][0]["type"] == "heading" and "Intro" in preview["items"][0]["html"]


def test_conflict_relocate_and_force(demo):
    client, root = demo
    unit = block(client, row_of(client, "intro-04"), "en")["unit"]
    path = root / "sections/intro.tex"
    # 别处插入两行：区间移位，但这一块没变 → 按编号重新定位后照常保存
    path.write_text(path.read_text().replace("side by side.\n", "side by side.\n% extra\n% extra2\n"))
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": unit["text"], "text": "Edited.\n"})
    assert res.status_code == 200 and res.json()["unit"]["start"] == unit["start"] + 2
    # 磁盘上这一块被别人改了 → 409，返回磁盘版本；force 覆盖
    path.write_text(path.read_text().replace("Edited.", "Agent edit."))
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": "Edited.\n", "text": "Mine.\n"})
    assert res.status_code == 409 and res.json()["current"]["text"] == "Agent edit.\n"
    res = client.put("/api/papers/demo/blocks", headers=H,
                     json={"unit": unit, "base": "Edited.\n", "text": "Mine.\n", "force": True})
    assert res.status_code == 200 and "Mine.\n" in path.read_text() and "Agent edit." not in path.read_text()
    # 编号被删：找不到这一块，不能覆盖
    path.write_text(path.read_text().replace("%%¶ intro-04 zh=491c22a3\n", ""))
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": "Mine.\n", "text": "x", "force": True})
    assert res.status_code == 409 and res.json()["current"] is None


def test_guards(demo):
    client, root = demo
    unit = block(client, row_of(client, "intro-01"), "en")["unit"]
    body = {"unit": unit, "base": unit["text"], "text": "x\n"}
    assert client.put("/api/papers/demo/blocks", json=body).status_code == 403          # 没有写请求头
    for bad in ("../../../etc/passwd.tex", "../../outside.tex", "/etc/x.tex"):
        res = client.put("/api/papers/demo/blocks", headers=H, json={**body, "unit": {**unit, "file": bad}})
        assert res.status_code == 400, bad
    (root / "notes.tex").write_text("not referenced\n")                                    # 论文目录内、但本文档没引用
    res = client.put("/api/papers/demo/blocks", headers=H, json={**body, "unit": {**unit, "file": "notes.tex", "kind": "file"}})
    assert res.status_code == 403
    assert client.get("/api/papers/demo/blocks", params={"lang": "en", "file": "notes.tex", "line": 1}).status_code == 404
    assert git_diff(root) == ""


def test_preamble_and_shared_file(demo):
    client, root = demo
    (root / "shared").mkdir()
    (root / "shared/defs.tex").write_text("\\newcommand{\\demoword}{alpha}\n")
    for rel in ("main.tex", "zh/main.tex"):
        p = root / rel
        p.write_text(p.read_text().replace("\\usepackage{amsmath}\n", "\\usepackage{amsmath}\n\\input{shared/defs}\n"))
    p = root / "sections/intro.tex"
    p.write_text(p.read_text().replace("side by side.", "side by side \\demoword."))
    langs = client.get("/api/papers/demo/blocks/preamble").json()["langs"]
    en = langs["en"]
    assert [u["file"] for u in en] == ["main.tex", "shared/defs.tex"]
    assert en[0]["text"].startswith("\\documentclass") and "\\begin{document}" not in en[0]["text"]
    assert not en[0]["shared"] and en[1]["shared"] and langs["zh"][1]["shared"]
    defs = en[1]
    res = client.put("/api/papers/demo/blocks", headers=H,
                     json={"unit": defs, "base": defs["text"], "text": "\\newcommand{\\demoword}{omega}\n"})
    assert res.status_code == 200 and res.json()["shared"]
    assert "omega" in row_of(client, "intro-01")["cells"]["en"]["html"]
    main = en[0]
    res = client.put("/api/papers/demo/blocks", headers=H,
                     json={"unit": main, "base": main["text"], "text": main["text"] + "\\newcommand{\\x}{y}\n"})
    assert res.status_code == 200
    text = (root / "main.tex").read_text()
    assert "\\newcommand{\\x}{y}\n\\begin{document}\n%%¶ title-01" in text


def test_related_shared_table_file(demo):
    client, root = demo
    (root / "shared").mkdir()
    (root / "shared/tab.tex").write_text("\\TDdef{tab-demo}{r1}{1 & 2}\n")
    for rel in ("main.tex", "zh/main.tex"):
        p = root / rel
        p.write_text(p.read_text().replace("\\usepackage{amsmath}\n", "\\usepackage{amsmath}\n\\input{shared/tab}\n"))
    p = root / "sections/intro.tex"
    p.write_text(p.read_text().replace("1 & 2 \\\\", "\\TD{tab-demo}{r1} \\\\"))
    got = block(client, row_of(client, "intro-03"), "en")
    assert [(u["kind"], u["file"], u["shared"]) for u in got["related"]] == [("file", "shared/tab.tex", True)]


def test_ids_and_shas_unchanged(cfg, tmp_path):
    """启用本插件不改变任何正文块的编号与指纹（已读、批注按它们对应段落）。"""
    def shas(table, doc):
        app = create_app(cfg, "example", tmp_path / str(len(table.get("disable", []))), plugin_table=table)
        rows = TestClient(app, base_url="http://127.0.0.1").get("/api/papers/example/document", params={"doc": doc}).json()["rows"]
        return [(r.get("key"), r.get("id"), *(((r.get("cells") or {}).get(lang) or {}).get("sha") for lang in ("zh", "en"))) for r in rows]

    assert shas(tbl(), "main") == shas(tbl(disable=["block-edit"]), "main")


def test_save_triggers_one_debounced_compile(demo_cfg, tmp_path):
    """保存时 compile=1：防抖窗口内两次保存只编一次；编译期间再保存则编完再排一次；没有 build 声明时返回原因。"""
    paper = demo_cfg.paper("demo")
    count = tmp_path / "compiles.txt"
    # 假构建命令：记一行、稍等，便于在编译期间再保存一次
    fake = f"import pathlib, time; p = pathlib.Path({str(count)!r}); p.write_text(p.read_text() + 'x' if p.exists() else 'x'); time.sleep(0.6)"
    (paper.dir / "paper-review.toml").write_text(
        '[[docs]]\nid = "main"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n'
        f'build = {{ en = ["python3", "-c", {json.dumps(fake)}] }}\n', encoding="utf-8")
    app = create_app(demo_cfg, "demo", tmp_path / "state",
                     plugin_table=tbl(builds={"tools": ["python3"]}, **{"block-edit": {"compile_delay": 0.3}}))
    client = TestClient(app, base_url="http://127.0.0.1")

    def save(word):
        unit = block(client, row_of(client, "intro-01"), "en")["unit"]
        res = client.put("/api/papers/demo/blocks", headers=H, json={
            "unit": unit, "base": unit["text"], "text": f"Reviewers read both versions {word}.\n", "compile": True})
        assert res.status_code == 200, res.text
        return res.json()["compile"]

    def wait(state, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            st = client.get("/api/papers/demo/blocks/compile").json()
            if st["state"] == state:
                return st
            time.sleep(0.05)
        raise AssertionError(f"等不到 {state}：{st}")

    assert save("together") == "waiting" and save("jointly") == "waiting"
    wait("running")
    assert save("together") == "queued"
    st = wait("idle")
    assert st["last"]["ok"] and not st["queued"]
    assert count.read_text() == "xx"  # 窗口内的两次保存一次，编译期间的保存再一次

    (paper.dir / "paper-review.toml").unlink()
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state2", plugin_table=tbl()), base_url="http://127.0.0.1")
    assert "未声明编译命令" in save("jointly") and "build" in save("jointly")


def test_save_compiles_only_the_edited_language(demo_cfg, tmp_path):
    """只改中文稿只编中文，只改英文稿只编英文；同一防抖窗口内两侧都改则两侧都编；没编的一侧保留上次结果。"""
    paper = demo_cfg.paper("demo")
    log = tmp_path / "langs.txt"

    def fake(lang):
        code = f"import pathlib; p = pathlib.Path({str(log)!r}); p.write_text((p.read_text() if p.exists() else '') + '{lang}\\n')"
        return ["python3", "-c", code]

    (paper.dir / "paper-review.toml").write_text(
        '[[docs]]\nid = "main"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n'
        f'build = {{ zh = {json.dumps(fake("zh"))}, en = {json.dumps(fake("en"))} }}\n', encoding="utf-8")
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl(builds={"tools": ["python3"]}, **{"block-edit": {"compile_delay": 0.2}}))
    client = TestClient(app, base_url="http://127.0.0.1")

    def save(lang, word):
        unit = block(client, row_of(client, "intro-01"), lang)["unit"]
        res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": unit["text"], "text": word + "\n", "compile": True})
        assert res.status_code == 200, res.text

    def wait_idle():
        end = time.time() + 10
        while time.time() < end:
            st = client.get("/api/papers/demo/blocks/compile").json()
            if st["state"] == "idle" and st["last"]:
                return st
            time.sleep(0.05)
        raise AssertionError("等不到编译结束")

    save("zh", "中文一")
    st = wait_idle()
    assert log.read_text() == "zh\n" and list(st["last"]["langs"]) == ["zh"]
    save("en", "English one")
    while log.read_text() != "zh\nen\n":
        time.sleep(0.05)
    st = wait_idle()
    assert log.read_text() == "zh\nen\n" and sorted(st["last"]["langs"]) == ["en", "zh"]  # 中文沿用上次结果
    save("zh", "中文二")
    save("en", "English two")
    while log.read_text().count("\n") < 4:
        time.sleep(0.05)
    wait_idle()
    assert log.read_text() == "zh\nen\nzh\nen\n"


def test_auto_compile_retries_when_document_is_busy():
    """同一文档正被别处编译（run 返回 busy）时不丢请求，过一个防抖窗口重试。"""
    from marglot.ext.block_edit import AutoCompile

    auto = AutoCompile(0.05)
    calls = []

    def run(langs):
        calls.append(langs)
        return {"skipped": True, "busy": True} if len(calls) == 1 else {"ok": True, "finished_at": "t"}

    assert auto.request(("p", "d"), run, ["zh"]) == "waiting"
    end = time.time() + 5
    while time.time() < end and auto.status(("p", "d"))["state"] != "idle":
        time.sleep(0.02)
    assert calls == [["zh"], ["zh"]] and auto.status(("p", "d"))["last"]["ok"]


def test_preview_relocates_and_keeps_figures(demo):
    """预览按编号重新定位（别处插行后不会渲染错块），图片与页面上一致，且不改文档的图片登记。"""
    client, root = demo
    (root / "fig.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    path = root / "sections/intro.tex"
    path.write_text(path.read_text() + "%%¶ fig-01\n\\begin{figure}\\includegraphics{fig}\\caption{A}\\end{figure}\n")
    row = row_of(client, "fig-01")
    unit = block(client, row, "en")["unit"]
    path.write_text(path.read_text().replace("%%¶ intro-01", "extra\n\nlines\n\n%%¶ intro-01", 1))
    got = client.post("/api/papers/demo/blocks/preview", headers=H, json=unit)
    assert got.status_code == 200 and [i["html"] for i in got.json()["items"]] == [row["cells"]["en"]["html"]]
    assert "fig-img" in row["cells"]["en"]["html"]
    gone = client.post("/api/papers/demo/blocks/preview", headers=H, json={**unit, "id": "nope"})
    assert gone.status_code == 409


def cut(text):
    return [text[a:b] for _, a, b in editable(text)]


@pytest.mark.parametrize("text, parts", [
    ("Plain.\n\n", ["Plain.\n\n"]),                                                       # 没有边界：一个字节都不动
    ("Text.\n\\end{abstract}\n\n\\begin{IEEEkeywords}\n\n", ["Text.\n"]),                 # 摘要
    ("\nwords.\n\\end{IEEEkeywords}\n\n\\input{sections/a}\n\n", ["\nwords.\n"]),        # 关键词，后面是各节的 \\input
    ("Text. \\end{abstract}\n", ["Text. "]),                                              # 正文与 \\end 同一行
    ("\\begin{foo}[t]{x}\n% note\n\nText.\n", ["Text.\n"]),                               # 参数、相邻的注释与空行
    ("Text.\n\n% note\n\\end{foo} % tail\n", ["Text.\n"]),
    ("A\n\\begin{equation}\nx\n\\end{equation}\nB\n", ["A\n\\begin{equation}\nx\n\\end{equation}\nB\n"]),
    ("A\n\\begin{itemize}\n\\item x\n\\end{itemize}\n\\end{foo}\n", ["A\n\\begin{itemize}\n\\item x\n\\end{itemize}\n"]),
    ("A % \\end{foo}\n% \\begin{foo}\nB\n", ["A % \\end{foo}\n% \\begin{foo}\nB\n"]),          # 注释里的不算
    ("A\\\\begin{foo}\n", ["A\\\\begin{foo}\n"]),                                            # 换行 \\\\ 后面的字
    ("\\begin{verbatim}\n\\end{foo} %\n\\end{verbatim}\n\\end{bar}\n",
     ["\\begin{verbatim}\n\\end{foo} %\n\\end{verbatim}\n"]),
    ("A\n\\begin{foo}\nB\n\\begin{bar}\nC\n", ["A\n", "B\n", "C\n"]),                       # 边界在中间：分段
    ("A\n\\begin{table}[t]\n\\centering\\small\n\\renewcommand{\\arraystretch}{1.1}\n", ["A\n"]),
    ("\\bibliography{refs}\n\\end{document}\n", ["\\bibliography{refs}\n"]),                 # 整块都是命令：仍可编辑
])
def test_loose_boundaries_stay_outside(text, parts):
    assert cut(text) == parts
    assert not any(loose_ends(p) for p in parts)
    for _, a, b in editable(text):
        assert splice(text, (a, b), text[a:b]) == text


def test_splice_keeps_outside():
    text = "One. \\end{abstract}\nrest\n"
    span = editable(text)[0][1:]
    assert splice(text, span, "Two.") == "Two.\\end{abstract}\nrest\n"
    assert splice(text, span, "Two. % why") == "Two. % why\n\\end{abstract}\nrest\n"           # 行尾注释不能吞掉 \\end
    assert splice("a\nb\n", (0, 2), "x") == "x\nb\n"


def abstract_demo(root):
    """两种语言各加一段摘要与关键词，环境边界跨着编号行。"""
    for rel, text, words in (("main.tex", "We study it.", "alpha, beta."), ("zh/main.tex", "本文研究它。", "甲，乙。")):
        p = root / rel
        p.write_text(p.read_text().replace("\\begin{document}\n", "\\begin{document}\n\\begin{abstract}\n%%¶ sum-01\n" + text
                     + "\n\\end{abstract}\n\n\\begin{IEEEkeywords}\n\n%%¶ sum-02\n" + words + "\n% keep\n\\end{IEEEkeywords}\n\n", 1))


def test_abstract_and_keywords(demo):
    client, root = demo
    abstract_demo(root)
    for lang, rel, text, words in (("en", "main.tex", "We study it.\n", "alpha, beta.\n"),
                                   ("zh", "zh/main.tex", "本文研究它。\n", "甲，乙。\n")):
        for bid, want in (("sum-01", text), ("sum-02", words)):
            unit = block(client, row_of(client, bid), lang)["unit"]
            path = root / rel
            before = path.read_bytes()
            assert unit["text"] == want and unit["id"] == bid
            assert "".join(path.read_text().splitlines(True)[unit["start"] - 1:unit["end"] - 1]) == want
            res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": want, "text": want})
            assert res.status_code == 200 and path.read_bytes() == before
            new = want.replace(want[0], "Z" + want[0], 1)
            shown = client.post("/api/papers/demo/blocks/preview", headers=H, json={**unit, "text": new}).json()["items"]
            assert len(shown) == 1 and "Z" in shown[0]["html"]
            res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": want, "text": new})
            assert res.status_code == 200 and res.json()["unit"]["text"] == new
            assert path.read_bytes() == before.replace(want.encode(), new.encode(), 1)


def test_old_draft_cannot_duplicate_boundaries(demo):
    client, root = demo
    abstract_demo(root)
    path = root / "main.tex"
    unit = block(client, row_of(client, "sum-01"), "en")["unit"]
    before = path.read_bytes()
    # 升级前打开的编辑器：没有 part，草稿里还带着 \\end{abstract} 与下一个 \\begin
    old = {k: v for k, v in unit.items() if k != "part"}
    base = "We study it.\n\\end{abstract}\n\n\\begin{IEEEkeywords}\n\n"
    body = {"unit": old, "base": base, "text": base.replace("it", "that")}
    res = client.put("/api/papers/demo/blocks", headers=H, json=body)
    assert res.status_code == 409 and res.json()["current"]["text"] == "We study it.\n"
    res = client.put("/api/papers/demo/blocks", headers=H, json={**body, "force": True})
    assert res.status_code == 422 and "\\end{abstract}" in res.json()["detail"]
    assert path.read_bytes() == before


def test_parts_of_one_block(demo):
    client, root = demo
    path = root / "sections/intro.tex"
    path.write_text(path.read_text() + "\n%%¶ intro-90\nFirst.\n\\begin{itemize}\n\\item one\n%%¶ intro-91\n\\item two\n\\end{itemize}\n")
    got = client.get("/api/papers/demo/blocks", params={"lang": "en", "file": "sections/intro.tex",
                     "line": path.read_text().splitlines().index("%%¶ intro-90") + 1}).json()
    assert [u["text"] for u in got["units"]] == ["First.\n", "\\item one\n"] and got["unit"] == got["units"][0]
    second = got["units"][1]
    assert "".join([second["around"][0], second["text"], second["around"][1]]) == "First.\n\\begin{itemize}\n\\item one\n"
    before = path.read_text()
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": second, "base": second["text"], "text": "\\item 1\n"})
    assert res.status_code == 200 and path.read_text() == before.replace("\\item one\n", "\\item 1\n")
    # 清空一段后，另一段仍按原来的序号找得到
    first = got["units"][0]
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": first, "base": "First.\n", "text": ""})
    assert res.status_code == 200
    res = client.put("/api/papers/demo/blocks", headers=H, json={"unit": second, "base": "\\item 1\n", "text": "\\item one\n"})
    assert res.status_code == 200 and path.read_text() == before.replace("First.\n", "")


def test_preview_marks_revisions(demo):
    """给了对比基准时每条带 diff，与保存后页面“对比”给出的完全相同；删空的段由 gone 条目带出整段。"""
    client, root = demo
    row = row_of(client, "intro-01")
    unit = block(client, row, "en")["unit"]
    base = client.get("/api/papers/demo/document").json()["header"]["base"]["commit"]
    ask = lambda text, **kw: client.post("/api/papers/demo/blocks/preview", headers=H,  # noqa: E731
                                         json={**unit, "text": text, "keys": [row["key"]], **kw}).json()["items"]
    new = unit["text"].replace("side by side", "together")
    assert "diff" not in ask(new)[0]
    got = ask(new, base=base)[0]
    assert '<del class="d">side by side</del><ins class="d">together</ins>' in got["diff"] and "<ins" not in got["html"]
    assert ask(unit["text"], base=base)[0]["diff"] is None                      # 没改：不标
    gone = [i for i in ask("", base=base) if i.get("diff")]
    assert len(gone) == 1 and gone[0]["diff"].startswith('<del class="d">Reviewers') and not gone[0]["html"]
    client.put("/api/papers/demo/blocks", headers=H, json={"unit": unit, "base": unit["text"], "text": new})
    assert row_of(client, "intro-01")["diff"]["en"] == got["diff"]
    assert client.post("/api/papers/demo/blocks/preview", headers=H, json={**unit, "text": new, "base": "-x"}).status_code == 400
