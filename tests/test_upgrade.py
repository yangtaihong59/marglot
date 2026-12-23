"""用 file:// 裸库和临时安装验收，禁止 Git 使用网络协议。"""

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path
from site import getsitepackages

import pytest

from marglot import cli, mcp, upgrade

TOOL = Path(__file__).resolve().parents[1]
PDF = "static/shell/apps/pdf.js"


def run(cwd, *args, check=True):
    return subprocess.run(args, cwd=cwd, text=True, input="", capture_output=True, check=check, timeout=120)


def git(repo, *args):
    return run(repo, "git", *args).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for key, value in dict(GIT_ALLOW_PROTOCOL="file", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                           GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
                           PIP_NO_INDEX="1", PIP_NO_BUILD_ISOLATION="0", PIP_DISABLE_PIP_VERSION_CHECK="1",
                           PIP_NO_CACHE_DIR="1", PIPX_HOME=str(tmp_path / "pipx")).items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    src = tmp_path / "src"
    src.mkdir()
    for name in ("marglot", "paper_review", "static"):
        shutil.copytree(TOOL / name, src / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in (".gitignore", "pyproject.toml", "README.md"):
        shutil.copy(TOOL / name, src)
    (src / "CHANGELOG.md").write_text("# 更新日志\n## 已发布\n")
    git(src, "init", "-q", "-b", "main")
    git(src, "add", ".")
    git(src, "commit", "-qm", "base")
    bare = tmp_path / "remote.git"
    git(tmp_path, "clone", "--bare", str(src), str(bare))
    clone = tmp_path / "本地 克隆"
    git(tmp_path, "clone", bare.as_uri(), str(clone))
    return clone


def publish(repo, *, bump=True):
    src = repo.parent / "src"
    (src / PDF).write_text("// Safari\n")
    if bump:
        (src / "marglot/__init__.py").write_text('__version__ = "9.0.1"\n')
    (src / "CHANGELOG.md").write_text("# 更新日志\n## 新版\n- **[PDF 阅读器](./pdf)**。修复细节\n## 已发布\n")
    git(src, "commit", "-qam", "fix")
    git(src, "push", (repo.parent / "remote.git").as_uri(), "main")
    return git(src, "rev-parse", "HEAD")


@pytest.fixture
def local(repo, monkeypatch):
    source = upgrade.Installation("9.0.0", "pipx", repo)
    monkeypatch.setattr(upgrade, "installation", lambda: source)
    return repo


def test_check_uses_temporary_refs_and_does_not_install(local, capsys):
    assert cli.main(["upgrade", "--check"]) == 0
    assert "已是最新" in capsys.readouterr().out
    old = git(local, "rev-parse", "HEAD")
    target = publish(local)
    index = (local / ".git/index").read_bytes()
    assert cli.main(["upgrade", "--check", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["commits"] == 1 and data["head"] == old and data["commit"] == target
    assert data["changelog"] == ["新版", "PDF 阅读器"] and data["target"] == "9.0.1"
    assert git(local, "rev-parse", "HEAD") == git(local, "rev-parse", "@{u}") == old
    assert not (local / ".git/FETCH_HEAD").exists()
    assert (local / ".git/index").read_bytes() == index
    assert run(local, "git", "cat-file", "-e", target, check=False).returncode != 0


def test_dirty_stops_even_with_yes(local, capsys):
    old = git(local, "rev-parse", "HEAD")
    publish(local)
    (local / PDF).write_text("patch")
    git(local, "add", PDF)
    (local / "README.md").write_text("local")
    (local / "my file").write_text("untracked")
    before = git(local, "status", "--porcelain")
    assert cli.main(["upgrade", "--yes"]) == 2
    error = capsys.readouterr().err
    assert f"{PDF}（{upgrade.OVERLAP}）" in error and error.count(upgrade.OVERLAP) == 1
    assert "README.md" in error and "'my file'" in error and "restore --source=HEAD" in error
    assert "stash push -u" in error and "stash pop" in error
    assert git(local, "rev-parse", "HEAD") == old and not git(local, "stash", "list")
    assert git(local, "status", "--porcelain") == before and (local / PDF).read_text() == "patch"


def test_diverged(local, capsys):
    publish(local)
    git(local, "commit", "--allow-empty", "-qm", "local")
    before = git(local, "rev-parse", "HEAD")
    assert cli.main(["upgrade", "--yes"]) == 2
    assert "不能快进" in capsys.readouterr().err
    assert git(local, "rev-parse", "HEAD") == before


def test_detached_missing_upstream_and_fetch_failure(local, capsys):
    (local.parent / "remote.git").rename(local.parent / "offline.git")
    assert cli.main(["upgrade", "--check"]) == 2
    assert "网络" in capsys.readouterr().err
    git(local, "checkout", "--detach")
    assert cli.main(["upgrade", "--check"]) == 2
    assert "分离 HEAD" in capsys.readouterr().err
    git(local, "checkout", "-b", "private")
    assert cli.main(["upgrade", "--check"]) == 2
    assert "没有远端上游" in capsys.readouterr().err


def test_pipx_confirmation_and_fast_forward(local, capsys, monkeypatch):
    before = git(local, "rev-parse", "HEAD")
    target = publish(local)
    calls = []
    real = upgrade.tools.run

    def execute(owner, argv, **kwargs):
        if argv[0] == "git":
            return real(owner, argv, **kwargs)
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, '{"missing_required":[],"checks":[],"hints":[]}')

    monkeypatch.setattr(upgrade.shutil, "which", lambda name: name)
    monkeypatch.setattr(upgrade.tools, "run", execute)
    monkeypatch.setattr(upgrade, "servers", lambda: [{"pid": 321, "port": 19345}])
    monkeypatch.setattr(sys, "stdin", io.StringIO("\ny\n"))
    assert cli.main(["upgrade"]) == 0
    assert not calls and git(local, "rev-parse", "HEAD") == before
    assert cli.main(["upgrade"]) == 0
    assert calls[0] == ["pipx", "install", "--force", str(local)] and calls[1][-2:] == ["doctor", "--json"]
    assert git(local, "rev-parse", "HEAD") == target
    out = capsys.readouterr().out
    assert "已取消" in out and "PID 321，端口 19345" in out and "重启" in out


@pytest.mark.parametrize("editable", [True, False], ids=["editable", "git-same-version"])
def test_installed_cli_in_venv(repo, editable):
    venv = repo / ".venv"
    run(repo.parent, sys.executable, "-m", "venv", "--system-site-packages", "--without-pip", venv)
    python = venv / "bin/python"
    # 测试本身也在虚拟环境里跑时，--system-site-packages 看不到它装的 pip 与依赖，这里显式接上。
    site = next(venv.glob("lib/python*/site-packages"))
    (site / "_outer.pth").write_text("".join(p + "\n" for p in getsitepackages()))
    spec = ["-e", repo] if editable else ["git+" + (repo.parent / "remote.git").as_uri() + "@main"]
    run(repo.parent, python, "-m", "pip", "install", *spec)
    cmd = [venv / "bin/marglot", "upgrade"]
    assert run(repo, *cmd, "--check").returncode == 0
    target = publish(repo, bump=editable)
    update = run(repo, *cmd, "--json", "--yes", check=False)
    assert update.returncode == 0, (update.stdout, update.stderr)
    data = json.loads(update.stdout)
    assert data["kind"] == ("editable" if editable else "git")
    assert data["status"] == "upgraded" and not data["doctor"]["missing_required"]
    assert data["commit"] == target
    if editable:
        assert git(repo, "rev-parse", "HEAD") == target
        assert list(venv.glob("lib/python*/site-packages/marglot-9.0.1.dist-info/direct_url.json"))
        assert git(repo, "status", "--porcelain") == ""
    else:
        assert git(repo, "rev-parse", "HEAD") != target
        metadata = next(venv.glob("lib/python*/site-packages/marglot-*.dist-info/direct_url.json"))
        assert json.loads(metadata.read_text())["vcs_info"]["commit_id"] == target
    assert run(repo, *cmd, "--check").returncode == 0


def test_unknown_and_no_mcp(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(upgrade.metadata, "distributions", lambda **kwargs: [])
    assert cli.main(["upgrade", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert "pipx install --force" in error and "pip install -e" in error and "pip install -U" in error
    assert "upgrade" not in str(mcp.Toolbox(repo=tmp_path, state_dir=tmp_path / "state").list())


def test_serve_detection_uses_listening_port(monkeypatch):
    outputs = {"ps": "  42 /a/bin/python /a/bin/marglot serve --port 12340 --next-free\n"
                     "  13 python -m marglot serve --port=12341\n  14 echo marglot serve",
               "ss": 'LISTEN 0 20 127.0.0.1:12342 0.0.0.0:* users:(("python",pid=42,fd=3))', "lsof": ""}
    monkeypatch.setattr(upgrade.tools, "run", lambda owner, argv, **kw: subprocess.CompletedProcess(argv, 0, outputs[argv[0]]))
    assert upgrade.servers() == [{"pid": 42, "port": 12342}, {"pid": 13, "port": 12341}]


def test_local_dist_and_pipx_metadata(tmp_path, monkeypatch):
    path = tmp_path / "带 空格"
    metadata = tmp_path / "marglot-1.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: marglot\nVersion: 1\n")
    (metadata / "direct_url.json").write_text(json.dumps({"url": path.as_uri(), "dir_info": {}}))
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    assert upgrade.installation().command() == [sys.executable, "-m", "pip", "install", "-U", str(path)]
    (tmp_path / "pipx_metadata.json").touch()
    assert upgrade.installation().command() == ["pipx", "install", "--force", str(path)]


def test_changes_during_confirmation_stop_pull(local, monkeypatch, capsys):
    old = git(local, "rev-parse", "HEAD")
    publish(local)

    class Confirm:
        def readline(self):
            (local / PDF).write_text("unsaved")
            return "y\n"

    monkeypatch.setattr(upgrade.shutil, "which", lambda name: name)
    monkeypatch.setattr(sys, "stdin", Confirm())
    assert cli.main(["upgrade"]) == 2
    assert upgrade.OVERLAP in capsys.readouterr().err
    assert git(local, "rev-parse", "HEAD") == old and (local / PDF).read_text() == "unsaved"


def test_docs_changelog_is_bounded(local, capsys):
    src = local.parent / "src"
    (src / "docs").mkdir()
    (src / "docs/changelog.md").write_text("## 今天\n" + ("- **" + "标题" * 100 + "**。正文\n") * 12)
    git(src, "add", "docs")
    git(src, "commit", "-qm", "docs")
    git(src, "push", (local.parent / "remote.git").as_uri(), "main")
    assert cli.main(["upgrade", "--check", "--json"]) == 1
    titles = json.loads(capsys.readouterr().out)["changelog"]
    assert len(titles) == 8 and titles[0] == "今天"
    assert all(t == "标题" * 40 + "…" for t in titles[1:])
