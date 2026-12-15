# SPDX-License-Identifier: MPL-2.0

"""用临时路径验证隔离，不探测用户的配置文件。"""

import os
from pathlib import Path

from marglot import plugin_settings, update_check
from marglot.ext.evidence.data import Graph
from marglot.ext.evidence.evidence import EvidenceStore
from marglot.ext.style_memory import memory


def test_user_config_is_per_test(cfg, tmp_path):
    home = Path.home()
    xdg = Path(os.environ["XDG_CONFIG_HOME"])
    assert home.is_relative_to(tmp_path)
    assert xdg.is_relative_to(tmp_path)
    config = xdg / "marglot"
    assert plugin_settings.settings_path(cfg).parent == config / "plugins"
    assert update_check.prefs_path() == config / "settings.json"
    assert update_check.cache_path().is_relative_to(tmp_path)
    assert memory.paths(None, None)["global"] == config / "writing-style.yaml"

    config.mkdir(parents=True)
    (config / "roots.toml").write_text('[demo]\nexp = "~/results"\n', encoding="utf-8")
    graph = Graph(EvidenceStore(tmp_path / "demo", paper_id="demo"))
    assert graph.resolve("exp", "a.csv") == home / "results/a.csv"
