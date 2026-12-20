# SPDX-License-Identifier: MPL-2.0

"""``marglot doctor``：检查运行环境（Python、依赖、外部命令），缺了什么、对应哪个功能、怎么装。

必需项缺失时退出码为 1；可选项缺失只提示。外部命令只经 ``marglot.tools`` 以属主 ``doctor`` 执行 ``--version`` 一类
只读探测（属主在本模块登记声明，不并入核心）。
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import shutil
import sys
from dataclasses import dataclass

from . import config, plugin_settings, tools

# 版本探测的参数：个别程序（poppler 系）用 -v，其余用 --version。
VERSION_FLAGS = {"latexmk": "--version", "xelatex": "--version", "pdflatex": "--version", "bibtex": "--version",
                 "biber": "--version", "git": "--version", "pdfinfo": "-v", "pdftoppm": "-v", "pdftotext": "-v"}
tools.declare("doctor", [f"exec:{'、'.join(VERSION_FLAGS)}（只读探测版本）"])

MIN_PYTHON = (3, 11)
POPPLER = {"linux": "sudo apt install poppler-utils（Debian/Ubuntu）或 sudo dnf install poppler-utils",
           "macos": "brew install poppler", "windows": "scoop install poppler（或 conda install -c conda-forge poppler）"}
TEXLIVE = {"linux": "sudo apt install texlive-full latexmk（或从 tug.org/texlive 安装 TeX Live）",
           "macos": "brew install --cask mactex-no-gui", "windows": "安装 TeX Live 或 MiKTeX（需含 latexmk 与 Perl）"}
GIT = {"linux": "sudo apt install git", "macos": "brew install git（或 xcode-select --install）",
       "windows": "winget install --id Git.Git"}
PIP = "pip install {}（或重新安装本工具，依赖会一并装上）"


@dataclass
class Check:
    name: str
    kind: str  # python / package / command
    required: bool
    purpose: str
    hint: dict
    package: str = ""  # kind=package 时的 import 名
    dist: str = ""  # kind=package 时的发行版名（取版本、给安装提示）


CHECKS = (
    Check("python", "python", True, "运行本工具（需要 Python ≥ 3.11）",
          {"linux": "安装 Python 3.11+（如 conda create -n marglot python=3.12）", "macos": "brew install python",
           "windows": "winget install Python.Python.3.12"}),
    Check("fastapi", "package", True, "HTTP 服务", {}, "fastapi", "fastapi"),
    Check("uvicorn", "package", True, "运行本机审阅服务（serve）", {}, "uvicorn", "uvicorn"),
    Check("PyYAML", "package", True, "读取证据与骨架等 YAML 文件", {}, "yaml", "PyYAML"),
    Check("git", "command", True, "稿件历史与改动对比、提交一轮时写快照引用", GIT),
    Check("latexmk", "command", False, "编译并解析（rebuild --compile、按块编辑后自动重编 PDF）", TEXLIVE),
    Check("xelatex", "command", False, "编译中文稿（XeLaTeX）", TEXLIVE),
    Check("pdflatex", "command", False, "编译英文稿（pdfLaTeX）", TEXLIVE),
    Check("bibtex", "command", False, "编译时处理参考文献（BibTeX）", TEXLIVE),
    Check("biber", "command", False, "编译时处理参考文献（biblatex + Biber）", TEXLIVE),
    Check("pdfinfo", "command", False, "统计构建产物 PDF 的页数", POPPLER),
    Check("pdftoppm", "command", False, "证据核实：把 PDF 页裁成图片", POPPLER),
    Check("pdftotext", "command", False, "证据核实：从 PDF 取文字", POPPLER),
    Check("playwright", "package", False, "仅开发：浏览器端测试（还需 playwright install chromium）", {},
          "playwright.sync_api", "playwright"),
)


def platform_key() -> str:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def probe(check: Check) -> dict:
    """返回 {found, version}。"""
    if check.kind == "python":
        version = ".".join(map(str, sys.version_info[:3]))
        return {"found": sys.version_info[:2] >= MIN_PYTHON, "version": version}
    if check.kind == "package":
        try:
            found = importlib.util.find_spec(check.package) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            return {"found": False, "version": ""}
        try:
            return {"found": True, "version": importlib.metadata.version(check.dist)}
        except importlib.metadata.PackageNotFoundError:
            return {"found": True, "version": ""}
    if shutil.which(check.name) is None:
        return {"found": False, "version": ""}
    try:
        proc = tools.run("doctor", [check.name, VERSION_FLAGS[check.name]], timeout=15)
    except (OSError, tools.SubprocessError):
        return {"found": True, "version": ""}
    return {"found": True, "version": first_line(proc.stdout or proc.stderr)}


def install_hints(check: Check) -> dict:
    """三个系统各一句安装提示；Python 包三处相同。"""
    if check.kind == "package":
        return dict.fromkeys(("linux", "macos", "windows"), PIP.format(check.dist))
    return check.hint


def run_checks() -> list[dict]:
    return [{"name": c.name, "required": c.required, "purpose": c.purpose, **probe(c), "install": install_hints(c)}
            for c in CHECKS]


def add_doctor(sub, add_common) -> None:
    doctor = sub.add_parser("doctor", help="检查运行环境、文档 PDF 位置与编译配置")
    add_common(doctor)
    doctor.add_argument("--json", action="store_true", help="以 JSON 输出")


def document_hints(cfg: config.Config, compiler: str, enabled: bool) -> list[str]:
    """只读检查清单与本地文件，不执行稿件中的命令。"""
    hints = []
    for paper in cfg.papers:
        docs, _ = paper.docs()
        for doc in docs:
            where = f"{paper.id}/{doc.id}"
            directory = doc.build_dir
            for lang in doc.langs():
                pdf = doc.pdf(lang)
                if not pdf.is_file() and (doc.lang_dir(lang) / pdf.name).is_file():
                    hints.append(f'{where}.{lang} 找不到 {doc.build_dir}/{pdf.name}，同名 PDF 在主文件旁，请在 '
                                 f'{config.DECLARATION} 的该 [[docs]] 中设 build_dir = "."。')
                    directory = "."
            if doc.build and not enabled:
                hints.append(f'{where} 已配置 build，当前配置关闭了 {compiler}。如需编译，请先核对命令，'
                             f'再从设置 → 插件开启 "{compiler}"，网页选择优先于 [plugins]。')
            elif enabled and not all(lang in doc.build for lang in doc.langs()):
                hints.append(f"{where} 缺少 build 命令，对应语言不会编译。如需编译，请在 {config.DECLARATION} 的该 [[docs]] "
                             f"中设置 {config.build_toml(doc, directory)}")
    return hints


def run_doctor(args, cfg: config.Config, compiler: str, host) -> int:
    rows = run_checks()
    hints = document_hints(cfg, compiler, host.hook("doc.compile") is not None)
    sync = ("双语稿默认使用随包脚本，插件的 tool 优先于论文或 [defaults] 的 sync_tool。单语稿跳过检查。"
            if host.hooks("doc.sync") else "同步检查插件已关闭。")
    path = plugin_settings.settings_path(cfg)
    settings = {"path": str(path), "overrides": plugin_settings.read(path),
                "priority": "网页或 CLI 覆盖 > 主配置 [plugins] > 默认预设"}
    missing = [r["name"] for r in rows if r["required"] and not r["found"]]
    if args.json:
        print(json.dumps({"ok": not missing, "platform": platform_key(), "missing_required": missing, "checks": rows,
                          "hints": hints, "plugin_settings": settings, "sync": sync},
                         ensure_ascii=False, indent=2))
        return 1 if missing else 0
    print(sync)
    print(f"插件优先级为 {settings['priority']}。覆盖文件 {path}（{len(settings['overrides'])} 项）")
    width = max(len(r["name"]) for r in rows)
    print(f"{'项目':<{width}}  {'级别':<4}  {'状态':<6}  {'版本':<40}  用途")
    for r in rows:
        level = "必需" if r["required"] else "可选"
        status = "正常" if r["found"] else "缺失"
        print(f"{r['name']:<{width}}  {level:<4}  {status:<6}  {r['version'][:40]:<40}  {r['purpose']}")
    system = platform_key()
    for r in rows:
        if not r["found"]:
            print(f"  安装 {r['name']}：{r['install'][system]}")
    for hint in hints:
        print(f"  提示：{hint}")
    if missing:
        print(f"必需项缺失：{'、'.join(missing)}")
        return 1
    print("必需项齐全。" + ("" if all(r["found"] for r in rows) else "缺失的可选项只影响对应功能。"))
    return 0
