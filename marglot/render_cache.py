"""历史渲染的对比数据。只缓存编号、对齐和对比所需的字段，不序列化渲染器对象或可执行代码。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import zlib
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from .document import Pipeline, file_signature
from .model import Item
from .providers import GitProvider

MEMORY_LIMIT = 6
DISK_LIMIT = 16
DISK_BYTES = 64 * 1024 * 1024
FORMAT = 1


@dataclass
class Comparison:
    items: list[Item]


def compact(rendered: dict) -> dict[str, Comparison]:
    return {lang: Comparison([Item(i.type, i.id, "", 0, tokens=i.tokens, sha=i.sha, level=i.level, label=i.label)
                              for i in result.items]) for lang, result in rendered.items()}


def render_key(pipe: Pipeline) -> str:
    parts = FORMAT, pipe.host.signature, pipe.paper.id, pipe.include_supp, file_signature(pipe.paper, pipe.doc)
    return hashlib.sha256(repr(parts).encode()).hexdigest()


class RenderCache:
    """每文档一份。相同版本共享正在执行的任务；渲染、读盘和等待均在锁外进行。"""

    def __init__(self, directory: Path | None, codec):
        self.directory = directory
        self.pack, self.unpack = codec
        self.lock = threading.Lock()
        self.prune_lock = threading.Lock()
        self.recent = OrderedDict()
        self.pending: dict[str, Future] = {}

    def get(self, pipe: Pipeline, commit: str, signature: str) -> dict[str, Comparison]:
        key = hashlib.sha256(f"{commit}:{signature}".encode()).hexdigest()
        with self.lock:
            if key in self.recent:
                self.recent.move_to_end(key)
                return self.recent[key]
            future = self.pending.get(key)
            if future is None:
                self.pending[key] = job = Future()
        if future is not None:
            return future.result()
        try:
            result = self._load(key)
            if result is None:
                provider = GitProvider(pipe.repo, commit, pipe.doc.root.relative_to(pipe.repo).as_posix(),
                                       prefetch=(".tex", ".cls", ".sty", ".cfg"))
                result = compact(pipe.render_at(provider))
                self._save(key, result)
            with self.lock:
                self.recent[key] = result
                if len(self.recent) > MEMORY_LIMIT:
                    self.recent.popitem(last=False)
            job.set_result(result)
            return result
        except BaseException as exc:
            job.set_exception(exc)
            raise
        finally:
            with self.lock:
                del self.pending[key]

    def _load(self, key: str) -> dict | None:
        if self.directory is None:
            return None
        path = self.directory / f"{key}.zlib"
        try:
            data = json.loads(zlib.decompress(path.read_bytes()))
            if data["key"] != key:
                return None
            result = {lang: Comparison([Item(kind, pid, "", 0, sha=sha, level=level, label=label,
                                             tokens=self.unpack(tokens))
                                        for kind, pid, sha, level, label, tokens in items])
                      for lang, items in data["langs"].items()}
            os.utime(path, None)
            return result
        except (OSError, zlib.error, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
            return None

    def _save(self, key: str, rendered: dict) -> None:
        if self.directory is None:
            return
        tmp = None
        try:
            langs = {lang: [[i.type, i.id, i.sha, i.level, i.label, self.pack(i.tokens)] for i in result.items]
                     for lang, result in rendered.items()}
            data = json.dumps({"key": key, "langs": langs}, ensure_ascii=False, separators=(",", ":"))
            blob = zlib.compress(data.encode(), level=1)
            if len(blob) > DISK_BYTES:
                return
            self.directory.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as f:
                tmp = Path(f.name)
                f.write(blob)
            tmp.replace(self.directory / f"{key}.zlib")
            tmp = None
            with self.prune_lock:
                files = sorted(((p.stat().st_mtime_ns, p) for p in self.directory.glob("*.zlib")), reverse=True)
                total = 0
                for index, (_, path) in enumerate(files):
                    total += path.stat().st_size
                    if index >= DISK_LIMIT or total > DISK_BYTES:
                        path.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError, RecursionError):
            pass  # 缓存不可写时仍然返回内存结果
        finally:
            if tmp:
                with suppress(OSError):
                    tmp.unlink(missing_ok=True)
