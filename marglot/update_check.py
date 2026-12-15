# SPDX-License-Identifier: MPL-2.0

"""后台自动检查新版本：只读查询上游提交、共享缓存、CLI 提醒与版本格式（复用 marglot.upgrade）。"""

from __future__ import annotations

from contextlib import contextmanager, suppress
import fcntl
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import __version__, branding, tools, upgrade

CHECK_INTERVAL = 6 * 3600   # 每 6 小时查一次（一天 4 次）
INITIAL_DELAY = 15.0        # serve 启动后稍等再查，避免抢占首屏加载
GIT_TIMEOUT = 15.0          # 单次 git / 网络子进程超时（秒）
MAX_CHANGELOG = 5           # 网页弹窗最多展示几条更新要点
UPGRADE_COMMAND = f"{branding.PACKAGE} upgrade"

_LOG = logging.getLogger("marglot.update_check")
_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
_FULL_SHA_RE = re.compile(r"^[0-9a-f]{40,64}$")
_PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / branding.PACKAGE


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / branding.PACKAGE


def prefs_path() -> Path:
    return config_dir() / "settings.json"


def cache_path() -> Path:
    return cache_dir() / "update.json"


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _read_json(path: Path) -> dict | None:
    with suppress(OSError, ValueError):
        if isinstance(data := json.loads(path.read_text(encoding="utf-8")), dict):
            return data
    return None


def _write_json(path: Path, data: dict) -> None:
    out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(out.name)
    try:
        with out:
            out.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _save_cache(path: Path, data: dict, existing: dict | None) -> dict:
    if existing and "cli_notified_date" not in data and "cli_notified_date" in existing:
        data = {**data, "cli_notified_date": existing["cli_notified_date"]}
    _write_json(path, data)
    return data


def read_prefs() -> dict:
    return _read_json(prefs_path()) or {}


def write_prefs(updates: dict) -> dict:
    with _locked(path := prefs_path()):
        _write_json(path, data := {**read_prefs(), **updates})
    return data


def env_disabled() -> bool:
    return (branding.env("NO_UPDATE_CHECK") or "").strip().lower() in ("1", "true", "yes", "on")


def is_enabled() -> bool:
    return not env_disabled() and bool(read_prefs().get("auto_update_check", True))


def read_cache() -> dict | None:
    return _read_json(cache_path())


def write_cache(data: dict) -> dict:
    with _locked(path := cache_path()):
        return _save_cache(path, data, read_cache())


def format_version(commit: str = "", date: str = "", fallback: str = "") -> str:
    if not (short := commit[:7]):
        return fallback or __version__
    prefix = date or fallback
    return f"{prefix} · {short}" if prefix else short


def _commit_info(repo: Path, ref: str = "HEAD", *, timeout: float = 5.0) -> tuple[str, str]:
    sha, sep, date = upgrade.git(repo, "log", "-1", "--format=%H%x09%cs", ref, optional=True, timeout=timeout).partition("\t")
    return (sha, date.strip()) if sep and _FULL_SHA_RE.fullmatch(sha) else ("", "")


def local_info() -> dict[str, str]:
    """读取当前安装的本地提交与日期（纯本地，不联网）；拿不到提交号时退回包版本。"""
    version, commit, date = __version__, "", ""
    with suppress(ValueError, OSError, tools.SubprocessError):
        source = upgrade.installation()
        version = source.version or __version__
        commit, date = _commit_info(source.path) if source.path else (source.commit, "")
    if not commit:
        with suppress(OSError, tools.SubprocessError):
            commit, date = _commit_info(_PACKAGE_ROOT)
    return {"version": version, "commit": commit, "date": date}


def version_label() -> str:
    info = local_info()
    cached = (read_cache() or {}) if info["commit"] and not info["date"] else {}
    date = info["date"] or (str(cached.get("local_date") or "") if cached.get("local_commit") == info["commit"] else "")
    return format_version(info["commit"], date, info["version"])


def make_record(local: tuple, remote: tuple, available: bool,
                commits: int = 0, changelog=(), *, now: float | None = None) -> dict:
    (lv, lc, ld), (rv, rc, rd) = local, remote
    return {
        "checked_at": time.time() if now is None else now,
        "local_version": str(lv or ""), "local_commit": str(lc or ""), "local_date": str(ld or ""),
        "remote_version": str(rv or ""), "remote_commit": str(rc or ""), "remote_date": str(rd or ""),
        "available": bool(available), "commits": int(commits or 0),
        "changelog": list(changelog or ())[:MAX_CHANGELOG],
    }


