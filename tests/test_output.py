# SPDX-License-Identifier: MPL-2.0

"""列表先筛选再分页，输出按包含末尾换行的 UTF-8 字节计。"""

import argparse
import io
import subprocess
import sys

import pytest

from marglot.output import add_page_args, emit, page


@pytest.mark.parametrize("size", [32767, 32768, 32769])
@pytest.mark.parametrize("code", [0, 1, 2])
def test_emit_boundary(size, code, monkeypatch, capsys):
    stream = io.StringIO()  # 无 fileno
    monkeypatch.setattr(sys, "stdout", stream)
    text = "中" + "a" * (size - 4) + "\n"
    result = emit(text, code=code, hint="用 --limit 分页。")
    err = capsys.readouterr().err
    if size <= 32768:
        assert result == code and stream.getvalue() == text and err == ""
    else:
        assert result == (code or 3) and stream.getvalue() == ""
        assert len(err.splitlines()) == 1
        assert all(s in err for s in ("32769", "32768", "--limit", "--full", "full=true", "重定向"))


def test_emit_pipe_file_and_full(tmp_path):
    command = [sys.executable, "-c",
               "import sys; from marglot.output import emit; sys.exit(emit(sys.stdin.read(), full='--full' in sys.argv))"]
    data = ('{"text":"' + '文' * 12000 + '"}\n').encode()
    pipe = subprocess.run(command, input=data, capture_output=True)
    assert pipe.returncode == 3 and pipe.stdout == b"" and str(len(data)).encode() in pipe.stderr
    full = subprocess.run([*command, "--full"], input=data, capture_output=True)
    assert full.returncode == 0 and full.stdout == data and full.stderr == b""
    path = tmp_path / "out.json"
    with path.open("wb") as file:
        saved = subprocess.run(command, input=data, stdout=file, stderr=subprocess.PIPE)
    assert saved.returncode == 0 and path.read_bytes() == data and saved.stderr == b""


def test_page():
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    add_page_args(parser)
    items = list(range(23))

    def get(*args):
        return page(items, parser.parse_args(args))

    assert parser.parse_args([]).limit is None
    assert get() == items[:20]
    assert get("--offset", "20") == items[20:]
    assert get("--offset", "30") == []
    assert get("--full", "--offset", "1") == items[1:]
    assert get("--full", "--offset", "2", "--limit", "3") == items[2:5]
    for option, value in [("--offset", "-1"), ("--limit", "-1"), ("--limit", "0")]:
        with pytest.raises(ValueError, match=option):
            get(option, value)


def test_terminal_navigation_uses_cli_path(demo_cfg, tmp_path, monkeypatch):
    import shlex

    from marglot.output import navigated, read_step

    cfg = demo_cfg.path
    cfg.write_text(cfg.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    args = argparse.Namespace(config=cfg, paper="demo", state_dir=tmp_path / "a b", repo=None)
    step = read_step(args, "evidence", "list", doc="main", para="p 1", json=True)
    monkeypatch.delenv("MARGLOT_CALLER", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert navigated("a\t2\n", [step], args) == "a\t2\n"
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    command = shlex.split(navigated("a\t2\n", [step], args).splitlines()[-1])
    assert command[:6] == ["下一步", "python", "-m", "marglot", "evidence", "list"]
    assert command[command.index("--state-dir") + 1] == str(args.state_dir)
    assert command[command.index("--para") + 1] == "p 1" and "--json" in command
