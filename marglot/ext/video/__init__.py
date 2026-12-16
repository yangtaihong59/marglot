"""Marglot 可选视频审阅插件。"""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager

from fastapi import HTTPException, Request, Response

from ...plugins import Plugin, PluginContext
from .links import resolve_video
from .media import stream
from .review import Review


def add_parser(sub, add_common):
    parser = sub.add_parser("video", help="视频审阅：列出视频版本、批注，以 Agent 身份回复，frame 输出原帧 JPEG")
    add_common(parser)
    parser.add_argument("action", choices=("list", "reply", "frame"))
    parser.add_argument("--paper", required=True)
    parser.add_argument("--version", help="完整版本 ID，省略时列出全部视频版本")
    parser.add_argument("--note", help="批注 ID")
    parser.add_argument("--text", help="回复内容")


def run(cfg, paper, args):
    review = Review(paper.dir, paper.state_dir(args.state_dir))
    if args.action == "frame":
        if not (args.version and args.note) or sys.stdout.isatty():
            raise ValueError("frame 需要 --version、--note 并将标准输出重定向到 JPEG 文件")
        sys.stdout.buffer.write(review.frame(args.version, args.note))
        return 0
    if args.action == "reply":
        if not (args.version and args.note and args.text):
            raise ValueError("reply 需要 --version、--note 和 --text")
        result = review.respond(args.version, args.note, {"action": "reply", "text": args.text}, author="agent")
    elif args.version:
        result = {"version": args.version, "notes": review.notes(args.version)}
    else:
        result = review.versions()
    print(json.dumps(result, ensure_ascii=False))
    return 0


def routes(app, services):
    registry = services["registry"]
    base = "/api/papers/{pid}/video"
    item = base + "/{version}"

    @contextmanager
    def review(pid):
        paper = registry.paper(pid)
        if not any(p.dir == paper.dir for p in registry.cfg.papers):
            raise HTTPException(404, "请选择一篇论文")
        try:
            yield Review(paper.dir, registry.state_dir(pid))
        except KeyError as exc:
            raise HTTPException(404, exc.args[0]) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get(base)
    def versions(pid: str):
        with review(pid) as store:
            return store.versions()

    @app.post(base)
    def add(pid: str, data: dict):
        if not isinstance(data.get("path"), str):
            raise HTTPException(400, "需要 video/ 下的相对路径")
        with review(pid) as store:
            return store.versions(data["path"])

    @app.api_route(item + "/media", methods=["GET", "HEAD"])
    def media(pid: str, version: str, request: Request):
        with review(pid) as store:
            return stream(request, *store.open(version))

    @app.get(item + "/notes")
    def notes(pid: str, version: str):
        with review(pid) as store:
            return {"notes": store.notes(version)}

    @app.post(item + "/notes", status_code=201)
    def create(pid: str, version: str, data: dict):
        with review(pid) as store:
            return store.create(version, data)

    @app.post(item + "/notes/{note}")
    def respond(pid: str, version: str, note: str, data: dict):
        with review(pid) as store:
            return store.respond(version, note, data)

    @app.get(item + "/notes/{note}/frame")
    def frame(pid: str, version: str, note: str):
        with review(pid) as store:
            return Response(store.frame(version, note), media_type="image/jpeg",
                            headers={"Cache-Control": "private, no-store"})


def dispatch(registry, pid, action, key, target, data):
    paper = registry.paper(pid)
    if not any(p.dir == paper.dir for p in registry.cfg.papers):
        raise HTTPException(404, "请选择一篇论文")
    version = target.get("version")
    if not version:
        raise ValueError("请指定视频版本")
    store = Review(paper.dir, registry.state_dir(pid))
    if action == "create":
        return store.create(version, data)
    return store.respond(version, key, dict(data, action="accept" if action == "close" else action))


def setup(ctx: PluginContext):
    ctx.add_note_source("video", actions=("create", "reply", "revise", "close", "reopen"),
                        scan=Review.scan_notes, dispatch=dispatch)
    ctx.add_link("video", path=("paper", "version"), query=("t", "end", "note"), title="视频",
                 resolve=resolve_video, version_field="version")
    ctx.add_routes(routes)
    ctx.add_command("video", add_parser, run, mcp=False)
    ctx.add_script("static/shell/apps/video.js")
    ctx.add_style("static/video.css")


VIDEO = Plugin(name="video-review", display_name="视频审阅", category="批注与协作轮次", version="1",
               default=False, summary="按秒或时间段给论文视频加截图、画面标记和批注，分版本跟踪回复。",
               setup=setup, capabilities=("read:<论文>/video/*.mp4", "write:<state>/video/reviews.sqlite"))