def _cache_from_upgrade(result: dict, *, now: float | None = None) -> dict:
    cur = result.get("current") or __version__
    return make_record(
        (cur, result.get("head"), result.get("head_date")),
        (result.get("target") or cur, result.get("commit"), result.get("commit_date")),
        result.get("available"), result.get("commits"), result.get("changelog"), now=now,
    )


def record_upgrade_result(result: dict) -> None:
    """marglot upgrade --check / upgrade 检查完上游后顺带刷新缓存。"""
    if result.get("head") and result.get("commit"):
        with suppress(OSError):
            write_cache(_cache_from_upgrade(result))


def record_upgraded(result: dict) -> None:
    """marglot upgrade 升级完成后将缓存标记为已是最新。"""
    if commit := result.get("commit"):
        point = (result.get("target") or result.get("current") or __version__, commit, result.get("commit_date"))
        with suppress(OSError):
            write_cache(make_record(point, point, False))


def _ls_remote(cwd: Path | None, remote: str, ref: str, *, timeout: float = GIT_TIMEOUT) -> str:
    pairs = [p for line in upgrade.git(cwd, "ls-remote", "--", remote, ref, optional=True, timeout=timeout).splitlines()
             if len(p := line.split("\t", 1)) == 2 and _FULL_SHA_RE.fullmatch(p[0])]
    return next((sha for sha, name in pairs if name.endswith("^{}")), pairs[0][0] if pairs else "")


def _query_upstream(source: upgrade.Installation, *, timeout: float = GIT_TIMEOUT) -> dict | None:
    """只读查询上游提交；发现不同提交时用临时裸库取日期和要点，超时或失败时降级。"""
    now = time.time()
    if source.path:
        if not (top := upgrade.git(source.path, "rev-parse", "--show-toplevel", optional=True, timeout=timeout)):
            return None
        root = Path(top)
        _, remote_name, ref = upgrade.branch_info(root, timeout=timeout)
        old, old_date = _commit_info(root, "HEAD", timeout=timeout)
        remote_url = upgrade.resolve_remote(root, remote_name, timeout=timeout)
    else:
        root, old, old_date, remote_url, ref = None, source.commit, "", source.url, source.revision or "HEAD"
    if not old or not (new := _ls_remote(root, remote_url, ref, timeout=timeout)):
        return None
    if new == old or (root and upgrade.git(root, "merge-base", new, old, optional=True, timeout=5.0) == new):
        new_date = old_date if new == old else (_commit_info(root, new)[1] or old_date)
        return make_record((source.version, old, old_date), (source.version, new, new_date), False, now=now)
    try:
        result: dict = {}
        with tempfile.TemporaryDirectory(prefix="marglot-update-") as directory:
            upgrade.inspect_install(source, True, Path(directory), result, timeout=timeout)
        return _cache_from_upgrade(result, now=now)
    except (OSError, ValueError, tools.SubprocessError) as exc:
        _LOG.debug("获取上游更新要点失败，退回仅提交号提示：%s", exc)
        return make_record((source.version, old, old_date), ("", new, ""), True, now=now)


def check_once(*, force: bool = False, interval: float = CHECK_INTERVAL, timeout: float = GIT_TIMEOUT) -> dict | None:
    """检查一次更新并写入共享缓存；缓存未过期则直接复用。失败静默记日志，返回 None。"""
    if not force and not is_enabled():
        return None
    def fresh(c: dict | None) -> bool:
        return bool(c and isinstance(c.get("checked_at"), (int, float)) and time.time() - float(c["checked_at"]) < interval)
    if not force and fresh(cached := read_cache()):
        return cached
    if not shutil.which("git"):
        return None
    try:
        source = upgrade.installation()
        with _locked(path := cache_path()):
            cached = read_cache()
            if not force and fresh(cached):
                return cached
            data = _query_upstream(source, timeout=timeout)
            return None if data is None else _save_cache(path, data, cached)
    except (OSError, ValueError, tools.SubprocessError) as exc:
        _LOG.debug("后台检查新版本失败：%s", exc)
        return None


