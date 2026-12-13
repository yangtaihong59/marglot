"""外部命令边界：Marglot 里所有外部命令（git、pdfinfo、pdftoppm、pdftotext、latexmk、zh_en_sync.py…）都经这里执行。

规则（DESIGN-plugins.md 第 6 节）：
- 只执行调用方（核心或某个插件）在 ``capabilities`` 里用 ``exec:`` 声明过的可执行文件；未声明即拒绝（``ToolDenied``）；
- 参数是列表，从不经 shell；``stdin`` 默认 DEVNULL，批处理可显式给定输入；必须给超时；cwd 由调用方显式给出（默认不改）；
- 每次调用记入内存日志（``recent()``，``/api/plugins`` 可见）与 logging 的 ``marglot.tools``。

``exec:`` 声明的写法：``exec:<名字>[、<名字>…][（说明）]``，名字是可执行文件的基名（如 ``pdfinfo``），
特殊名字 ``python`` 表示当前解释器 ``sys.executable``。核心自己的命令（git）以属主 ``core`` 声明在 ``CORE_CAPABILITIES``。
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Iterable, Sequence

CORE_CAPABILITIES = (
    "exec:git（读取稿件历史、工作区状态；提交一轮时写快照 ref refs/paper-review/<论文>/round-<n>）",
    "exec:python（MCP 服务把工具调用当作命令行命令 python -m marglot … 在子进程里运行）",
)

TimeoutExpired = subprocess.TimeoutExpired
CalledProcessError = subprocess.CalledProcessError
CompletedProcess = subprocess.CompletedProcess
SubprocessError = subprocess.SubprocessError

_LOG = logging.getLogger("marglot.tools")
_DECLARED: dict[str, frozenset[str]] = {}
_RECENT: deque = deque(maxlen=200)
_GUARD = threading.Lock()


class ToolDenied(PermissionError):
    """调用了属主没有声明的外部命令（PermissionError 是 OSError 的子类，原有的 OSError 降级处理照常生效）。"""


def exec_names(capabilities: Iterable[str]) -> frozenset[str]:
    names: set[str] = set()
    for cap in capabilities:
        if not cap.startswith("exec:"):
            continue
        body = re.split(r"[（(]", cap[5:], maxsplit=1)[0]
        names.update(n.strip() for n in re.split(r"[、,，\s]+", body) if n.strip())
    return frozenset(names)


def declare(owner: str, capabilities: Iterable[str]) -> None:
    """登记属主（插件名或 core）可执行的命令。同名再次登记时取并集以外的新值会报错，防止静默放宽。"""
    names = exec_names(capabilities)
    with _GUARD:
        old = _DECLARED.get(owner)
        if old is not None and old != names:
            raise ToolDenied(f"{owner} 的外部命令声明前后不一致：{sorted(old)} ≠ {sorted(names)}")
        _DECLARED[owner] = names


def clean_names(owner: str, names: Iterable[str]) -> frozenset[str]:
    """用户在插件配置命名空间里追加的命令名（只能是可执行文件基名）。"""
    clean = {str(n).strip() for n in names if str(n).strip()}
    bad = [n for n in clean if "/" in n or n.startswith("-")]
    if bad:
        raise ToolDenied(f"{owner} 追加的命令只能是可执行文件基名：{bad}")
    return frozenset(clean)


declare("core", CORE_CAPABILITIES)


def allowed(owner: str) -> frozenset[str]:
    if owner not in _DECLARED:
        from . import builtin  # noqa: F401 - 内置插件在 import 时登记声明

    return _DECLARED.get(owner, frozenset())


def _program_name(program: str) -> str:
    if program == sys.executable:
        return "python"
    return Path(program).name


def run(owner: str, argv: Sequence[str], *, cwd: Path | str | None = None, timeout: float,
        check: bool = False, text: bool = True, env: dict | None = None,
        extra: frozenset[str] = frozenset(), input_data: str | bytes | None = None) -> subprocess.CompletedProcess:
    """执行外部命令并捕获输出（不经 shell、默认 stdin=DEVNULL）；``owner`` 未声明 ``argv[0]`` 时抛 ``ToolDenied``。

    ``extra``：本次宿主中用户为该插件追加的命令（``PluginContext.allow_tools``，只对这个宿主有效）。"""
    if isinstance(argv, (str, bytes)):
        raise ToolDenied(f"{owner} 的命令必须是参数列表，不接受字符串（不经 shell）")
    argv = [os.fspath(a) for a in argv]
    if not argv:
        raise ToolDenied(f"{owner} 调用了空命令")
    name = _program_name(argv[0])
    if name not in allowed(owner) and name not in extra:
        _note(owner, argv, cwd, None, 0.0, "denied")
        raise ToolDenied(f"{owner} 没有声明外部命令 {name}（capabilities 里需要 exec:{name}）")
    started = time.time()
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=text, timeout=timeout, check=check,
                              stdin=subprocess.DEVNULL if input_data is None else None, input=input_data,
                              env=env, shell=False)
    except subprocess.TimeoutExpired:
        _note(owner, argv, cwd, None, time.time() - started, "timeout")
        raise
    except subprocess.CalledProcessError as exc:
        _note(owner, argv, cwd, exc.returncode, time.time() - started, "failed")
        raise
    except OSError as exc:
        _note(owner, argv, cwd, None, time.time() - started, f"oserror: {exc}")
        raise
    _note(owner, argv, cwd, proc.returncode, time.time() - started, "ok" if proc.returncode == 0 else "exit")
    return proc


def _note(owner, argv, cwd, code, seconds, result) -> None:
    entry = {"owner": owner, "argv": argv[:8], "cwd": str(cwd) if cwd else None, "exit": code,
             "seconds": round(seconds, 3), "result": result, "at": time.time()}
    _RECENT.append(entry)
    level = logging.WARNING if result == "denied" else logging.DEBUG
    _LOG.log(level, "%s %s → %s", owner, " ".join(argv[:6]), result)


def recent(limit: int = 50) -> list[dict]:
    return list(_RECENT)[-limit:]


def declared() -> dict[str, list[str]]:
    return {k: sorted(v) for k, v in sorted(_DECLARED.items())}
