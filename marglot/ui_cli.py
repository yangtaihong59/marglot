"""核心命令 ui 与 reads：界面上的操作与已读，在命令行（因而也在 MCP）里同样能做。

  python -m marglot ui clients                                   # 已连接的页面（最近活跃的在前）
  python -m marglot ui layout   [--client ID]                    # 页面当前的工作区、窗口、各窗口的论文 / 文档 / 视图、焦点
  python -m marglot ui open     --app doc [--paper P] [--doc D] [--lang CODE] [--workspace N]
  python -m marglot ui open     --app notes [--round focus|cur|all|28] [--status replied|any]
  python -m marglot ui goto     --paper P [--doc D] --para ID [--sentence N | --quote "…"] [--lang CODE] [--pdf]
  python -m marglot ui workspace N [--paper P]
  python -m marglot ui focus    --window w3
  python -m marglot ui close    --window w3
  python -m marglot ui close-workspace N
  python -m marglot ui view     --window w3 LANG|both|LANG1|LANG2
  python -m marglot ui briefs   [--workspace N]
  python -m marglot reads list   --paper P [--doc D] [--para ID …]
  python -m marglot reads mark   --paper P [--doc D] (--all | --para ID [--para ID …])
  python -m marglot reads unmark --paper P [--doc D] --para ID [--para ID …]

ui 指令经运行中的服务（各论文状态目录里的 server.json）推给页面，页面执行完应答（默认等 5 秒）；
不给 --client 时发给最近活跃的页面。输出一律是 JSON。设计见 static/DESIGN.md §10。
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

from . import gitinfo
from . import store as storemod
from .output import compact, emit, next_step, read_step
from .document import build_doc, manuscript_prefix


# ---------------------------------------------------------------- ui
def _leaf(actions, name: str, help_text: str, add_common) -> argparse.ArgumentParser:
    p = actions.add_parser(name, help=help_text)
    add_common(p)
    p.add_argument("--client", default=None, help="页面编号（ui clients 列出；默认最近活跃的页面）")
    p.add_argument("--timeout", type=float, default=5.0, help="等页面应答的秒数（默认 5）")
    return p


def add_ui(sub, add_common) -> None:
    ui = sub.add_parser("ui", help="遥控已打开的页面：列出页面、读布局、开窗、跳到段落或句子、切工作区、聚焦 / 关闭窗口或工作区、切视图",
                        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    actions = ui.add_subparsers(dest="action", required=True)
    add_common(actions.add_parser("clients", help="已连接的页面：编号、最近活跃时间、当前工作区、设备形态"))
    _leaf(actions, "layout", "读取页面当前的布局（工作区、窗口、应用、各窗口的论文 / 文档 / 视图、焦点）", add_common)
    p = _leaf(actions, "open", "打开窗口（与启动器相同：在焦点窗口处 dwindle 切分）", add_common)
    p.add_argument("--app", required=True, help="应用 ID，如 doc（阅读）、notes（批注列表）、help（帮助）、pdf（PDF）。可用 ID 见 ui layout 的 apps")
    p.add_argument("--paper", default=None, help="论文（默认当前工作区的论文）")
    p.add_argument("--doc", default=None, help="文档 id（阅读窗口默认 main）")
    p.add_argument("--lang", default=None, help="语言（取自论文配置的 langs）：阅读窗口的单语视图、PDF 的语言")
    p.add_argument("--workspace", type=int, default=None, choices=range(1, 10), help="先切到工作区 N")
    p.add_argument("--round", default=None, help="批注列表窗口的轮次筛选：focus（本轮 + 待处理）、cur、all 或轮次号，如 28")
    p.add_argument("--status", default=None, choices=(*storemod.STATUSES, "any"),
                   help="批注列表窗口的状态筛选（any = 全部状态）")
    p = _leaf(actions, "goto", "跳到段落或句子，高亮这一句与另一种语言里的对应句", add_common)
    p.add_argument("--paper", required=True, help="论文（编号、目录名或路径）")
    p.add_argument("--doc", default="main", help="文档 id（默认 main）")
    p.add_argument("--para", required=True, help="段落编号")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--sentence", type=int, default=None, help="段内第 N 句（从 1 数，按 --lang 一侧分句，默认中文）")
    which.add_argument("--quote", default=None, help="句中的一段文字（不给 --lang 时先找中文、再找英文）")
    p.add_argument("--lang", default=None, help="--sentence / --quote 按哪种语言")
    p.add_argument("--pdf", action="store_true", help="PDF 窗口也跳到这一句（没有 PDF 窗口时在旁边新开）")
    p = _leaf(actions, "workspace", "切换工作区，给了论文时绑定（空工作区按首次打开的版面开文档）", add_common)
    p.add_argument("n", type=int, choices=range(1, 10), help="工作区 1–9")
    p.add_argument("--paper", default=None, help="绑定的论文")
    p = _leaf(actions, "close-workspace", "关闭整个工作区（全部窗口并解除论文绑定；页面上给撤销提示）", add_common)
    p.add_argument("n", type=int, choices=range(1, 10), help="工作区 1–9")
    for name, text in (("focus", "聚焦窗口（在别的工作区时先切过去）"), ("close", "关闭窗口")):
        _leaf(actions, name, text, add_common).add_argument("--window", required=True, help="窗口编号，如 w3（ui layout 列出）")
    p = _leaf(actions, "view", "阅读窗口的视图：单语言（语言代码）、双栏（both，或 LANG1|LANG2 指定左右）", add_common)
    p.add_argument("--window", required=True, help="窗口编号")
    p.add_argument("view", help="语言代码（zh、en、es…）；both = 前两种语言双栏；LANG1|LANG2 = 指定左右两栏")
    p = _leaf(actions, "briefs", "打开简报（左简报列表，右首条等用户决定的简报）", add_common)
    p.add_argument("--workspace", type=int, default=None, choices=range(1, 10), help="指定工作区 1–9（默认复用已有简报工作区或空工作区）")


def server_url(cfg, state_dir: Path | None, *, paper=None) -> str:
    """运行中的服务的地址（serve 在每篇论文的状态目录里写 server.json）。"""
    for candidate in cfg.papers if paper is None else (paper,):
        try:
            info = json.loads((candidate.state_dir(state_dir) / "server.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        host = info.get("host", "127.0.0.1")
        return f"http://{f'[{host}]' if ':' in host else host}:{info['port']}/"
    raise FileNotFoundError("没有运行中的服务（先 marglot serve；--state-dir 要与服务一致）")


def call(base: str, path: str, body: dict | None = None, timeout: float = 30) -> dict:
    """请求服务的 /api/…；HTTP 错误换成 ValueError（带服务端给的说明），连不上换成 OSError。"""
    data = None if body is None else json.dumps(body).encode()
    headers = {} if body is None else {"X-Paper-Review": "1", "Content-Type": "application/json"}
    request = urllib.request.Request(base + "api/" + path, data=data, headers=headers, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail")
        except ValueError:
            detail = None
        raise ValueError(detail or f"服务返回 {exc.code}") from None
    except urllib.error.URLError as exc:
        raise OSError(f"连不上服务 {base}：{exc.reason}") from None


def ui_args(cfg, args) -> dict:
    """命令行参数 → 指令参数（论文换成编号；没给的不传）。"""
    keys = {"open": ("app", "paper", "doc", "lang", "workspace", "round", "status"),
            "goto": ("paper", "doc", "para", "sentence", "quote", "lang", "pdf"),
            "workspace": ("n", "paper"), "focus": ("window",), "close": ("window",), "close-workspace": ("n",),
            "view": ("window", "view"), "briefs": ("workspace",)}
    out = {k: getattr(args, k) for k in keys.get(args.action, ()) if getattr(args, k) not in (None, False)}
    if "paper" in out:
        out["paper"] = cfg.paper(out["paper"]).id
    return out


def run_ui(cfg, args) -> int:
    base = server_url(cfg, args.state_dir)
    if args.action == "clients":
        out = call(base, "ui/clients")
    else:
        out = call(base, "ui/command", {"client": args.client, "action": args.action, "args": ui_args(cfg, args),
                                        "timeout": args.timeout}, timeout=args.timeout + 10)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------- reads
def add_reads(sub, add_common) -> None:
    reads = sub.add_parser("reads", help="已读：列出、标为已读、取消已读（与网页上的“标为已读”同一份记录）")
    actions = reads.add_subparsers(dest="action", required=True)
    for name, text in (("list", "列出已读的段落（JSON）"), ("mark", "标为已读（记下当前段落内容与稿件版本）"),
                       ("unmark", "取消已读")):
        p = actions.add_parser(name, help=text)
        add_common(p)
        p.add_argument("--paper", required=True, help="论文（编号、目录名或路径）")
        p.add_argument("--doc", default="main", help="文档 id（默认 main）")
        target = p.add_mutually_exclusive_group(required=True) if name == "mark" else p
        target.add_argument("--para", dest="paras", action="append", required=name == "unmark",
                            help="段落编号（可重复，list 按段返回时间与版本指纹）")
        if name == "mark":
            target.add_argument("--all", action="store_true", help="标记当前文档中所有未读或读后有改动的正文段（任一语言存在）")


def row_shas(row: dict) -> dict:
    """行里各语言段落的内容摘要 {语言: sha}（缺段的语言不出现）。"""
    cells = row.get("cells") or {}
    return {lang: cell["sha"] for lang, cell in cells.items() if cell and cell.get("sha")}


def needs_read(row: dict, mark: dict | None) -> bool:
    """与阅读窗口视图的 countable 和 readState 一致：任一语言存在该段，且未读或读后有改动。"""
    shas = row_shas(row)
    if row["type"] != "block" or row.get("deleted") or not shas:
        return False
    if not mark:
        return True
    read = mark.get("shas") or {lang: mark.get(f"{lang}_sha") for lang in ("zh", "en")}
    return any(sha != read.get(lang) for lang, sha in shas.items())


def run_reads(cfg, paper, args) -> int:
    store = storemod.open_store(paper, args.state_dir)
    did = paper.doc(args.doc).id
    paras = args.paras
    if args.action == "mark":
        # 与网页相同：记下段落各语言的内容摘要（读后有改动据此判断）与读时的稿件版本。
        _, built = build_doc(cfg, paper, args.state_dir, doc=did)
        rows = {r.get("id") or r.get("key"): r for r in built.doc["rows"]}
        if args.all:
            before = store.reads(did)
            paras = [pid for pid, row in rows.items() if needs_read(row, before.get(pid))]
        missing = [p for p in paras if p not in rows]
        if missing:
            raise KeyError(f"{paper.name}/{did} 里没有段落：{', '.join(missing)}")
        if paras:
            items = [{"para_id": pid, "shas": row_shas(rows[pid])} for pid in paras]
            commit = gitinfo.read_snapshot(cfg.repo, manuscript_prefix(paper, cfg.repo), f"refs/paper-review/{paper.name}/reads")
            store.set_reads(items, doc=did, commit_sha=commit)
    elif args.action == "unmark":
        store.set_reads([{"para_id": pid, "read": False} for pid in paras], doc=did)
    reads = store.reads(did)
    out = {"paper": paper.id, "doc": did, "count": len(reads)}
    if args.action == "mark" and args.all:
        out["marked"] = len(paras)
        step = read_step(args, "reads", "list", doc=did)
    elif args.action != "list":
        out["paras"] = args.paras
        step = read_step(args, "reads", "list", doc=did, paras=args.paras)
    elif args.paras:
        out["reads"] = {k: reads[k] for k in args.paras if k in reads}
        step = read_step(args, "reads", "list", doc=did) if not out["reads"] else None
    else:
        out["reads"] = list(reads)
        step = (read_step(args, "reads", "list", doc=did, paras=[next(iter(reads))]) if reads
                else next_step("reads", action="help", topic="list"))
    if step:
        out["nextSteps"] = [step]
    hint = "用 --para 只看选段。" if args.action == "list" else (
        f"已处理 {len(paras)} 段，见 {paper.id}/{did} 的 reads list，勿重写。")
    return emit(compact(out) + "\n", hint=hint)
