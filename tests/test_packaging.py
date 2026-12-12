# SPDX-License-Identifier: MPL-2.0

"""打包与安装后的行为：doctor 的输出与退出码、资源定位、无 config.toml 时的默认值、pyproject 的包清单。"""

from __future__ import annotations

import json
import stat
import tomllib
from pathlib import Path

import pytest

from marglot import __version__, cli, doctor
from marglot import config as configmod
from marglot import server

TOOL = Path(__file__).resolve().parents[1]
FAKE_COMMANDS = ("git", "latexmk", "xelatex", "pdflatex", "bibtex", "biber", "pdfinfo", "pdftoppm", "pdftotext")


def fake_path(tmp_path: Path, names) -> str:
    """只含给定命令（打印一行假版本）的 PATH 目录。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in names:
        script = bin_dir / name
        script.write_text(f"#!/bin/sh\necho '{name} fake 1.2.3'\n", encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(bin_dir)


def run_doctor(capsys, *flags):
    code = cli.main(["doctor", *flags])
    return code, capsys.readouterr().out


def test_doctor_json_with_everything_present(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", fake_path(tmp_path, FAKE_COMMANDS))
    code, out = run_doctor(capsys, "--json")
    data = json.loads(out)
    assert code == 0 and data["ok"] is True and data["missing_required"] == []
    rows = {r["name"]: r for r in data["checks"]}
    assert {"python", "fastapi", "uvicorn", "PyYAML", "git", "latexmk", "pdfinfo", "playwright"} <= set(rows)
    for row in rows.values():
        assert set(row) == {"name", "required", "purpose", "found", "version", "install"}
        assert set(row["install"]) == {"linux", "macos", "windows"}
    assert rows["git"]["found"] and rows["git"]["version"] == "git fake 1.2.3"
    assert rows["git"]["required"] and not rows["latexmk"]["required"]


def test_doctor_missing_required_command_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", fake_path(tmp_path, ()))  # 空 PATH：git 与全部可选命令都缺
    code, out = run_doctor(capsys, "--json")
    data = json.loads(out)
    assert code == 1 and data["ok"] is False and data["missing_required"] == ["git"]
    rows = {r["name"]: r for r in data["checks"]}
    assert not rows["git"]["found"] and rows["git"]["version"] == ""
    assert not rows["pdfinfo"]["found"] and not rows["pdfinfo"]["required"]


def test_doctor_missing_optional_only_succeeds(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", fake_path(tmp_path, ("git",)))
    code, out = run_doctor(capsys)
    assert code == 0
    assert "必需项齐全" in out and "安装 latexmk：" in out and "安装 git" not in out


def test_doctor_missing_required_package_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", fake_path(tmp_path, ("git",)))
    real = doctor.importlib.util.find_spec
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda name: None if name == "yaml" else real(name))
    code, out = run_doctor(capsys)
    assert code == 1 and "必需项缺失：PyYAML" in out


def test_doctor_is_a_declared_tool_owner():
    from marglot import tools

    assert "git" in tools.allowed("doctor") and "pdfinfo" in tools.allowed("doctor")


def test_resources_are_found_in_source_tree():
    assert server.STATIC_DIR == TOOL / "static"
    assert (server.STATIC_DIR / "index.html").is_file()
    assert (server.STATIC_DIR / "vendor" / "katex" / "katex.min.js").is_file()


def test_load_without_config_uses_cwd(tmp_path, monkeypatch):
    """已安装时包内没有 config.toml：不给 --config 用内置默认值，仓库根取 --repo，再不给取当前目录。"""
    monkeypatch.setattr(configmod, "DEFAULT_CONFIG", tmp_path / "absent" / "config.toml")
    monkeypatch.chdir(tmp_path)
    cfg = configmod.load()
    assert cfg.repo == tmp_path.resolve() and cfg.port == 8790 and cfg.host == "127.0.0.1"
    other = tmp_path / "repo"
    other.mkdir()
    assert configmod.load(repo=other).repo == other.resolve()
    with pytest.raises(FileNotFoundError):
        configmod.load(tmp_path / "nope.toml")


def test_pyproject_lists_every_package_and_static_dir():
    project = tomllib.loads((TOOL / "pyproject.toml").read_text(encoding="utf-8"))
    listed = set(project["tool"]["setuptools"]["packages"])
    found = {".".join(p.parent.relative_to(TOOL).parts) for p in [*(TOOL / "marglot").rglob("__init__.py"),
                                                                  *(TOOL / "paper_review").rglob("__init__.py")]}
    found |= {"marglot.static", *("marglot.static." + ".".join(d.relative_to(TOOL / "static").parts)
                                  for d in (TOOL / "static").rglob("*") if d.is_dir())}
    assert found == listed
    assert project["project"]["scripts"]["marglot"] == "marglot.cli:main"
    assert "version" in project["project"]["dynamic"] and __version__
