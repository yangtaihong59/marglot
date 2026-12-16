from __future__ import annotations

import importlib.util
import json
import os
import re
import time
import urllib.request
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))
sys.path.insert(0, str(TOOL / "tests"))

from demo_repo import build_demo  # noqa: E402
from marglot import config as configmod  # noqa: E402
from marglot.document import PaperState  # noqa: E402


def isolate_config(patch, home):
    patch.setenv("HOME", str(home))
    patch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    patch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    patch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    patch.setenv("MARGLOT_NO_UPDATE_CHECK", "1")


def pytest_configure(config):
    # 收集测试和启动模块级服务都早于函数夹具。LiveApp 在构造时就固定了插件文件路径。
    home = tempfile.TemporaryDirectory(prefix="marglot-home-")
    config.add_cleanup(home.cleanup)
    patch = pytest.MonkeyPatch()
    config.add_cleanup(patch.undo)
    # 保留已安装的浏览器，否则换 HOME 会让 Playwright 跳过界面测试。
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        if sys.platform == "darwin":
            cache = Path.home() / "Library/Caches"
        patch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    isolate_config(patch, Path(home.name))


@pytest.fixture(autouse=True)
def isolated_user_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    isolate_config(monkeypatch, home)


def page_plugins(html: str) -> list[str]:
    """页面 meta marglot-plugins 里的插件清单（前端按它决定启用哪些应用与文档扩展）。"""
    return re.search(r'<meta name="marglot-plugins" content="([^"]*)"', html)[1].split()


def tbl(disable=(), **namespaces) -> dict:
    """测试用的 [plugins] 表：启用全部内置插件，再关掉 disable 指定的插件。"""
    from marglot.builtin import BUILTIN

    off = list(disable)
    return {"enable": [p.name for p in BUILTIN if not p.default and p.name not in off], "disable": off, **namespaces}


@pytest.fixture(scope="session", autouse=True)
def all_plugins_default_host():
    """直接构造 PaperState（不经 create_app）时用的默认插件宿主：与 tbl() 一样启用全部内置插件。

    示例配置的默认插件集合由 test_integration.py 单独覆盖。"""
    from marglot import document
    from marglot.builtin import BUILTIN
    from marglot.plugins import PluginHost, available_plugins

    saved = document._DEFAULT_HOST
    table = tbl()
    document._DEFAULT_HOST = PluginHost(available_plugins(BUILTIN, table), table)
    yield
    document._DEFAULT_HOST = saved


@pytest.fixture(scope="session")
def cfg_path(tmp_path_factory):
    """虚构稿件仓库的配置文件（临时 Git 仓库，含同步标签、单侧段落、插图、表格与 PDF 页数）。"""
    return build_demo(tmp_path_factory.mktemp("demo-repo"))


@pytest.fixture(scope="session")
def cfg(cfg_path):
    return configmod.load(cfg_path)


DEMO_REPO = TOOL / "tests" / "fixtures" / "demo-repo"


@pytest.fixture
def demo_cfg(tmp_path):
    """固定的虚构稿件仓库（tests/fixtures/demo-repo 的临时副本，含一次 Git 提交）与只登记 demo 一篇的配置。

    断言论文清单、中英对齐时用它，不受主 checkout 里用户稿件的状态（新论文目录、未同步段落）影响。"""
    repo = tmp_path / "demo-repo"
    shutil.copytree(DEMO_REPO, repo)
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-qm", "demo"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    config = tmp_path / "config.toml"
    config.write_text(f'repo = "{repo}"\n[[papers]]\nid = "demo"\nname = "示例论文"\ndir = "2026-demo-paper"\n'
                      'manuscript = "manuscript-ieee"\n', encoding="utf-8")
    return configmod.load(config)


@pytest.fixture(scope="session")
def state_root(tmp_path_factory):
    # 测试从不写真实的 paper-session/review/：批注库与预览缓存都放临时目录。
    return tmp_path_factory.mktemp("paper-review-state")


@pytest.fixture(scope="session")
def built(cfg, state_root):
    """演示稿件的正文渲染结果（会话内只构建一次）。"""
    result = {}
    for paper in cfg.papers:
        state = PaperState(paper, cfg.repo, paper.state_dir(state_root))
        result[paper.id] = (paper, state, state.get())
    return result


