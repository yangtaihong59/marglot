"""依赖边界（AST 检查，不引入 import-linter 之类的依赖）。

1. 核心（marglot/ 下除 ext/ 与组合根 builtin.py 以外的模块，以及旧入口 paper_review/）不导入 ``marglot.ext.*``；
   需要默认插件集合时只经组合根 ``marglot.builtin``（惰性导入）。
2. 每个内置插件单元（``marglot/ext/<名字>.py`` 或 ``marglot/ext/<名字>/`` 包）只导入核心公开模块与自己单元内的模块，
   不导入别的插件单元（也就谈不上导入别人的私有符号），也不导入组合根 ``marglot.builtin``；
   要用别的插件的能力，声明 requires 后经 ``ctx.service`` 取。
3. 插件不导入核心的私有符号（以下划线开头的名字）。
4. 核心文件（后端核心模块与前端壳的公共脚本，见 FRONT_CORE）里不出现任何具体插件名；例外逐条列在 NAME_EXCEPTIONS，并写明原因。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from marglot.builtin import BUILTIN, PRESETS

TOOL = Path(__file__).resolve().parents[1]
PKG = TOOL / "marglot"


def module_name(path: Path) -> str:
    rel = path.relative_to(TOOL).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imports(path: Path) -> list[tuple[str, list[str], int]]:
    return parse_imports(path.read_text(encoding="utf-8"), module_name(path), path.name == "__init__.py")


def parse_imports(source: str, name: str, is_package: bool) -> list[tuple[str, list[str], int]]:
    """(目标模块, 导入的名字, 行号)；相对导入解析成绝对模块名。"""
    package = name if is_package else name.rsplit(".", 1)[0]
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out += [(a.name, [], node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                target = ".".join(base + ([node.module] if node.module else []))
            else:
                target = node.module or ""
            names = [a.name for a in node.names]
            out.append((target, names, node.lineno))
            # from <包> import <子模块>：子模块本身也是导入目标
            out += [(f"{target}.{n}", [], node.lineno) for n in names]
    return out


def unit_of(module: str) -> str | None:
    """marglot.ext.<名字>[.*] → <名字>；不是插件模块时为 None。"""
    parts = module.split(".")
    return parts[2] if len(parts) >= 3 and parts[:2] == ["marglot", "ext"] else None


def is_module(module: str) -> bool:
    rel = Path(*module.split("."))
    return (TOOL / rel).with_suffix(".py").is_file() or (TOOL / rel / "__init__.py").is_file()


CORE_FILES = sorted(p for p in PKG.glob("*.py") if p.name != "builtin.py") + sorted((TOOL / "paper_review").glob("*.py"))
EXT_FILES = sorted((PKG / "ext").rglob("*.py"))


def test_presets_only_select_optional_builtins():
    optional = {p.name for p in BUILTIN if not p.default}
    for preset in PRESETS.values():
        assert set(preset) <= optional
        assert len(preset) == len(set(preset))


def test_core_does_not_import_plugins():
    bad = []
    for path in CORE_FILES:
        for target, _, line in imports(path):
            if target == "marglot.ext" or target.startswith("marglot.ext."):
                bad.append(f"{path.relative_to(TOOL)}:{line} → {target}")
    assert not bad, "核心导入了插件模块（只能经 marglot.builtin）：\n" + "\n".join(bad)


def test_plugins_do_not_import_each_other_or_the_registry():
    bad = []
    for path in EXT_FILES:
        own = unit_of(module_name(path))
        for target, _, line in imports(path):
            other = unit_of(target)
            if other is not None and other != own and is_module(target):
                bad.append(f"{path.relative_to(TOOL)}:{line} → {target}（插件 {own} 导入了插件单元 {other}）")
            if target == "marglot.builtin":
                bad.append(f"{path.relative_to(TOOL)}:{line} → marglot.builtin（插件不得导入组合根）")
    assert not bad, "插件之间互相导入：\n" + "\n".join(bad)


def test_plugins_do_not_import_private_core_symbols():
    bad = []
    for path in EXT_FILES:
        own = unit_of(module_name(path))
        for target, names, line in imports(path):
            if unit_of(target) == own or not target.startswith("marglot"):
                continue
            private = [n for n in names if n.startswith("_") and n != "__future__"]
            if private:
                bad.append(f"{path.relative_to(TOOL)}:{line} → {target}.{', '.join(private)}")
    assert not bad, "插件导入了核心的私有符号：\n" + "\n".join(bad)


def test_boundary_checker_catches_violations():
    """检查器自测：伪造的越界导入（相对、绝对、经包导入子模块）都能解析到对方插件单元或组合根。"""
    src = ("from ..latex import pipeline\nfrom marglot.ext.figures import registry\nfrom ...builtin import BUILTIN\n"
           "from .. import katex\nfrom . import own\n")
    found = parse_imports(src, "marglot.ext.probe.mod", False)
    units = {unit_of(t) for t, _, _ in found if unit_of(t)}
    assert units == {"latex", "figures", "katex", "probe"}
    assert "marglot.builtin" in [t for t, _, _ in found]
    hits = name_hits_text("x = enabled('toc')\ny = 'tocs'\nz = ext('diff-rounds')\n")
    assert [h[1] for h in hits] == ["toc", "diff-rounds"]
    assert [h[1] for h in name_hits_text("re.search(x); url.search = x; enabled('search')")] == ['search']


# ---------------------------------------------------------------------------
# 核心文件不按名字认插件
# ---------------------------------------------------------------------------

NAMES = sorted({p.name for p in BUILTIN}, key=len, reverse=True)
# 前端壳的公共脚本（应用与文档扩展在 static/shell/apps、static/shell/ext 与 drafts.js，各自属于一个插件）
FRONT_CORE = [TOOL / "static" / "shell" / f"{name}.js" for name in (
    "wm-core", "wm-keys", "wm-view", "shell", "review", "quote", "sentence", "doc-render", "zoom", "review-bar", "poll", "remote",
    "touch")]
# 窗口管理器里 floats 是浮动窗口层的字段名（DESIGN.md §2），与插件 floats（浮动体位置）无关
FRONT_WORDS = {"static/shell/wm-core.js": {"floats"}, "static/shell/wm-view.js": {"floats"},
               "marglot/search.py": {"search"}}  # 公共服务路由/存储名字，不判断插件身份
# (文件, 行内必须包含的片段, 原因)。每一条都是插件名作为普通词或冻结的外部格式出现，而不是核心在识别插件。
NAME_EXCEPTIONS = [
    ("marglot/plugins.py", "search=[key for key, source", "开发者服务目录的公开能力字段，不判断插件身份"),
    ("marglot/cli.py", "init-docs", "模块文档字符串即 --help 的 epilog，验收要求帮助文本与 62aaa4a 逐字一致"),
    ("marglot/cli.py", "evidence <list|show", "同上（--help 的 epilog）"),
    ("marglot/cli.py", "--base zh-en-sync/6", "同上（--help 的 epilog；zh-en-sync/6 是 Git tag 示例）"),
    ("marglot/config.py", '"figures", "sections"', "SKIP_DIRS 里的 figures 是论文目录下的图片目录名，与插件无关"),
    ("marglot/document.py", '"toc"', "/document 响应的字段名（目录数据，属于段落模型），须与 62aaa4a 逐字节一致"),
    ("marglot/migrate_langs.py", '".toc"', "LaTeX 编译产物的扩展名（.toc 文件），迁移时挪进 build/，与目录插件无关"),
    ("marglot/briefs_md.py", '"toc": outline', "简报 /document 响应的目录字段名，与核心 document.py 保持一致"),
    ("marglot/document.py", '"figures": sum', "stats 的字段名（kind=figure 的块数），须与 62aaa4a 逐字节一致"),
    ("static/shell/shell.js", "'evidence'（{ pid }", "壳内事件名的说明：证据应用改了数据时发出，壳只转发"),
    ("static/shell/touch.js", "a.name === 'toc'", "触屏底部栏的“目录”是固定入口（DESIGN.md §7），按应用名找，插件关闭时按钮隐藏"),
    ("static/shell/touch.js", "env.showApp('toc'", "同上（点底部栏“目录”打开应用）"),
    ("static/shell/touch.js", "env.plugins.has('pdf-view')", "段落操作条的“PDF 定位”是固定入口（DESIGN.md §7），插件关闭时不显示"),
]


def name_hits(path: Path) -> list[tuple[int, str, str]]:
    return name_hits_text(path.read_text(encoding="utf-8"))


def name_hits_text(text: str) -> list[tuple[int, str, str]]:
    """插件名作为独立的词出现（前后不是字母、数字、下划线或连字符）。"""
    hits = []
    pattern = re.compile(r"(?<![A-Za-z0-9_-])(" + "|".join(re.escape(n) for n in NAMES) + r")(?![A-Za-z0-9_-])")
    for no, line in enumerate(text.splitlines(), 1):
        for m in pattern.finditer(line):
            # search 是标准正则方法和 URL 属性，同名不构成插件判断；字符串仍检查。
            if m[1] == 'search' and m.start() and line[m.start()-1] == '.':
                continue
            hits.append((no, m[1], line.strip()))
    return hits


def test_core_files_do_not_name_plugins():
    bad = []
    used = set()
    for path in [*CORE_FILES, *FRONT_CORE]:
        rel = path.relative_to(TOOL).as_posix()
        for no, name, line in name_hits(path):
            if name in FRONT_WORDS.get(rel, ()):
                continue
            ok = [i for i, (f, frag, _) in enumerate(NAME_EXCEPTIONS) if f == rel and frag in line and name in frag]
            if ok:
                used.update(ok)
                continue
            bad.append(f"{rel}:{no} [{name}] {line[:120]}")
    assert not bad, "核心文件里出现了具体插件名：\n" + "\n".join(bad)
    assert used == set(range(len(NAME_EXCEPTIONS))), "例外清单里有不再需要的条目：" + str(
        [NAME_EXCEPTIONS[i] for i in range(len(NAME_EXCEPTIONS)) if i not in used])
