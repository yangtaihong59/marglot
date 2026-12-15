# SPDX-License-Identifier: MPL-2.0

"""init-config：预览、写入与论文仓库配置的查找顺序。"""

from __future__ import annotations

import json
import tomllib

import pytest

from marglot import cli
from marglot import config as configmod
from marglot.builtin import BUILTIN, PRESETS
from marglot.init_config import render


@pytest.mark.parametrize("preset", ["minimal", "default"])
def test_preset_contents_and_enabled_plugins(preset, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(configmod, "DEFAULT_CONFIG", tmp_path / "missing.toml")
    monkeypatch.chdir(tmp_path)
    text = render(preset)
    data = tomllib.loads(text)
    assert data["repo"] == "."
    assert data["plugins"]["enable"] == list(PRESETS[preset])
    assert set(PRESETS) == {"default", "minimal"} and PRESETS["minimal"] == ()
    for plugin in BUILTIN:
        if not plugin.default:
            mark = "x" if plugin.name in PRESETS[preset] else " "
            assert f"[{mark}] {plugin.name}：{plugin.summary}" in text
            assert all(cap in text for cap in plugin.capabilities)

    assert cli.main(["init-config", "--preset", preset, "--write"]) == 0
    capsys.readouterr()
    assert cli.main(["plugins", "--json"]) == 0
    enabled = set(json.loads(capsys.readouterr().out)["enabled"])
    assert enabled == {p.name for p in BUILTIN if p.default} | set(PRESETS[preset])


@pytest.mark.parametrize(("alias", "preset"), [("author", "default"), ("basic", "minimal")])
def test_legacy_preset_alias(alias, preset, tmp_path, capsys):
    assert cli.main(["init-config", "--repo", str(tmp_path), "--preset", alias]) == 0
    assert capsys.readouterr().out == render(preset)


def test_init_config_previews_then_writes_once(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(configmod, "DEFAULT_CONFIG", tmp_path / "missing.toml")
    path = tmp_path / "marglot.toml"
    args = ["init-config", "--repo", str(tmp_path)]
    assert cli.main(args) == 0
    preview = capsys.readouterr().out
    assert tomllib.loads(preview)["plugins"]["enable"] == list(PRESETS["default"])
    assert "[x] block-edit" in preview and not path.exists()
    assert cli.main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == preview
    assert cli.main(["init-config", "--repo", str(tmp_path), "--write"]) == 2
    assert path.read_text(encoding="utf-8") == preview


def test_config_precedence(tmp_path, monkeypatch):
    default = tmp_path / "config.toml"
    monkeypatch.setattr(configmod, "DEFAULT_CONFIG", default)
    repo = tmp_path / "repo"
    repo.mkdir()
    local = repo / "marglot.toml"
    local.write_text('[plugins]\nenable = ["block-edit"]\n', encoding="utf-8")
    assert configmod.load(repo=repo).path == local
    monkeypatch.chdir(repo)
    cfg = configmod.load()
    assert cfg.path == local and cfg.repo == repo
    assert cfg.extra["plugins"]["enable"] == ["block-edit"]
    with pytest.raises(FileNotFoundError):
        configmod.load(default)
    default.write_text('repo = "."\n', encoding="utf-8")
    assert configmod.load(repo=repo).path == default
    assert configmod.load(local).repo == repo
