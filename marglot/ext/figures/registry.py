"""插图：按 \\graphicspath 找到图文件并登记。PDF 图原样交给浏览器（前端用 pdf.js 按显示宽度渲染，保持矢量清晰），
PNG / JPG 原样发送。

服务端只按登记过的编号提供图片，不接受任意路径。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

EXTENSIONS = ("", ".pdf", ".png", ".jpg", ".jpeg")
MEDIA_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


@dataclass
class FigureRef:
    id: str
    name: str
    source: Path
    url: str

    @property
    def pdf(self) -> bool:
        return self.source.suffix.lower() == ".pdf"

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "url": self.url, "file": self.source.name, "pdf": self.pdf}


class FigureRegistry:
    def __init__(self, paper_id: str, paper_dir: Path, manuscript: Path, graphicspaths: dict[str, list[str]],
                 doc_id: str | None = None):
        self.paper_id = paper_id
        self.paper_dir = paper_dir.resolve()
        self.manuscript = manuscript.resolve()
        self.graphicspaths = graphicspaths
        self.doc_id = doc_id
        # 各语言主文件所在目录（\graphicspath 相对它解析）；未设置时为 <稿件>/zh 与 <稿件>。
        self.bases: dict[str, Path] = {}
        self.items: dict[str, FigureRef] = {}

    def register(self, lang: str, name: str) -> FigureRef | None:
        base = self.bases.get(lang) or (self.manuscript / "zh" if lang == "zh" else self.manuscript)
        dirs = [*self.graphicspaths.get(lang, []), ""]
        for directory in dirs:
            for ext in EXTENSIONS:
                candidate = (base / directory / (name + ext)).resolve()
                if candidate.is_file() and candidate.is_relative_to(self.paper_dir) and candidate.suffix.lower() in MEDIA_TYPES:
                    return self._add(name, candidate)
        # 中文稿可能没有自己的 graphicspath：退回英文稿的。
        if lang == "zh":
            return self.register("en", name)
        return None

    def _add(self, name: str, path: Path) -> FigureRef:
        fid = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]
        try:
            version = int(path.stat().st_mtime)
        except OSError:
            version = 0
        doc_q = f"&doc={self.doc_id}" if self.doc_id and self.doc_id != "main" else ""
        ext = path.suffix.lower().lstrip(".")
        ref = FigureRef(fid, name, path, f"api/papers/{self.paper_id}/figures/{fid}.{ext}?v={version}{doc_q}")
        self.items[fid] = ref
        return ref

    def file(self, fid: str, ext: str) -> Path | None:
        """登记过的图片源文件（扩展名须与登记的一致）；没有时为 None。"""
        ref = self.items.get(fid)
        if ref is None or ref.source.suffix.lower().lstrip(".") != ext or not ref.source.is_file():
            return None
        return ref.source
