"""命令行：serve / export / reply / rebuild / dedupe / init-docs / list。

用法（在 tools/paper-review/ 下，或用 ./review 包装脚本在任意目录）：
  python -m marglot serve   --paper my-paper --port 8790
  python -m marglot export  --paper my-paper [--round N|latest|current|all] [--status open|...|all]
  python -m marglot reply   --paper my-paper --id 3 --status addressed --reply "已改"
  python -m marglot reply   --paper my-paper --batch replies.json
  python -m marglot rebuild --paper my-paper [--doc supp | --all] [--compile] [--base zh-en-sync/6]
  python -m marglot rebuild --all-papers                     # 全部论文的全部文档
  python -m marglot init-docs --paper my-paper [--write] # 生成 paper-review.toml（文档清单）
  python -m marglot list                                      # 论文与各自的文档
  python -m marglot evidence <list|show|para|add|import|sign|check|crop|extract> --paper …  # 证据与核实
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import config as configmod
from . import evidence_cli
from . import branding
from .store import Store, StoreError


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=None, help="配置文件（默认 tools/paper-review/config.toml）")
    parser.add_argument("--repo", type=Path, default=None,
                        help="稿件仓库根目录（默认取 config.toml 的 repo）")
    parser.add_argument("--state-dir", type=Path, default=None,
                        help="批注库与缓存的根目录（默认各论文的 paper-session/review/；测试与演示用）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=branding.PACKAGE, description=f"{branding.APP_NAME}：{branding.APP_TAGLINE}",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="启动本机审阅服务（只监听 127.0.0.1）")
    add_common(serve)
    serve.add_argument("--paper", default=None,
                       help="默认打开的论文（编号、目录名或路径）；不给时取第一篇。其他论文在页面上切换")
    serve.add_argument("--port", type=int, default=None, help="端口（默认 config.toml 的 server.port）")
    serve.add_argument("--host", default=None, help="监听地址，只能是 127.0.0.1 / localhost / ::1")
    serve.add_argument("--next-free", action="store_true", help="端口被占用时依次尝试后续端口")

    export = sub.add_parser("export", help="导出批注：JSON + 按段落分组的 Markdown 摘要")
    add_common(export)
    export.add_argument("--paper", required=True)
    export.add_argument("--doc", default="all", help="只导出某个文档（main/supp/…），默认全部文档")
    export.add_argument("--round", default="latest", help="轮次：整数、latest（默认，最近提交的一轮）、current、all")
    export.add_argument("--status", default="all", help="open / addressed / declined / all（默认）")
    export.add_argument("--out", type=Path, default=None, help="输出目录（默认 <state>/exports/）")
    export.add_argument("--print", dest="print_format", choices=("md", "json", "none"), default="none",
                        help="同时把 Markdown 或 JSON 打到标准输出")
    export.add_argument("--no-locations", action="store_true", help="不渲染稿件（导出不带段落位置与摘录）")

    reply = sub.add_parser("reply", help="写回处理状态与回复（单条或批量 JSON）")
    add_common(reply)
    reply.add_argument("--paper", required=True)
    reply.add_argument("--id", type=int, help="批注编号")
    reply.add_argument("--status", choices=("open", "addressed", "declined", "closed"))
    reply.add_argument("--reply", default=None, help="回复内容（显示在网页批注下方）")
    reply.add_argument("--batch", type=Path, help='批量文件：[{"id": 3, "status": "addressed", "reply": "…"}, …]')

    rebuild = sub.add_parser("rebuild", help="重新解析与渲染（稿件修改后），打印统计并通知运行中的服务")
    add_common(rebuild)
    rebuild.add_argument("--paper", default=None)
    rebuild.add_argument("--doc", default=None, help="文档 id（默认 main）")
    rebuild.add_argument("--all", action="store_true", help="重建这篇论文的全部文档")
    rebuild.add_argument("--all-papers", action="store_true", help="重建全部论文的全部文档")
    rebuild.add_argument("--compile", action="store_true", help="先按 paper-review.toml 的 build 命令编译")
    rebuild.add_argument("--base", default=None, help="对比基准 ref（默认：本稿上一个同步 tag）")
    rebuild.add_argument("--supp", action="store_true", help="正文后接补充材料一起解析（旧用法；也可用 --doc supp）")
    rebuild.add_argument("--json", action="store_true", help="以 JSON 输出统计")
    rebuild.add_argument("--no-previews", action="store_true", help="不预先生成缺失的图片预览")

    dedupe = sub.add_parser("dedupe", help="列出疑似重复批注（同轮、同段、同引文、同内容）；默认只读，--apply --yes 才合并")
    add_common(dedupe)
    dedupe.add_argument("--paper", required=True)
    dedupe.add_argument("--dry-run", action="store_true", help="只列出不修改（默认行为）")
    dedupe.add_argument("--apply", action="store_true", help="合并：每组保留最小编号，其余删除（先备份）")
    dedupe.add_argument("--yes", action="store_true", help="确认执行 --apply")

    init = sub.add_parser("init-docs", help="把当前（自动猜测的）文档清单写成 <论文>/paper-review.toml")
    add_common(init)
    init.add_argument("--paper", required=True)
    init.add_argument("--write", action="store_true", help="写入文件（默认只打印）")
    init.add_argument("--force", action="store_true", help="已有 paper-review.toml 时覆盖")

    evidence_cli.add_parser(sub, add_common)
    serve.add_argument("--evidence-repo", type=Path, default=None,
                       help="证据库所在的 papers checkout（默认同 --repo；预览时可指向工作树）")

    listing = sub.add_parser("list", help="列出论文与各自的文档")
    add_common(listing)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = configmod.load(args.config, args.repo)
        if args.command == "list":
            for paper in cfg.papers:
                docs, info = paper.docs()
                print(f"{paper.id}\t{paper.name}\t{paper.source}\t"
                      f"{'声明' if info['declared'] else '自动猜测'}：" + "，".join(
                          f"{d.id}({'/'.join(d.langs())})" for d in docs))
                for error in info["errors"]:
                    print(f"  警告：{error}")
            return 0
        if args.command == "rebuild" and args.all_papers:
            return rebuild_all(cfg, args)
        if args.command in ("serve",) and not args.paper:
            if not cfg.papers:
                raise KeyError("没有可用的论文")
            paper = cfg.papers[0]
        elif not args.paper:
            raise KeyError("需要 --paper")
        else:
            paper = cfg.paper(args.paper)
        if args.command == "serve":
            return serve(cfg, paper, args)
        if args.command == "export":
            return export(cfg, paper, args)
        if args.command == "reply":
            return reply(cfg, paper, args)
        if args.command == "rebuild":
            return rebuild(cfg, paper, args)
        if args.command == "dedupe":
            return dedupe(paper, args)
        if args.command == "init-docs":
            return init_docs(paper, args)
        if args.command == "evidence":
            return evidence_cli.run(cfg, paper, args)
    except (KeyError, ValueError, StoreError, FileNotFoundError, OSError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
        print(f"错误：{message}", file=sys.stderr)
        return 2
    return 0


def open_store(paper, state_dir: Path | None) -> Store:
    return Store(paper.state_dir(state_dir) / "annotations.sqlite", paper.name)


def port_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def serve(cfg, paper, args) -> int:
    import uvicorn

    from .server import check_host, create_app, server_config, write_server_file

    host = check_host(args.host or cfg.host)
    port = args.port or cfg.port
    if not port_free(host, port):
        if not args.next_free:
            print(f"错误：端口 {port} 已被占用（可加 --next-free 自动顺延）", file=sys.stderr)
            return 2
        for candidate in range(port + 1, port + 21):
            if port_free(host, candidate):
                port = candidate
                break
        else:
            print("错误：找不到空闲端口", file=sys.stderr)
            return 2
    app = create_app(cfg, paper.id, args.state_dir, args.evidence_repo.resolve() if args.evidence_repo else None)
    server_files = [p.state_dir(args.state_dir) / "server.json" for p in cfg.papers]
    for path in server_files:
        write_server_file(path, host, port)
    shown = f"[{host}]" if ":" in host else host
    print(f"{branding.APP_NAME_ZH}服务：http://{shown}:{port}/  （默认论文 {paper.name}）", flush=True)
    print(f"远程查看：ssh -L {port}:127.0.0.1:{port} <本机主机名>，再在浏览器打开 http://127.0.0.1:{port}/", flush=True)
    try:
        uvicorn.Server(server_config(app, host, port)).run()
    finally:
        for path in server_files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("port") == port:
                    path.unlink()
            except (OSError, ValueError):
                pass
    return 0


def build_doc(cfg, paper, state_dir: Path | None, base: str | None = None, supp: bool = False,
              doc: str | None = None):
    from .document import PaperState

    state = PaperState(paper, cfg.repo, paper.state_dir(state_dir), paper.doc(doc).id)
    return state, state.get(base_ref=base, include_supp=supp)


def export(cfg, paper, args) -> int:
    from .exporting import export as do_export
    from .exporting import write_export

    from .exporting import resolve_round

    store = open_store(paper, args.state_dir)
    doc_filter = None if args.doc in (None, "", "all") else paper.doc(args.doc).id
    known = paper.docs()[0]
    names = {d.id: d.name for d in known}
    rendered: dict = {d.id: None for d in known}
    status = None if args.status in (None, "", "all") else args.status
    wanted = {n["doc"] for n in store.list(round=resolve_round(store, args.round), status=status, doc=doc_filter)}
    if not args.no_locations:
        for did in [d for d in rendered if d in wanted]:
            try:
                _, built = build_doc(cfg, paper, args.state_dir, doc=did)
                rendered[did] = built.doc
            except Exception as exc:  # noqa: BLE001 - 稿件渲染失败不影响导出批注本身
                print(f"警告：{did} 渲染失败，导出不含该文档的段落位置：{exc}", file=sys.stderr)
    payload, md = do_export(store, rendered.get("main"), args.round, args.status, docs=rendered,
                            doc_filter=doc_filter, doc_names=names)
    out_dir = args.out or paper.state_dir(args.state_dir) / "exports"
    json_path, md_path = write_export(payload, md, out_dir)
    if args.print_format == "md":
        print(md)
    elif args.print_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"count": payload["count"], "round": payload["round"], "status": payload["status"],
                          "json": str(json_path), "markdown": str(md_path)}, ensure_ascii=False))
    return 0


def reply(cfg, paper, args) -> int:
    from .exporting import load_batch

    store = open_store(paper, args.state_dir)
    if args.batch:
        results = store.reply_many(load_batch(args.batch))
        print(json.dumps({"updated": [r["id"] for r in results]}, ensure_ascii=False))
        return 0
    if args.id is None or args.status is None:
        print("错误：单条回复需要 --id 与 --status（或用 --batch 文件）", file=sys.stderr)
        return 2
    result = store.reply(args.id, args.status, args.reply)
    print(json.dumps({"id": result["id"], "status": result["status"], "reply": result["reply"]}, ensure_ascii=False))
    return 0


def dedupe(paper, args) -> int:
    store = open_store(paper, args.state_dir)
    groups = store.duplicate_groups()
    if not groups:
        print("没有疑似重复批注")
        return 0
    for group in groups:
        keep, rest = group[0], group[1:]
        print(f"第 {keep['round']} 轮 · {keep['para_id']} · 保留 #{keep['id']}，重复 "
              + "、".join(f"#{n['id']}" for n in rest) + f" · 创建 {keep['created_at']}")
        print(f"    引文：{(keep.get('quote') or '（无）')[:60]}")
        print(f"    内容：{keep['text'][:80]}")
        for n in rest:
            if n.get("reply"):
                print(f"    #{n['id']} 已有回复：{n['reply'][:60]}")
    total = sum(len(g) - 1 for g in groups)
    print(f"共 {len(groups)} 组，可合并删除 {total} 条")
    if args.apply and not args.dry_run:
        if not args.yes:
            print("未执行：合并会删除批注，请确认后加 --yes 重新运行", file=sys.stderr)
            return 2
        backup = store.backup()
        removed = store.merge_duplicates()
        print(f"已备份到 {backup}；删除 {len(removed)} 条：" + "、".join(f"#{n['id']}" for n in removed))
    else:
        print("只读模式，未修改任何数据（--apply --yes 才合并）")
    return 0


def rebuild(cfg, paper, args) -> int:
    if args.all:
        targets = [d.id for d in paper.docs()[0]]
    else:
        targets = [paper.doc(args.doc).id]
    code = 0
    for did in targets:
        code = max(code, rebuild_one(cfg, paper, did, args))
    return code


def rebuild_all(cfg, args) -> int:
    code = 0
    for paper in cfg.papers:
        for doc in paper.docs()[0]:
            code = max(code, rebuild_one(cfg, paper, doc.id, args))
    return code


def rebuild_one(cfg, paper, did: str, args) -> int:
    from . import builds
    from .server import summary

    state_dir = paper.state_dir(args.state_dir)
    compiled = None
    if args.compile:
        compiled = builds.compile_doc(paper, paper.doc(did), state_dir)
        if compiled.get("skipped"):
            print(f"{paper.name}/{did}：未编译（{compiled['reason']}）", file=sys.stderr)
        elif not compiled["ok"]:
            for lang, info in compiled["langs"].items():
                if not info["ok"]:
                    print(f"{paper.name}/{did} [{lang}] 编译失败（退出码 {info['exit']}），日志 {info['log']}",
                          file=sys.stderr)
    supp = bool(args.supp) and did == "main"
    try:
        state, built = build_doc(cfg, paper, args.state_dir, args.base, supp, did)
    except Exception as exc:  # noqa: BLE001
        print(f"错误：{paper.name}/{did} 解析失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    previews = []
    if not args.no_previews:
        for fid in list(state.figures.items):
            path = state.figures.preview(fid)
            previews.append({"id": fid, "file": str(state.figures.items[fid].source), "preview": str(path) if path else None})
    cache = state_dir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    suffix = "" if did == "main" else f"-{did}"
    (cache / f"document{suffix}.json").write_text(json.dumps(built.doc, ensure_ascii=False), encoding="utf-8")
    stats = built.stats
    (cache / f"stats{suffix}.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2, default=str),
                                               encoding="utf-8")
    notified = notify_server(state_dir, paper.id, args.base, supp, did)
    if args.json:
        print(json.dumps({"paper": paper.id, "doc": did, "summary": summary(stats), "stats": stats,
                          "previews": previews, "notified": notified, "compile": compiled,
                          "base": built.doc["header"]["base"]}, ensure_ascii=False, indent=2, default=str))
        return 0
    base = built.doc["header"]["base"]
    label = paper.name if did == "main" else f"{paper.name}/{did}"
    print(f"{label}：中文 {stats['zh_blocks']} 段，英文 {stats['en_blocks']} 段，对齐 {stats['aligned']}，"
          f"仅中文 {len(stats['zh_only'])}，仅英文 {len(stats['en_only'])}")
    for lang in ("zh", "en"):
        r = stats["render"][lang]
        print(f"  [{lang}] 未识别宏 {r['unknown_macros']} {r['unknown_macro_names'] or ''}；未解析引用 {len(r['unresolved_refs'])}；"
              f"未解析引文 {len(r['unresolved_cites'])}；按源码推算的标签 {len(r['refs_from_source'])}；"
              f"编号与源码不一致 {len(r['ref_mismatch'])}；表格降级为源码 {r['table_fallbacks']}")
    print(f"  对比基准 {base['ref']}（{base['short']}）：本轮修改 {stats['changed']} 处，删除 {stats['deleted']} 段"
          + (f"；{base['note']}" if base.get("note") else ""))
    sync = stats["sync_check"]
    if sync.get("error") == "本文档未参与同步检查":
        print("  同步检查：本文档未参与")
    else:
        print(f"  同步检查：{'可用' if sync['ok'] else '不可用'}，退出码 {sync['exit']}，告警 {dict(sync['warnings'])}")
    if previews:
        missing = [p for p in previews if not p["preview"]]
        print(f"  图片预览 {len(previews) - len(missing)}/{len(previews)}")
    if compiled and not compiled.get("skipped"):
        print(f"  编译：{'成功' if compiled['ok'] else '失败'}，{compiled['seconds']} s")
    print(f"  快照：{cache / f'document{suffix}.json'}；" + ("已通知运行中的服务" if notified else "未发现运行中的服务"))
    return 0


def init_docs(paper, args) -> int:
    from .config import DECLARATION, declaration_toml

    text = declaration_toml(paper)
    target = paper.dir / DECLARATION
    if not args.write:
        print(text)
        print(f"# 写入：python -m marglot init-docs --paper {paper.name} --write", file=sys.stderr)
        return 0
    if target.exists() and not args.force:
        print(f"错误：{target} 已存在（加 --force 覆盖）", file=sys.stderr)
        return 2
    target.write_text(text, encoding="utf-8")
    print(f"已写入 {target}")
    return 0


def notify_server(state_dir: Path, pid: str, base: str | None, supp: bool, doc: str | None = None) -> bool:
    path = state_dir / "server.json"
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    host = info.get("host", "127.0.0.1")
    host = f"[{host}]" if ":" in host else host
    query = []
    if base:
        query.append("base=" + urllib.request.quote(base, safe=""))
    if supp:
        query.append("supp=1")
    if doc and doc != "main":
        query.append("doc=" + urllib.request.quote(doc, safe=""))
    url = f"http://{host}:{info.get('port')}/api/papers/{pid}/rebuild" + ("?" + "&".join(query) if query else "")
    request = urllib.request.Request(url, method="POST", data=b"{}",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False