@pytest.fixture(scope="session")
def sync_tool(cfg):
    from marglot.ext.zh_en_sync import tool_path

    path = tool_path(cfg.papers[0], cfg.repo)
    spec = importlib.util.spec_from_file_location("zh_en_sync_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass 需要在 sys.modules 中找到所在模块
    spec.loader.exec_module(module)
    return module


# ---- 浏览器端测试共用的夹具与函数


def serve(app):
    """在本机随机端口起服务，返回 (server, thread, url)；用完置 server.should_exit 并 join。"""
    import threading

    import uvicorn

    from marglot.server import server_config

    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return server, thread, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"


def wait_until(page, js: str, tries: int = 100) -> None:
    """页面的 CSP 不允许 eval，wait_for_function 用不了：改为轮询 evaluate。"""
    for _ in range(tries):
        if page.evaluate(js):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"等不到：{js}")



def single_doc_layout(ctx, pid: str) -> None:
    """让浏览器 context 从只有一个阅读窗口（w1）的布局开始，测窗口操作时窗口编号不受默认版面影响；
    默认版面（左目录、右阅读，test_ui_shell.py::test_default_layout_toc_left_doc_right）另测。已有布局记录时不覆盖。"""
    state = {"version": 2, "active": 1, "nextId": 2, "windows": {"w1": {"app": "doc", "state": {"pid": pid, "doc": "main"}}},
             "workspaces": {"1": {"tree": {"win": "w1"}, "floats": [], "focus": "w1", "fullscreen": None, "paper": pid}}}
    ctx.add_init_script("try { if (!localStorage.getItem('paper-review:tiling')) "
                        f"localStorage.setItem('paper-review:tiling', {json.dumps(json.dumps(state))}); }} catch {{}}")


def setup_rich_demo(ms: Path) -> None:
    """在 demo 稿件（tests/fixtures/demo-repo）上加补充材料、扩展结果（xr 跨文档引用）与一张被引用的图：
    测引用开窗、跨文档引用与多文档窗口时用。全部内容为虚构。"""
    from test_xr import setup_xr, write

    setup_xr(ms)
    for lang_dir, (see, cap) in ((ms, ("See Fig.", "A demo figure.")), (ms / "zh", ("见图", "示例图。"))):
        intro = lang_dir / "sections" / "intro.tex"
        fig = (f"%%¶ intro-fig\n{see}~\\ref{{fig:demo}}.\n%%¶ fig-01\n"
               f"\\begin{{figure}}[!t]\n\\centering\n\\caption{{{cap}}}\n\\label{{fig:demo}}\n\\end{{figure}}\n")
        write(intro, intro.read_text(encoding="utf-8").replace("%%¶ intro-04", fig + "%%¶ intro-04", 1))
        aux = lang_dir / "build" / "main.aux"
        write(aux, aux.read_text(encoding="utf-8") + "\\newlabel{fig:demo}{{1}{1}{Demo}{figure.1}{}}\n")
    write(ms / "extended" / "extended_results.tex",
          "\\documentclass{article}\n\\begin{document}\n\\input{extended/ch1}\n\\end{document}\n")
    write(ms / "extended" / "ch1.tex", "\\section{Extra}\n\\label{sec-e}\nExtended results, all fictional.\n")
    write(ms.parent / "paper-review.toml",
          '[[docs]]\nid = "main"\nkind = "manuscript"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n\n'
          '[[docs]]\nid = "supp"\nkind = "supplement"\nroot = "manuscript-ieee"\nzh = "zh/supplementary.tex"\n'
          'en = "supplementary.tex"\n\n[[docs]]\nid = "extended"\nname = "扩展结果"\nkind = "attachment"\n'
          'root = "manuscript-ieee"\nen = "extended/extended_results.tex"\nbuild_dir = "../build/extended"\n')


@pytest.fixture
def rich_url(demo_cfg, tmp_path):
    """demo 稿件加补充材料、扩展结果与图引用（setup_rich_demo）的服务，论文编号 demo。"""
    from marglot.server import create_app

    setup_rich_demo(demo_cfg.papers[0].manuscript)
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def post_note(url: str, **fields) -> dict:
    request = urllib.request.Request(url + "api/papers/example/annotations", data=json.dumps(fields).encode(), method="POST",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())