def status() -> dict:
    """只读返回当前缓存状态与开关（绝不触发网络请求）。"""
    prefs, env_off, cached, local = read_prefs(), env_disabled(), read_cache() or {}, local_info()
    auto_pref = bool(prefs.get("auto_update_check", True))
    enabled = not env_off and auto_pref
    l_commit = local["commit"] or str(cached.get("local_commit") or "")
    l_date = local["date"] or (str(cached.get("local_date") or "") if cached.get("local_commit") == l_commit else "")
    l_ver = local["version"] or str(cached.get("local_version") or __version__)
    r_commit, r_date, r_ver = (str(cached.get(k) or "") for k in ("remote_commit", "remote_date", "remote_version"))
    available = bool(cached.get("available") and r_commit and r_commit != l_commit)
    dismissed = bool(available and r_commit == str(prefs.get("dismissed_commit") or ""))
    def entry(ver: str, commit: str, date: str, fallback: bool = True) -> dict[str, str]:
        label = format_version(commit, date, ver) if (commit or fallback) else ""
        return {"version": ver, "commit": commit, "short": commit[:7], "date": date, "label": label}
    return {
        "enabled": enabled, "auto_update_check": auto_pref, "env_disabled": env_off,
        "available": available, "dismissed": dismissed, "notice": enabled and available and not dismissed,
        "current": entry(l_ver, l_commit, l_date), "latest": entry(r_ver, r_commit, r_date, fallback=False),
        "commits": int(cached.get("commits") or 0) if available else 0,
        "changelog": [str(x) for x in (cached.get("changelog") or [])][:MAX_CHANGELOG] if available else [],
        "checked_at": cached.get("checked_at"), "upgrade_command": UPGRADE_COMMAND,
    }


def update_settings(body: dict) -> dict:
    """校验并保存网页提交的更新设置（auto_update_check / dismissed_commit）。"""
    if extra := set(body) - {"auto_update_check", "dismissed_commit"}:
        raise ValueError(f"不支持的设置项：{', '.join(sorted(extra))}")
    if "auto_update_check" in body and type(body["auto_update_check"]) is not bool:
        raise ValueError("auto_update_check 必须是布尔值")
    if "dismissed_commit" in body and (
        not isinstance(val := body["dismissed_commit"], str) or (val and not _SHA_RE.fullmatch(val))
    ):
        raise ValueError("dismissed_commit 格式无效")
    if body:
        write_prefs(body)
    return status()


def maybe_notify_cli(command: str, *, is_json: bool = False, stream=None) -> bool:
    """普通 CLI 命令结束时，若缓存显示有更新且今天未提示过，在 stderr 末尾打一行（绝不联网、不改退出码）。"""
    try:
        out = sys.stderr if stream is None else stream
        if command in ("upgrade", "mcp", "serve") or is_json or not getattr(out, "isatty", lambda: False)() or not is_enabled():
            return False
        cached = read_cache() or {}
        rc, today = str(cached.get("remote_commit") or ""), time.strftime("%Y-%m-%d")
        if (not cached.get("available") or not rc or cached.get("cli_notified_date") == today
                or str(read_prefs().get("dismissed_commit") or "") == rc):
            return False
        label = format_version(rc, str(cached.get("remote_date") or ""), str(cached.get("remote_version") or ""))
        print(f"提示：{branding.APP_NAME} 有新版本（{label}），运行 {UPGRADE_COMMAND} 升级。", file=out)
        write_cache({**cached, "cli_notified_date": today})
        return True
    except Exception:  # noqa: BLE001 - 提示失败绝不能影响命令退出
        return False


class BackgroundChecker:
    """serve 启动后的后台守护线程：稍等片刻查一次，之后每 6 小时检查一次。"""

    def __init__(self, *, initial_delay: float = INITIAL_DELAY, interval: float = CHECK_INTERVAL,
                 timeout: float = GIT_TIMEOUT, on_result=None):
        self.initial_delay, self.interval, self.timeout, self.on_result = initial_delay, interval, timeout, on_result
        self._stop, self._wake, self._thread = threading.Event(), threading.Event(), None

    def start(self) -> None:
        if not (self._thread and self._thread.is_alive()):
            self._stop.clear()
            self._wake.clear()
            self._thread = threading.Thread(target=self._run, name="marglot-update-check", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        delay = self.initial_delay
        while not self._stop.is_set():
            if delay > 0:
                self._wake.wait(delay)
                self._wake.clear()
            if self._stop.is_set():
                break
            result = check_once(interval=self.interval, timeout=self.timeout) if is_enabled() else None
            if result is not None and self.on_result is not None:
                try:
                    self.on_result(status())
                except Exception:  # noqa: BLE001
                    _LOG.debug("推送更新状态失败", exc_info=True)
            checked = result.get("checked_at") if result else None
            delay = (max(1.0, min(self.interval, float(checked) + self.interval - time.time()))
                     if isinstance(checked, (int, float)) else self.interval)
