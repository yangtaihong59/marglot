from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))
sys.path.insert(0, str(TOOL / "tests"))

from demo_repo import build_demo  # noqa: E402
from paper_review import config as configmod  # noqa: E402
from paper_review.document import PaperState  # noqa: E402


@pytest.fixture(scope="session")
def cfg_path(tmp_path_factory):
    """虚构稿件仓库的配置文件（临时 Git 仓库，含同步标签、单侧段落、插图、表格与 PDF 页数）。"""
    return build_demo(tmp_path_factory.mktemp("demo-repo"))


@pytest.fixture(scope="session")
def cfg(cfg_path):
    return configmod.load(cfg_path)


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
    path = cfg.papers[0].sync_tool
    spec = importlib.util.spec_from_file_location("zh_en_sync_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass 需要在 sys.modules 中找到所在模块
    spec.loader.exec_module(module)
    return module
