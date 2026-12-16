"""将 PDF 字词和分行边界读成左上原点的相对坐标。原件字节和指纹使用同一次读取。"""
from __future__ import annotations

import math
import unicodedata
import xml.etree.ElementTree as ET

from ...tools import SubprocessError


class Page(list):
    """保留原有词序列接口，另外记录不能跨越的版面边界和逐行块号。"""

    def __init__(self):
        super().__init__()
        self.blocks = {}
        self.breaks = []

    def runs(self):
        for start, end in zip(self.breaks, [*self.breaks[1:], len(self)]):
            yield self[start:end]


def _adjacent(previous, current, same_block):
    # Poppler 有时将宽行距的同段文字分成多个 block。只合并同流内紧邻且横向重叠的行。
    left, top, right, bottom = previous
    x, y, r, b = current
    h = max(bottom - top, b - y)
    return (min(right, r) > max(left, x) and top < y <= top + 2.4 * h
            and (same_block or abs(x - left) <= 2.5 * h))


def document(data: bytes, run) -> list[list[list]]:
    try:
        result = run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", "-", "-"],
                     input_data=data, text=False, timeout=25, check=True)
        xml = ET.fromstring(result.stdout)
        pages = []
        for page in xml.iterfind(".//{*}page"):
            width, height = float(page.attrib["width"]), float(page.attrib["height"])
            words = Page()
            for flow_id, flow in enumerate(page.iterfind(".//{*}flow")):
                previous = None
                for block_id, block in enumerate(flow.iterfind("{*}block")):
                    for element in block.iterfind("{*}line"):
                        line = len(words.blocks)
                        box = tuple(float(element.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax"))
                        if not previous or not _adjacent(previous, box, words.blocks[line - 1] == (flow_id, block_id)):
                            if not words.breaks or words.breaks[-1] != len(words):
                                words.breaks.append(len(words))
                        words.blocks[line] = (flow_id, block_id)
                        previous = box
                        for word in element.iterfind("{*}word"):
                            coords = [float(word.attrib[k]) / scale for k, scale in
                                      zip(("xMin", "yMin", "xMax", "yMax"), (width, height, width, height))]
                            if word.text and all(math.isfinite(v) for v in coords):
                                words.append([word.text, line, *(round(min(1, max(0, v)), 6) for v in coords)])
            pages.append(words)
        return pages
    except (SubprocessError, OSError, ET.ParseError, KeyError, ValueError, ZeroDivisionError):
        return []  # 不含文本层、工具缺失或无法读取时交给调用方显示待定位


def compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().replace("\xad", "").split())


def locate(pages, quote: str, page: int | None = None, prefix="", suffix="") -> dict:
    """只返回唯一匹配。先限定指定物理页，再由相邻原文消歧，保留逐行矩形。"""
    target = compact(quote)
    before, after = compact(prefix), compact(suffix)
    missing = {"page": page, "location": "missing", "rects": []}
    if not target:
        return missing
    matches = []
    runs = ((n, run) for n, words in enumerate(pages, 1) if not page or n == page
            for run in (words.runs() if isinstance(words, Page) else [words]))
    for number, words in runs:
        chunks, index = [], []
        for i, word in enumerate(words):
            text = compact(word[0])
            if text.endswith("-") and i + 1 < len(words) and words[i + 1][1] != word[1]:
                text = text[:-1]
            chunks.append(text)
            index.extend([i] * len(text))
        body = "".join(chunks)
        offset = body.find(target)
        while offset != -1:
            end = offset + len(target)
            if body.endswith(before, 0, offset) and body.startswith(after, end):
                if matches:
                    return {**missing, "location": "ambiguous"}
                matches.append((number, words[index[offset]:index[end - 1] + 1]))
            offset = body.find(target, offset + 1)
    if not matches:
        return missing
    number, selected = matches[0]
    lines = {}
    for _, line, x1, y1, x2, y2 in selected:
        left, top, right, bottom = lines.setdefault(line, (x1, y1, x2, y2))
        lines[line] = min(left, x1), min(top, y1), max(right, x2), max(bottom, y2)
    rects = [dict(page=number, x=x, y=y, w=right - x, h=bottom - y)
             for x, y, right, bottom in lines.values() if right > x and bottom > y]
    return {"page": number, "location": "matched", "rects": rects} if rects else missing