@pytest.fixture(scope="module")
def live_url(cfg, tmp_path_factory):
    """浏览器端测试用的服务（演示稿件，上一轮已提交，另加一条本轮批注）。"""
    from marglot import gitinfo
    from marglot.ext import diff_rounds
    from marglot.server import create_app

    app = create_app(cfg, "example", tmp_path_factory.mktemp("ui-state"))
    # 布局测试使用正常的已提交基准，避免“无已提交轮次”的提示条改变顶栏高度。
    paper = cfg.paper("example")
    tags = [tag for tag in diff_rounds.sync_tags_for(paper.manuscript) if gitinfo.resolve(cfg.repo, tag)]
    store = app.state.registry.store("example")
    store.create(para_id="front-01", text="上一轮 UI 测试批注")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    server, thread, url = serve(app)
    post_note(url, para_id="intro-02", lang="zh", category="措辞", text="UI 测试批注")
    yield url
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    """浏览器端测试共用的 chromium（没有 playwright 或 chromium 时跳过）。"""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - 没有可用的 chromium 时跳过
            pytest.skip(f"chromium 不可用：{exc}")
        yield instance
        instance.close()


def sentence_quotes(url: str, need: int, exclude: set[str]) -> tuple[str, list[str]]:
    """找一个中文段落，取其中 need 个不含数学式与交叉引用、且在段内唯一的句子开头作为引文。"""
    doc = json.loads(urllib.request.urlopen(url + "api/papers/example/document", timeout=60).read())
    notes = json.loads(urllib.request.urlopen(url + "api/papers/example/annotations", timeout=60).read())["annotations"]
    used = exclude | {n["para_id"] for n in notes}
    for row in doc["rows"]:
        if row.get("type") != "block" or row.get("kind") != "para" or not row.get("zh") or row["id"] in used:
            continue
        html = row["zh"]["html"]
        plain = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", html))
        quotes = []
        for part in html.split("。"):
            if 'class="math' in part or "<a " in part:
                continue
            text = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", part)).lstrip("，；：、（）")
            if len(text) >= 12 and plain.count(text[:8]) == 1:
                quotes.append(text[:8])
        if len(quotes) >= need:
            return row["id"], quotes[:need]
    raise AssertionError("找不到含足够多独立句子的段落")


@pytest.fixture(scope="module")
def live(cfg, tmp_path_factory):
    yield from _review_session(cfg, tmp_path_factory)


@pytest.fixture
def fresh_review(cfg, tmp_path_factory):
    """筛选用例需要一条仍然待确认的批注，不复用其他用例已接受的对话串。"""
    yield from _review_session(cfg, tmp_path_factory)


def _review_session(cfg, tmp_path_factory):
    """example：一条上一轮待确认并提交的批注（旧轮）+ 一条本轮批注，同一段内两句引文。"""
    from marglot import gitinfo
    from marglot.ext import diff_rounds
    from marglot.server import create_app

    app = create_app(cfg, "example", tmp_path_factory.mktemp("tiling-review-state"))
    store = app.state.registry.store("example")
    tags = [tag for tag in diff_rounds.sync_tags_for(cfg.paper("example").manuscript) if gitinfo.resolve(cfg.repo, tag)]
    server, thread, url = serve(app)
    pid, quotes = sentence_quotes(url, 2, set())
    old = store.create(para_id=pid, lang="zh", quote=quotes[0], text="旧轮次待确认批注", tags=["措辞"])
    store.reply(old["id"], "replied", "已改")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    new = store.create(para_id=pid, lang="zh", quote=quotes[1], text="本轮批注")
    yield url, pid, old["id"], new["id"], store
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def core(browser):
    """只载入 wm-core.js 与 wm-keys.js 的空白页（不需要服务）。"""
    page = browser.new_page()
    page.set_content("<!doctype html><html><body><input id='i'><div id='d' tabindex='0'></div></body></html>")
    page.add_script_tag(path=str(TOOL / "static" / "shell" / "wm-core.js"))
    page.add_script_tag(path=str(TOOL / "static" / "shell" / "wm-keys.js"))
    yield page
    page.close()
