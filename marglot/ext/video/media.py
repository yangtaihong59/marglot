"""只读当前论文 video 目录，逐级打开并拒绝符号链接。版本绑定相对路径与完整内容。"""
from __future__ import annotations

import hashlib
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import StreamingResponse


def validate(path: str) -> list[str]:
    parts = path.split("/")
    if (not path.lower().endswith(".mp4") or parts[0] != "video" or len(parts) > 32
            or any(not p or p.startswith(".") for p in parts) or re.search(r"[\\:\x00-\x1f]", path)):
        raise ValueError("只允许论文 video/ 下的 MP4 相对路径")
    return parts


@contextmanager
def folder(root: Path, names: list[str]):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for name in names:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def discover(root: Path) -> list[str]:
    try:
        with folder(root, ["video", "out"]) as fd:
            return ["video/out/" + f for f in sorted(os.listdir(fd))
                    if f.lower().endswith(".mp4") and not f.startswith(".")]
    except OSError:
        return []


def stamp(file) -> str:
    s = os.fstat(file.fileno())
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError("只允许普通视频文件")
    return f"{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}:{s.st_ctime_ns}"


def inspect(root: Path, path: str, known=None):
    parts = validate(path)
    with folder(root, parts[:-1]) as fd:
        raw = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    file = os.fdopen(raw, "rb", buffering=0)
    try:
        token = stamp(file)
        if known and token == known["stamp"]:
            return file, known
        header = file.read(16)
        if len(header) < 16 or header[4:8] != b"ftyp":
            raise ValueError("未识别到 MP4 文件头")
        file.seek(0)
        digest = hashlib.sha256(path.encode() + b"\0")
        while block := file.read(1024 * 1024):
            digest.update(block)
        if stamp(file) != token:
            raise ValueError("视频正在改写，请稍后刷新")
        return file, dict(id=digest.hexdigest(), path=path, stamp=token, size=file.tell(),
                          modified=os.fstat(raw).st_mtime)
    except BaseException:
        file.close()
        raise


def bounds(value: str, size: int) -> tuple[int, int]:
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value.strip(), re.I)
    if not match or not any(match.groups()):
        raise ValueError
    left, right = match.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(int(right), size - 1) if left and right else size - 1
    if start > end:
        raise ValueError
    return start, end


def stream(request: Request, file, row):
    size = row["size"]
    value = request.headers.get("range")
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, no-store", "ETag": '"' + row["id"] + '"'}
    if request.headers.get("if-range", headers["ETag"]) != headers["ETag"]:
        value = None
    try:
        start, end = bounds(value, size) if value is not None else (0, size - 1)
    except ValueError:
        file.close()
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    if value:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    options = dict(status_code=206 if value else 200, headers=headers, media_type="video/mp4")
    if request.method == "HEAD":
        file.close()
        return Response(**options)

    def chunks():
        with file:
            file.seek(start)
            while file.tell() <= end:
                block = file.read(min(256 * 1024, end + 1 - file.tell()))
                if not block or stamp(file) != row["stamp"]:
                    return  # 覆盖中的文件不能继续拼入旧版响应
                yield block

    return StreamingResponse(chunks(), **options)
