from __future__ import annotations

import importlib.util
import json
import time
import urllib.request
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))
sys.path.insert(0, str(TOOL / "tests"))

from demo_repo import build_demo  # noqa: E402
from marglot import config as configmod  # noqa: E402
from marglot.document import PaperState  # noqa: E402


def tbl(disable=(), **namespaces) -> dict:
    """测试用的 [plugins] 表：与本机私有 config.toml 一样启用全部内置插件（含公开版默认关闭的），再关掉 disable。"""
    from marglot.builtin import BUILTIN

    off = list(disable)
    return {"enable": [p.name for p in BUILTIN if not p.default and p.name not in off], "disable": off, **namespaces}


@pytest.fixture(scope="session", autouse=True)
def all_plugins_default_host():
    """直接构造 PaperState（不经 create_app）时用的默认插件宿主：与 tbl() 一样启用全部内置插件。

    公开版 config.toml 没有 [plugins]，默认关闭 zh-en-sync 等；测试按插件化之前的完整行为断言，
    公开默认集合由 test_integration.py 单独覆盖。"""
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


# ---- 浏览器端测试共用的夹具（原在 test_ui.py；放在这里，各测试文件不必 import 夹具名）


def post_note(url: str, **fields) -> dict:
    request = urllib.request.Request(url + "api/papers/example/annotations", data=json.dumps(fields).encode(), method="POST",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())


@pytest.fixture(scope="module")
def live_url(cfg, tmp_path_factory):
    """浏览器端测试用的服务（演示稿件，上一轮已提交，另加一条本轮批注）。"""
    import threading

    import uvicorn

    from marglot import gitinfo
    from marglot.ext import diff_rounds
    from marglot.server import create_app, server_config

    app = create_app(cfg, "example", tmp_path_factory.mktemp("ui-state"))
    # 布局测试使用正常的已提交基准，避免“无已提交轮次”的提示条改变顶栏高度。
    paper = cfg.paper("example")
    tags = [tag for tag in diff_rounds.sync_tags_for(paper.manuscript) if gitinfo.resolve(cfg.repo, tag)]
    store = app.state.registry.store("example")
    store.create(para_id="front-01", text="上一轮 UI 测试批注")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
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
