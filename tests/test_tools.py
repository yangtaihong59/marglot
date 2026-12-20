"""外部命令边界（marglot.tools / ctx.run_tool）：只执行 capabilities 里 exec: 声明过的命令，不经 shell。"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot import tools
from marglot.builtin import BUILTIN
from marglot.ext.builds import compile as builds
from marglot.plugins import Plugin, PluginHost
from marglot.server import create_app

TOOL = Path(__file__).resolve().parents[1]
H = {"X-Paper-Review": "1"}


def test_exec_names_parse():
    assert tools.exec_names(["exec:pdftotext、pdftoppm（仅命令行）", "write:x", "exec:git"]) == {"pdftotext", "pdftoppm", "git"}
    assert tools.exec_names(["exec:latexmk、xelatex（说明，含 make 字样）"]) == {"latexmk", "xelatex"}


def test_no_subprocess_outside_tools():
    """marglot 包里只有 tools.py 能直接用 subprocess（P2：8 个模块的外部命令收拢到这里）。"""
    offenders = []
    for path in sorted((TOOL / "marglot").rglob("*.py")):
        # 随包分发、作为独立进程运行的同步检查脚本不经宿主
        if path.name == "tools.py" or path == TOOL / "marglot" / "ext" / "lang_sync" / "lang_sync.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(n.split(".")[0] in ("subprocess", "os.system") for n in names):
                offenders.append(path.name)
            if isinstance(node, ast.Attribute) and node.attr in ("system", "popen") and \
                    isinstance(node.value, ast.Name) and node.value.id == "os":
                offenders.append(path.name)
    assert offenders == []


def test_builtin_declarations_cover_calls():
    declared = tools.declared()
    assert declared["core"] == ["git", "python"]
    assert declared["figures"] == [] and declared["lang-sync"] == ["python"]
    assert declared["pdf-view"] == []  # PDF 由浏览器里的 pdf.js 渲染，不再调用外部程序
    assert declared["pages"] == ["pdfinfo", "pdftotext"] and declared["evidence"] == ["pdftoppm", "pdftotext"]
    assert "latexmk" in declared["builds"] and "python3" not in tools.exec_names(
        next(p for p in BUILTIN if p.name == "builds").capabilities)


def test_undeclared_command_is_denied():
    with pytest.raises(tools.ToolDenied, match="没有声明"):
        tools.run("pages", ["git", "--version"], timeout=10)
    with pytest.raises(tools.ToolDenied):
        tools.run("nobody", ["pdfinfo", "-v"], timeout=10)
    with pytest.raises(tools.ToolDenied, match="参数列表"):
        tools.run("core", "git --version", timeout=10)
    assert any(r["result"] == "denied" and r["owner"] == "pages" for r in tools.recent())
    assert issubclass(tools.ToolDenied, OSError)  # 原有的 OSError 降级处理照常生效


def test_ctx_run_tool_enforces_capabilities():
    seen = {}

    def setup(ctx):
        seen["ok"] = ctx.run_tool([sys.executable, "-c", "print(41 + 1)"], timeout=30).stdout.strip()
        with pytest.raises(tools.ToolDenied):
            ctx.run_tool(["git", "--version"], timeout=10)

    PluginHost([Plugin("x-tool", "1", "x", setup, capabilities=("exec:python（测试）",))])
    assert seen["ok"] == "42"
    with pytest.raises(tools.ToolDenied):
        PluginHost([Plugin("x-none", "1", "x", lambda ctx: ctx.run_tool(["python3", "-V"], timeout=10))])


def test_build_command_must_be_whitelisted(tmp_path):
    from marglot.config import DocConfig

    class P:
        id = "x"

    (tmp_path / "m").mkdir()
    doc = DocConfig("main", "正文", "manuscript", tmp_path / "m", files={"en": "main.tex"},
                    build={"en": ["python3", "-c", "print(1)"]})
    res = builds.compile_doc(P(), doc, tmp_path / "state")
    assert not res["ok"] and "没有声明外部命令 python3" in res["langs"]["en"]["tail"]


def test_api_lists_declared_tools(cfg, tmp_path):
    data = TestClient(create_app(cfg, "example", tmp_path), base_url="http://127.0.0.1").get("/api/plugins").json()
    assert data["tools"]["declared"]["pages"] == ["pdfinfo", "pdftotext"]
