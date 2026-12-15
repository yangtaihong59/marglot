"""只在用户显式运行 upgrade 时检查安装来源和上游。"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from importlib import metadata, util
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import branding, tools

tools.declare("upgrade", ("exec:git、python、pipx（检查与重装）", "exec:ps、ss、lsof（查本机服务）"))

MANUAL = """无法识别安装来源。请按原方式手动升级：
  在干净的克隆目录运行 git pull --ff-only，再运行 pipx install --force .
  可编辑安装用 python -m pip install -e .
  Git 安装用 python -m pip install -U 'git+<原仓库地址>'"""
OVERLAP = "上游已更新此文件，你的本地修改可能已不需要"


def add_upgrade(sub, add_common) -> None:
    parser = sub.add_parser("upgrade", help="检查上游并升级当前安装")
    parser.add_argument("--check", action="store_true", help="只检查（0 已最新，1 有更新，2 检查失败）")
    parser.add_argument("--yes", action="store_true", help="跳过升级确认")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")


@dataclass(frozen=True)
class Installation:
    version: str
    kind: str
    path: Path | None = None
    url: str = ""
    revision: str = ""
    commit: str = ""
    subdir: str = ""

    def command(self) -> list[str]:
        pip = [sys.executable, "-m", "pip", "install"]
        if self.path:
            if self.kind == "pipx":
                return ["pipx", "install", "--force", str(self.path)]
            return [*pip, "-e" if self.kind == "editable" else "-U", str(self.path)]
        if self.kind == "pipx-git":
            return ["pipx", "upgrade", branding.PACKAGE]
        spec = "git+" + self.url
        if self.revision:
            spec += "@" + self.revision
        if self.subdir:
            spec += "#subdirectory=" + self.subdir
        return [*pip, "-U", spec]


def installation() -> Installation:
    # 在克隆内运行时，setuptools 留下的 egg-info 可能排在 dist-info 前面。
    pipx = (Path(sys.prefix) / "pipx_metadata.json").is_file()
    for dist in metadata.distributions(name=branding.PACKAGE):
        raw = dist.read_text("direct_url.json")
        if not raw:
            continue
        try:
            data = json.loads(raw)
            url = data["url"]
            parts = urlsplit(url)
            if parts.scheme == "file" and "dir_info" in data:
                path = Path(url2pathname(parts.path))
                if not path.is_absolute() or parts.netloc not in ("", "localhost"):
                    break
                kind = "editable" if data["dir_info"].get("editable") else ("pipx" if pipx else "pip")
                return Installation(dist.version, kind, path.resolve())
            vcs = data.get("vcs_info", {})
            if vcs.get("vcs") == "git" and re.fullmatch(r"[0-9a-f]{40,64}", vcs["commit_id"]):
                return Installation(dist.version, "pipx-git" if pipx else "git", url=url,
                                    revision=vcs.get("requested_revision", ""), commit=vcs["commit_id"],
                                    subdir=data.get("subdirectory", ""))
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
        break
    raise ValueError(MANUAL)


def git_env() -> dict[str, str]:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    # 即使从 Git 钩子中启动，也只操作安装来源指定的克隆。
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
        env.pop(key, None)
    return env


def git(repo: Path | None, *args: str, optional=False, timeout: float = 120) -> str:
    proc = tools.run("upgrade", ["git", *args], cwd=repo, timeout=timeout, text=False,
                     env=git_env())
    if proc.returncode:
        if optional:
            return ""
        if args[0] == "fetch":
            raise ValueError("获取上游失败，请检查网络、远端地址、分支和访问权限。")
        if args[0] == "pull":
            raise ValueError("无法快进，已停止。请检查分支和工作区后重试。")
        raise ValueError(f"git {args[0]} 失败，请检查仓库和提交历史。")
    return os.fsdecode(proc.stdout).rstrip("\n")


def resolve_remote(root: Path, remote: str, *, timeout: float = 120) -> str:
    url = git(root, "remote", "get-url", remote, timeout=timeout)
    if not urlsplit(url).scheme and not Path(url).is_absolute() and ":" not in url:
        url = str(root / url)
    return url


def branch_info(root: Path, *, timeout: float = 120) -> tuple[str, str, str]:
    branch = git(root, "symbolic-ref", "-q", "HEAD", optional=True, timeout=timeout)
    if not branch:
        raise ValueError("当前是分离 HEAD，请先切回要升级的分支。")
    upstream = git(root, "for-each-ref", "--format=%(upstream:remotename)%09%(upstream:remoteref)", branch, timeout=timeout)
    remote, _, ref = upstream.partition("\t")
    if not remote or not ref or remote == ".":
        raise ValueError("当前分支没有远端上游，请用 git branch -vv 核对并设置跟踪分支。")
    return branch, remote, ref


def summary(repo: Path, old: str, new: str, prefix: str, *, timeout: float = 120) -> tuple[str, list[str]]:
    # 只读 Git 对象，不导入上游代码。版本号不变时也显示短哈希。
    version = ""
    for name in ("marglot/__init__.py", "pyproject.toml"):
        source = git(repo, "show", f"{new}:{prefix}{name}", optional=True, timeout=timeout)
        match = re.search(r"""(?m)^(?:__version__|version)\s*=\s*["']([^"']+)["']""", source)
        if match:
            version = "".join(c for c in match[1] if c.isprintable())[:48]
            break
    titles = []
    for name in ("CHANGELOG.md", "docs/changelog.md"):
        patch = git(repo, "diff", "--no-ext-diff", "--no-textconv", "-U0", old, new, "--", prefix + name, timeout=timeout)
        for line in patch.splitlines():
            match = re.match(r"^\+(?:#{2,6}\s+(.+)|[-*] \*\*(.+?)\*\*)", line)
            if match:
                title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", match[1] or match[2])
                title = "".join(c for c in title if c.isprintable())
                titles.append(title[:80] + ("…" if len(title) > 80 else ""))
                if len(titles) == 8:
                    return version, titles
        if titles:
            break
    return version, titles


def changes(root: Path) -> dict[str, str]:
    raw = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--ignore-submodules=none")
    return {item[3:]: item[:2] for item in raw.split("\0") if item}


def dirty_message(root: Path, files: dict[str, str], upstream: set[str]) -> str:
    lines = [f"有本地改动，已停止。请在 {root} 核对："]
    for path, status in files.items():
        lines.append(f"  {status} {shlex.quote(path)}" + (f"（{OVERLAP}）" if path in upstream else ""))
    cmd = ["git", "-C", str(root), "--literal-pathspecs"]
    tracked = [p for p, s in files.items() if s != "??"]
    untracked = [p for p, s in files.items() if s == "??"]
    if tracked:
        lines.append("确认放弃已跟踪文件的修改（含暂存）才运行：\n  " + shlex.join(
            [*cmd, "restore", "--source=HEAD", "--staged", "--worktree", "--", *tracked]))
    if untracked:
        lines.append("未跟踪文件请先移出仓库；确认删除才运行：\n  " + shlex.join(
            [*cmd, "clean", "-f", "--", *untracked]))
    base = shlex.join(["git", "-C", str(root)])
    lines.append(f"保留修改：\n  {base} stash push -u\n  marglot upgrade\n升级后按需恢复：\n  {base} stash pop")
    return "\n".join(lines)


def inspect_install(source: Installation, check: bool, temp: Path, result: dict, *, timeout: float = 120) -> tuple[Path | None, str]:
    root = None
    branch = ""
    if source.path:
        if not source.path.is_dir():
            raise ValueError(f"原安装目录已不存在：{source.path}。请重新克隆后按原方式安装。")
        top = git(source.path, "rev-parse", "--show-toplevel", optional=True, timeout=timeout)
        if not top:
            raise ValueError(f"{source.path} 不是 Git 克隆。请重新克隆后按原方式安装。")
        root = Path(top)
        prefix = git(source.path, "rev-parse", "--show-prefix", timeout=timeout)
        branch, remote, ref = branch_info(root, timeout=timeout)
        old = git(root, "rev-parse", "HEAD", timeout=timeout)
        result.update(directory=str(source.path), branch=branch.removeprefix("refs/heads/"),
                      upstream=f"{remote}/{ref.removeprefix('refs/heads/')}")
        repo = root
        if check:
            # 临时裸库借用已有对象，不写原库的 FETCH_HEAD、跟踪引用、对象或索引。
            remote = resolve_remote(root, remote, timeout=timeout)
            git(root, "clone", "--bare", "--shared", "--no-tags", "--", str(root), str(temp), timeout=timeout)
            repo = temp
    else:
        repo = temp
        git(repo, "init", "--bare", timeout=timeout)
        remote, ref, old = source.url, source.revision or "HEAD", source.commit
        prefix = source.subdir.rstrip("/") + "/" if source.subdir else ""

    git(repo, "fetch", "--no-tags", "--no-recurse-submodules", "--", remote, ref, timeout=timeout)
    new = git(repo, "rev-parse", "FETCH_HEAD^{commit}", timeout=timeout)
    if not git(repo, "rev-parse", "--verify", old + "^{commit}", optional=True, timeout=timeout):
        raise ValueError("上游历史中找不到安装时的提交，请核对原仓库和版本。")
    ahead, behind = map(int, git(repo, "rev-list", "--left-right", "--count", f"{old}...{new}", timeout=timeout).split())
    version, titles = summary(repo, old, new, prefix, timeout=timeout)
    head_date = git(repo, "log", "-1", "--format=%cs", old, optional=True, timeout=timeout)
    commit_date = git(repo, "log", "-1", "--format=%cs", new, optional=True, timeout=timeout)
    result.update(current=source.version, target=version, head=old, head_date=head_date,
                  commit=new, commit_date=commit_date, commits=behind, ahead=ahead,
                  available=bool(behind), changelog=titles)
    return root, branch


def ensure_clean(root: Path, result: dict) -> None:
    files = changes(root)
    if files:
        old, new = result["head"], result["commit"]
        base = git(root, "merge-base", old, new, optional=True) or old
        changed = set(git(root, "diff", "--name-only", "-z", "--no-renames", base, new).split("\0"))
        result.update(files=list(files), overlap=sorted(changed.intersection(files)))
        raise ValueError(dirty_message(root, files, changed))


def servers() -> list[dict]:
    """只读本机进程和监听表。--next-free 可能改变实际端口，不能只看命令行。"""
    def output(*cmd):
        try:
            return tools.run("upgrade", cmd, timeout=5).stdout
        except (OSError, tools.SubprocessError, UnicodeError):
            return ""

    found = []
    for line in output("ps", "-axww", "-o", "pid=,command=").splitlines():
        match = re.match(r"\s*(\d+)\s+(?:(?:\S*/)?python[\d.]*\s+(?:-m\s+)?)?"
                         r"(?:\S*/)?(?:marglot|paper_review)\s+serve\b(.*)", line)
        if match:
            flag = re.search(r"\s--port[= ](\d+)", match[2])
            port = int(flag[1]) if flag and "--next-free" not in match[2] else None
            found.append({"pid": int(match[1]), "port": port})
    if not found:
        return []
    listeners = output("ss", "-H", "-ltnp")
    for server in found:
        pid = server["pid"]
        for line in listeners.splitlines():
            port = re.match(r"^LISTEN\s+\d+\s+\d+\s+\S+:(\d+)\s", line)
            if port and f"pid={pid}," in line:
                server["port"] = int(port[1])
                break
        else:
            ports = output("lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN", "-Fn")
            port = re.search(r"(?m)^n.*:(\d+)$", ports)
            if port:
                server["port"] = int(port[1])
    return found


def finish(result: dict) -> None:
    result.update(status="upgraded", servers=servers())
    proc = tools.run("upgrade", [sys.executable, "-I", "-m", branding.PACKAGE, "doctor", "--json"], timeout=240)
    try:
        doctor = json.loads(proc.stdout)
        result["doctor"] = {"missing_required": doctor["missing_required"],
                            "missing_optional": [row["name"] for row in doctor["checks"]
                                                 if not row["required"] and not row["found"]],
                            "hints": len(doctor["hints"])}
    except (ValueError, KeyError, TypeError):
        raise ValueError("已重装，但自检无法完成，请运行 marglot doctor 查看详情。") from None
    if proc.returncode:
        raise ValueError("自检未通过，请运行 marglot doctor 查看修复建议。")


def preview(result: dict) -> str:
    label = result.get("upstream", "上游") + f"（{result['kind']}）"
    lines = [f"{label}  {result['current']} ({result['head'][:8]}) → "
             f"{result['target'] or '未知版本'} ({result['commit'][:8]})，新增 {result['commits']} 个提交"]
    if "directory" in result:
        lines.insert(0, f"{result['directory']}  [{result['branch']}]")
    lines.extend("  · " + title for title in result["changelog"])
    return "\n".join(lines)


def reinstall(source: Installation, command: list[str], target: str) -> None:
    def install(argv):
        proc = tools.run("upgrade", argv, timeout=900)
        if proc.returncode:
            raise ValueError(("代码已快进，" if source.path else "") +
                             "重装失败，请检查网络与依赖后手动运行：\n  " + shlex.join(argv))

    install(command)
    if source.commit:
        # pip -U 会解析新依赖，但可能因版本号未变跳过 Marglot 本身。
        if source.kind == "git" and installation().commit == source.commit:
            install([*command, "--force-reinstall", "--no-deps"])
        if installation().commit != target:
            raise ValueError("安装的 Git 提交与预览不符，请核对原安装来源并重新检查。")


def upgrade(args, result: dict) -> int:
    source = installation()
    result["kind"] = source.kind
    if not shutil.which("git"):
        raise ValueError("找不到 git，请安装 Git 后重试。")
    with TemporaryDirectory(prefix="marglot-check-") as directory:
        root, branch = inspect_install(source, args.check, Path(directory), result)
    from . import update_check

    update_check.record_upgrade_result(result)
    if not args.json:
        print(preview(result), flush=True)
    if root and not args.check:
        ensure_clean(root, result)
    if result["ahead"] and result["commits"]:
        raise ValueError("本地与上游历史已分叉，不能快进。请先手动处理分叉，再运行 marglot upgrade。")
    if not result["available"]:
        result.update(status="current", message="本地领先上游，无需升级。" if result["ahead"] else "已是最新，无需升级。")
        return 0
    if args.check:
        result.update(status="available", message="有更新，运行 marglot upgrade 升级。")
        return 1
    command = source.command()
    if command[0] == "pipx" and not shutil.which("pipx"):
        raise ValueError("找不到 pipx，请先恢复 pipx 命令后重试。")
    if command[0] == sys.executable and util.find_spec("pip") is None:
        raise ValueError("当前环境没有 pip，请用原安装工具升级。若通过 uv 安装，运行 uv tool upgrade marglot。")
    if not args.yes:
        if args.json:
            print(preview(result), file=sys.stderr)
        print("确认升级并重装？[y/N] ", file=sys.stderr, end="", flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            result.update(status="cancelled", message="已取消。")
            return 0
    if root:
        if (git(root, "symbolic-ref", "-q", "HEAD", optional=True) != branch
                or git(root, "rev-parse", "HEAD") != result["head"]):
            raise ValueError("检查后分支已改变，请重新运行 marglot upgrade。")
        ensure_clean(root, result)
        # 仅快进到用户刚确认的对象，避免二次访问远端时拉入未预览的提交。
        git(root, "pull", "--ff-only", "--no-rebase", "--no-autostash", "--no-recurse-submodules",
            "--no-tags", ".", result["commit"])
    reinstall(source, command, result["commit"])
    finish(result)
    update_check.record_upgraded(result)
    return 0


def run_upgrade(args) -> int:
    result = {}
    try:
        code = upgrade(args, result)
    except (OSError, ValueError, tools.SubprocessError) as exc:
        result["error"] = "命令超时，请检查网络与安装环境。" if isinstance(exc, tools.TimeoutExpired) else str(exc)
        result.setdefault("status", "error")
        code = 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if "message" in result:
            print(result["message"])
        if result["status"] == "upgraded":
            print("升级完成。")
            if "doctor" in result:
                doctor = result["doctor"]
                required = "必需项缺失 " + "、".join(doctor["missing_required"]) if doctor["missing_required"] else "必需项齐全"
                print(f"doctor：{required}，缺少 {len(doctor['missing_optional'])} 个可选项，{doctor['hints']} 条配置提示。")
            print("正在运行的 marglot serve 需要重启才生效。")
            for server in result["servers"]:
                print(f"  PID {server['pid']}，端口 {server['port'] or '未知'}")
        if "error" in result:
            print(result["error"], file=sys.stderr)
    return code
