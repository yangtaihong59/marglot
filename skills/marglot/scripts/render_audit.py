#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0

"""渲染调校辅助：列出 Marglot 没认出的宏与环境，并找出它们在稿件里的用法与定义，给出 [render] 归类建议。

只用标准库。解析统计读自 `python -m marglot rebuild --json` 返回的 cache.stats 文件（不重写解析器），位置与定义由本脚本在源文件里查。
  audit --paper P [--compile] [--repo R] [--state-dir D] [--config C] [--json]   列出问题与建议（只读稿件）
  apply --paper P 名字=处理方式 ...                                             把条目写进论文 paper-review.toml 的 [render]

处理方式取 wrap / drop / text / box / heading（expand 要手写 [render.expand]，见 references/render-tuning.md）。
建议只是建议，由人或 agent 看过用法与定义后再决定写什么。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[3]          # Marglot 源码仓库根目录
SKIP_DIRS = {"build", "paper-session", ".git", "node_modules", "__pycache__", "archive"}
STANDARD_CLASSES = {"article", "book", "report", "letter", "memoir", "beamer", "IEEEtran", "ctexart", "ctexrep",
                    "ctexbook", "elsarticle", "revtex4-2", "amsart", "scrartcl", "scrreprt", "scrbook", "standalone"}
LAYOUT = re.compile(r"\\(?:vspace|hspace|setlength|fontsize|selectfont|song|kai|hei|fangsong|centering|raggedright"
                    r"|noindent|clearpage|newpage|vfill|hfill)\b")


# ---------------------------------------------------------------------------
# 调用 marglot
# ---------------------------------------------------------------------------


def marglot(args: argparse.Namespace, *cmd: str, extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    opts = [x for flag in ("repo", "state_dir", "config") if getattr(args, flag)
            for x in (f"--{flag.replace('_', '-')}", getattr(args, flag))]
    return subprocess.run([sys.executable, "-m", "marglot", *cmd, *opts, *extra], cwd=TOOL, capture_output=True, text=True)


def json_of(proc: subprocess.CompletedProcess) -> dict:
    if proc.returncode != 0:
        sys.exit(f"marglot 失败：{proc.stderr.strip() or proc.stdout.strip()}")
    return json.loads(proc.stdout)


def paper_docs(args: argparse.Namespace) -> tuple[Path, list[dict]]:
    listing = json_of(marglot(args, "list", extra=("--json",)))["papers"]
    paper = next((p for p in listing if args.paper in (p["id"], p["dir"])), None)
    if paper is None:
        sys.exit(f"找不到论文 {args.paper}；可选：{', '.join(p['id'] for p in listing)}")
    repo = Path(args.repo).resolve() if args.repo else None
    return repo, paper


# ---------------------------------------------------------------------------
# 在源文件里找用法与定义
# ---------------------------------------------------------------------------


def tex_files(base: Path, skip: Path | None = None, exts: tuple[str, ...] = (".tex",)) -> list[Path]:
    out = []
    for path in sorted(base.rglob("*")):
        parts = path.relative_to(base).parts
        if path.is_file() and path.suffix in exts and not any(p in SKIP_DIRS for p in parts[:-1]):
            if skip is None or skip not in path.parents:
                out.append(path)
    return out


def snippet(lines: list[str], i: int, after: int = 2) -> str:
    return " / ".join(x.strip() for x in lines[i:i + after + 1] if x.strip())[:220]


def find_use(files: list[Path], name: str, env: bool, base: Path, skip: dict | None) -> dict | None:
    pattern = re.compile(rf"\\begin\{{{re.escape(name)}\*?\}}" if env else rf"\\{re.escape(name)}(?![A-Za-z@])")
    for path in files:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines):
            where = {"file": path.relative_to(base).as_posix(), "line": i + 1}
            if not line.lstrip().startswith("%") and pattern.search(line) and not (
                    skip and (skip["file"], skip["line"]) == (where["file"], where["line"])):   # 跳过定义行本身
                return {**where, "context": snippet(lines, i, 0)}
    return None


def find_definition(files: list[Path], name: str, env: bool, base: Path) -> dict | None:
    n = re.escape(name)
    pattern = re.compile(
        rf"\\(?:re)?newenvironment\*?\s*\{{{n}\}}|\\NewDocumentEnvironment\s*\{{{n}\}}|\\newtheorem\*?\s*\{{{n}\}}" if env else
        rf"\\(?:re)?(?:newcommand|providecommand|DeclareRobustCommand|NewDocumentCommand|newrobustcmd)\*?\s*\{{?\\{n}\}}?(?![A-Za-z@])"
        rf"|\\[gex]?def\s*\\{n}(?![A-Za-z@])|\\let\s*\\{n}(?![A-Za-z@])")
    for path in files:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines):
            if pattern.search(line):
                return {"file": path.relative_to(base).as_posix(), "line": i + 1, "snippet": snippet(lines, i)}
    return None


def suggest(name: str, env: bool, use: dict | None, definition: dict | None) -> dict:
    """[render] 归类建议（只作参考）。"""
    body = definition["snippet"] if definition else ""
    if env:
        if re.search(r"\\(?:chapter|section|subsection)\*?\s*\{", body):
            return {"kind": "heading", "why": "定义的开始代码里有章节命令"}
        why = "定义在论文目录内，按定义体多为版式环境" if definition else "没找到定义，多半来自缺失的模板或宏包"
        return {"kind": "wrap", "why": why + "；只想显示内容用 wrap，整块不要用 drop"}
    if definition and "#1" in body:
        return {"kind": "text", "why": "带参数，显示最后一个参数的文字；若要原样展开改用 [render.expand]"}
    if definition and LAYOUT.search(body):
        return {"kind": "drop", "why": "定义体里是版式命令"}
    if definition:
        return {"kind": "expand", "why": "无参数宏，可在 [render.expand] 写成它的展开文字"}
    if use and re.search(rf"\\{re.escape(name)}\s*[\[{{]", use["context"]):
        return {"kind": "text", "why": "没找到定义；用法带参数，保留参数文字"}
    return {"kind": "drop", "why": "没找到定义；用法不带参数，多半是版式或元数据命令"}


def missing_templates(paper_dir: Path, files: list[Path]) -> list[str]:
    """主文件里 \\documentclass / \\usepackage 引用了、但论文目录里没有、也不是常见标准类的文件。"""
    have = {p.stem for p in tex_files(paper_dir, exts=(".cls", ".sty", ".cfg"))}
    missing: set[str] = set()
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        if "\\begin{document}" not in text:
            continue
        for m in re.finditer(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text):
            if m[1] not in STANDARD_CLASSES and m[1] not in have:
                missing.add(f"{m[1]}.cls")
    return sorted(missing)


# ---------------------------------------------------------------------------
# audit / apply
# ---------------------------------------------------------------------------


def audit(args: argparse.Namespace) -> int:
    repo, paper = paper_docs(args)
    base_repo = repo or TOOL.parents[1]   # 默认 config.toml 的 repo；用了别的 --config 时请同时给 --repo
    paper_dir = base_repo / paper["dir"]
    all_defs = tex_files(paper_dir, exts=(".tex", ".cls", ".sty", ".cfg"))
    report = {"paper": paper["id"], "docs": [], "missing_templates": [], "unknown_total": 0}
    for doc in paper["docs"]:
        extra = ("--json", "--doc", doc["id"], *(("--compile",) if args.compile else ()))
        receipt = json_of(marglot(args, "rebuild", "--paper", paper["id"], extra=extra))
        stats = json.loads((TOOL / receipt["cache"]["stats"]).read_text(encoding="utf-8"))
        root = base_repo / doc["root"]
        entry: dict = {"doc": doc["id"], "langs": {}}
        for lang in doc["langs"]:
            lang_dir = (root / doc["files"][lang]).parent
            skip = root / "zh" if lang == "en" and lang_dir == root else None
            files = tex_files(lang_dir, skip) + (tex_files(root / "shared") if lang == "zh" and lang_dir != root else [])
            report["missing_templates"] = sorted(set(report["missing_templates"]) | set(missing_templates(paper_dir, files)))
            r = stats["render"][lang]
            items = []
            for env, names in (("macro", r["unknown_macro_names"]), ("env", r["unknown_envs"])):
                for raw_name, count in names.items():
                    name = raw_name.lstrip("\\")   # 统计里的宏名带反斜杠
                    definition = find_definition(all_defs, name, env == "env", paper_dir)
                    use = find_use(files, name, env == "env", paper_dir, definition)
                    items.append({"name": name, "type": env, "count": count, "first_use": use, "definition": definition,
                                  "suggest": suggest(name, env == "env", use, definition)})
            report["unknown_total"] += len(items)
            entry["langs"][lang] = {
                "unknown": items, "unresolved_refs": r["unresolved_refs"], "unresolved_cites": r["unresolved_cites"],
                "refs_from_source": len(r["refs_from_source"]), "ref_mismatch": len(r["ref_mismatch"]),
                "table_fallbacks": r["table_fallbacks"]}
        report["docs"].append(entry)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_summary(report)
    return 0


def print_summary(report: dict) -> None:
    print(f"论文 {report['paper']}：未识别的宏/环境共 {report['unknown_total']} 个")
    if report["missing_templates"]:
        print(f"  缺模板文件（论文目录内没有）：{', '.join(report['missing_templates'])}——先把它们放进论文目录，再重新 audit")
    for doc in report["docs"]:
        for lang, data in doc["langs"].items():
            print(f"\n[{doc['doc']}/{lang}] 未解析引用 {len(data['unresolved_refs'])}，未解析引文 {len(data['unresolved_cites'])}，"
                  f"虚线编号（缺 .aux 标签）{data['refs_from_source']}，编号不一致 {data['ref_mismatch']}，表格降级 {data['table_fallbacks']}")
            for item in data["unknown"]:
                use, definition, hint = item["first_use"], item["definition"], item["suggest"]
                label = f"\\begin{{{item['name']}}}" if item["type"] == "env" else f"\\{item['name']}"
                print(f"  {label}  ×{item['count']}  建议 {hint['kind']}（{hint['why']}）")
                if use:
                    print(f"      用法 {use['file']}:{use['line']}  {use['context'][:100]}")
                print("      定义 " + (f"{definition['file']}:{definition['line']}  {definition['snippet'][:100]}" if definition else "没找到"))


def apply(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(TOOL))
    from marglot import config as configmod

    cfg = configmod.load(Path(args.config) if args.config else None, Path(args.repo) if args.repo else None)
    paper = cfg.paper(args.paper)
    for item in args.rules:
        name, _, kind = item.partition("=")
        configmod.set_render_rule(paper, name.strip().lstrip("\\"), kind.strip())
        print(f"已写入 [render] {kind.strip()} ∋ {name.strip()}")
    print(f"文件：{paper.dir / configmod.DECLARATION}；写完请重新 rebuild 再 audit")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("audit", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--paper", required=True)
        p.add_argument("--repo")
        p.add_argument("--state-dir")
        p.add_argument("--config")
        if name == "audit":
            p.add_argument("--compile", action="store_true", help="先编译（缺 .aux 标签时）")
            p.add_argument("--json", action="store_true")
            p.set_defaults(func=audit)
        else:
            p.add_argument("rules", nargs="+", metavar="名字=处理方式")
            p.set_defaults(func=apply)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
