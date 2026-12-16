"""清单限定的区域批注。图片只读，所有批注按资产标识和内容指纹隔离。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from uuid import uuid4

from fastapi import HTTPException, Response

from .. import activity
from ..objects import reference
from ..plugins import Plugin, PluginContext
from ..sidecar import VersionedRecords

RECT = ("x", "y", "w", "h")


def read(paper, name, limit):
    """仅可打开论文 images 目录下的单层普通文件。目录与文件都不跟随软链接。"""
    if (
        not all(hasattr(os, key) for key in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK"))
        or os.open not in os.supports_dir_fd
    ):
        raise ValueError("本系统不支持安全图片目录读取")
    try:
        directory = os.open(
            paper.dir / "images", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
            with os.fdopen(fd, "rb") as f:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_size > limit
                ):
                    raise ValueError()
                data = f.read(limit + 1)
                if len(data) > limit:
                    raise ValueError()
                return data
        finally:
            os.close(directory)
    except (OSError, ValueError):
        raise ValueError("清单或图片无法安全读取") from None


def manifest(paper):
    if (
        getattr(paper, "is_briefs", False)
        or not (paper.dir / "images" / "manifest.json").exists()
    ):
        return {}
    try:
        value = json.loads(read(paper, "manifest.json", 256 * 1024))
        rows = value["images"]
        if not isinstance(rows, list) or len(rows) > 128:
            raise ValueError()
        out = {}
        for row in rows:
            key, name = row["id"], row["file"]
            title = row.get("title", key)
            if not (
                isinstance(title, str)
                and 0 < len(title) <= 180
                and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key)
                and re.fullmatch(r"[\w-][\w .-]{0,140}\.(?:png|jpe?g)", name, re.I)
                and key not in out
            ):
                raise ValueError()
            out[key] = (name, title)
        return out
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("图片清单格式错误、编号重复或路径无效") from None


def asset(paper, key, expected=None):
    if key not in (entries := manifest(paper)):
        raise KeyError("没有登记这张图片")
    name, title = entries[key]
    raw = read(paper, name, 24 * 1024 * 1024)
    png = name.lower().endswith(".png")
    if not raw.startswith(b"\x89PNG\r\n\x1a\n" if png else b"\xff\xd8\xff"):
        raise ValueError("仅支持 PNG 和 JPEG")
    sha = hashlib.sha256(raw).hexdigest()
    if expected is not None and sha != expected:
        raise HTTPException(409, "图片版本已变化，请刷新")
    return (
        dict(asset=key, title=title, fingerprint=sha),
        raw,
        "image/png" if png else "image/jpeg",
    )


def rect(data):
    try:
        if not isinstance(data, dict) or any(
            type(data[k]) not in (float, int, str) for k in RECT
        ):
            raise ValueError()
        x, y, w, h = (float(data[k]) for k in RECT)
        if (
            all(map(math.isfinite, (x, y, w, h)))
            and x >= 0
            and y >= 0
            and w > 0
            and h > 0
            and x + w <= 1.000000001
            and y + h <= 1.000000001
        ):
            return dict(x=x, y=y, w=w, h=h)
    except (TypeError, ValueError, KeyError, OverflowError):
        pass
    raise ValueError("请在图片内选择有效区域")


def records(state):
    return VersionedRecords(state / "image-review" / "notes.sqlite")


def rows(state, key, sha):
    return next((v["items"] for _, fp, v in records(state).all(key) if fp == sha), [])


def resolve(registry, link):
    paper = registry.paper(link["paper"])
    try:
        info, _, _ = asset(paper, link["asset"], link.get("fingerprint"))
    except KeyError:
        raise ValueError("图片未登记") from None
    if "note" in link:
        notes = rows(registry.state_dir(paper.id), link["asset"], info["fingerprint"])
        note = next((row for row in notes if row["id"] == link["note"]), None)
        if not note:
            raise ValueError("此图片版本没有这条批注")
        if any(k in link for k in RECT) and rect(link) != note["rect"]:
            raise ValueError("批注和矩形不一致")
    elif any(k in link for k in RECT):
        rect(link)
    return dict(link, paper=paper.id)


def write(paper, state, action, key, target, text="", *, agent=False, area=None):
    image, sha = target.get("asset"), target.get("fingerprint")
    if not image or not sha:
        raise ValueError("须指定图片及版本")
    asset(paper, image, sha)
    if action in ("create", "reply", "followup") and (
        not isinstance(text, str) or not text.strip() or len(text) > 10000
    ):
        raise ValueError("请填写一万字以内的内容")
    with records(state).edit(image, sha) as record:
        items = record.setdefault("items", [])
        if action == "create":
            item = dict(
                id=uuid4().hex,
                rect=rect(area),
                history=[],
                text=text.strip(),
                status="open",
            )
            items.append(item)
        else:
            item = next((r for r in items if r["id"] == key), None)
            if not item:
                raise KeyError("图片批注不存在")
            activity.guard(item["history"])
            status = item["status"]
            if status == "closed" and action == "reopen":
                item["status"] = item["history"][-1]["previous"]
            elif status != "closed" and action == "close":
                item["status"] = "closed"
            elif status != "closed" and action in ("followup", "reply"):
                item["status"] = "replied" if agent else "open"
            else:
                raise HTTPException(409, "批注状态已改变")
        item["history"].append(
            dict(
                action=action,
                author="agent" if agent else "user",
                previous=status if action != "create" else "",
                text=text.strip() if action in ("create", "reply", "followup") else "",
                created=activity.clock().isoformat(),
            )
        )
        return item


def dispatch(registry, pid, action, key, target, data):
    return write(
        registry.paper(pid),
        registry.state_dir(pid),
        action,
        key,
        target,
        data.get("text", ""),
        area=data.get("rect"),
    )


def scan(registry, pid):
    paper = registry.paper(pid)
    state = registry.state_dir(pid)
    for image, sha, record in records(state).all():
        try:
            asset(paper, image, sha)
        except (ValueError, KeyError, HTTPException):
            continue
        for item in record["items"]:
            history = item["history"]
            active = [
                h for h in history if h["action"] in ("create", "followup", "reply")
            ]
            pending = item["status"] == "open"
            closed = item["status"] == "closed"
            task = dict(
                item=item["id"],
                id=active[-1]["created"],
                kind="reply",
                status="pending",
                text=active[-1]["text"],
            )
            yield dict(
                id=item["id"],
                ref=reference(
                    "image", dict(paper=pid, asset=image), dict(note=item["id"]), sha
                ),
                target=dict(asset=image, fingerprint=sha),
                location=item["rect"],
                text=item["text"],
                status=item["status"],
                history=history,
                pending=pending,
                closed=closed,
                actions=["reopen"] if closed else ["followup", "close"],
                tasks=[task] if pending else [],
            )


def search(registry, pid):
    paper = registry.paper(pid)
    for key in manifest(paper):
        info, _, _ = asset(paper, key)
        yield dict(
            key=key,
            type="image",
            title=info["title"],
            text=info["title"],
            ref=reference(
                "image", dict(paper=pid, asset=key), version=info["fingerprint"]
            ),
        )


def manifest_stamp(registry, pid):
    # 标题等清单变化使派生搜索失效。命中时解析器另行校验实际内容指纹。
    return hashlib.sha256(
        json.dumps(manifest(registry.paper(pid)), sort_keys=True).encode()
    ).hexdigest()


search.stamp = manifest_stamp


def routes(app, services):
    registry = services["registry"]
    base = "/api/papers/{pid}/images"

    def lookup(pid, key, sha):
        try:
            return asset(registry.paper(pid), key, sha)
        except (KeyError, ValueError):
            raise HTTPException(404, "图片不可用") from None

    @app.get(base)
    def listing(pid: str):
        paper = registry.paper(pid)
        try:
            entries = manifest(paper)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        images = []
        for key, (_, title) in entries.items():
            try:
                images.append(asset(paper, key)[0])
            except ValueError:
                images.append(dict(asset=key, title=title, unavailable=True))
        return dict(images=images)

    @app.get(base + "/{key}/file")
    def file(pid: str, key: str, fingerprint: str):
        _, data, mime = lookup(pid, key, fingerprint)
        return Response(
            data,
            media_type=mime,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
        )

    @app.get(base + "/{key}/notes")
    def notes(pid: str, key: str, fingerprint: str):
        lookup(pid, key, fingerprint)
        return dict(items=rows(registry.state_dir(pid), key, fingerprint))


def add_parser(sub, common):
    cmd = sub.add_parser("image-review", help="查看图片清单、列出批注或按版本回复")
    common(cmd)
    cmd.add_argument("action", choices=("list", "reply"))
    cmd.add_argument("--paper", required=True)
    for field in ("asset", "fingerprint", "note", "text"):
        cmd.add_argument("--" + field)


def run(cfg, paper, args):
    state = paper.state_dir(args.state_dir)
    try:
        if args.action == "reply":
            if not args.note:
                raise ValueError("需要批注编号")
            result = write(
                paper,
                state,
                "reply",
                args.note,
                dict(asset=args.asset, fingerprint=args.fingerprint),
                args.text,
                agent=True,
            )
        elif args.asset:
            result = asset(paper, args.asset, args.fingerprint)[0]
            result["items"] = rows(state, args.asset, result["fingerprint"])
        else:
            result = dict(images=[asset(paper, key)[0] for key in manifest(paper)])
    except (KeyError, HTTPException) as exc:
        raise ValueError("图片、版本或批注不可用") from exc
    print(json.dumps(result, ensure_ascii=False))
    return 0


def setup(ctx: PluginContext):
    ctx.add_routes(routes)
    ctx.add_link(
        "image",
        title="图片",
        path=("paper", "asset"),
        query=("fingerprint", "note", *RECT),
        version_field="fingerprint",
        resolve=resolve,
        describe_object=lambda reg, link: dict(
            preview=manifest(reg.paper(link["paper"]))[link["asset"]][1]
        ),
    )
    ctx.add_note_source(
        "image",
        actions=("create", "followup", "close", "reopen"),
        scan=scan,
        dispatch=dispatch,
    )
    ctx.add_search_source("image", scan=search)
    ctx.add_command("image-review", add_parser, run, mcp=False)
    ctx.add_script("static/shell/apps/image-review.js")
    ctx.add_style("static/image-review.css")


IMAGE_REVIEW = Plugin(
    "image-review",
    "1",
    "按图片版本框选和核查区域",
    setup,
    default=False,
    display_name="图片审阅",
    category="阅读与导航",
    capabilities=("write:<state>/image-review/",),
)
