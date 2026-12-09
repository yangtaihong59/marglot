"""SyncTeX：把段落（源文件的行范围）映射到 PDF 上的位置（页、纵坐标），供 PDF 阅读器与段落视图同步。

读 <build>/<stem>.synctex.gz（编译时加 -synctex=1）。记录形如 ``[tag,line:h,v:W,H,D``（盒子）、``x tag,line:h,v`` 等；
坐标单位是 sp × Unit，加上头部的 X/Y Offset（XeTeX 为 1 英寸，pdfTeX 为 0）后换算成 PDF 的 bp（1/72 英寸），
原点在页面左上角，纵坐标向下增大。
"""

from __future__ import annotations

import bisect
import gzip
import re
from collections import Counter
from pathlib import Path

RECORD = re.compile(r"^([\[\(hvxkg$])(\d+),(\d+):(-?\d+),(-?\d+)(?::(-?\d+),(-?\d+),(-?\d+))?")
BP_PER_SP = 72 / 72.27 / 65536
HEADLINE = 40  # bp：页眉所在的页顶区域
GAP = 24  # bp：同一栏里两条记录相隔超过它就分成两带


def parse(path: Path) -> tuple[dict[int, str], list[tuple[int, int, int, float, float, float]], list[float]]:
    """返回 (tag → 源文件路径, 记录列表, 行盒左缘)；记录为 (tag, 行, 页, x, 顶, 底)，单位 bp；行盒左缘是各 hbox
    记录的横坐标（判断分栏用）。"""
    inputs: dict[int, str] = {}
    records: list[tuple[int, int, int, float, float, float]] = []
    line_x: list[float] = []
    unit = 1.0
    mag = 1.0
    xoff = yoff = 0  # XeTeX（Output:xdv）的坐标相对 TeX 原点，头部记着 1 英寸的偏移；pdfTeX 为 0
    page = 0
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("Input:"):
                _, tag, name = line.rstrip("\n").split(":", 2)
                inputs[int(tag)] = name
            elif line.startswith("Unit:"):
                unit = float(line[5:])
            elif line.startswith("X Offset:"):
                xoff = int(line[9:])
            elif line.startswith("Y Offset:"):
                yoff = int(line[9:])
            elif line.startswith("Magnification:"):
                mag = float(line[14:]) / 1000 or 1.0
            elif line.startswith("{"):
                page = int(line[1:])
            else:
                m = RECORD.match(line)
                if not m or not page:
                    continue
                scale = BP_PER_SP * unit * mag
                x = (int(m[4]) + xoff) * scale
                v = (int(m[5]) + yoff) * scale
                # 输出例程里零位置（左缘）与页眉（页顶 40 bp 以内）的记录：分页时页眉记在正在排的那一段名下，不代表段落位置
                if v < HEADLINE or int(m[4]) == 0:
                    continue
                if m[1] in "[(" and m[7] is not None:
                    height = int(m[7]) * scale
                    if m[1] == "[" and height > 200:  # 整页、整栏的大盒子不代表具体位置
                        continue
                    top, bottom = v - min(height, 24), v + min(int(m[8]) * scale, 12)  # 高盒子（整段公式、表格行）只取基线附近
                else:
                    top, bottom = v - 8, v + 2
                records.append((int(m[2]), int(m[3]), page, x, top, bottom))
                if m[1] == "(":
                    line_x.append(x)
    return inputs, records, line_x


def right_column(line_x: list[float]) -> float:
    """右栏左缘的横坐标（双栏时）：行盒左缘里最常见的值是左栏左缘，比它大 100 bp 以上的最常见值（且出现得够多）
    是右栏左缘；单栏时为无穷大。分栏判断用“横坐标 ≥ 右栏左缘 − 5”，左栏行内的记录不会被误判到右栏。"""
    counts = Counter(round(x) for x in line_x)
    if not counts:
        return float("inf")
    left, n_left = counts.most_common(1)[0]
    right = [(n, x) for x, n in counts.items() if x > left + 100]
    if not right:
        return float("inf")
    n, x = max(right)
    return float(x) - 5 if n >= 0.2 * n_left else float("inf")


def para_positions(path: Path, compile_dirs: list[Path], blocks: dict[str, list[tuple[Path, int]]]) -> tuple[dict[str, list], float]:
    """各段落在 PDF 上的范围：{段落: [起始页, 顶, 结束页, 底, 左, 右, 分栏带]}（bp，纵坐标自页顶向下）；
    分栏带为 [页, 栏（0 左 / 1 右）, 顶, 底]，PDF 上一点据此找段（双栏时只按页与纵坐标会认错栏）。
    返回 (各段范围, 右栏的分界横坐标；单栏为 None)。

    blocks：段落 → [(源文件绝对路径, 起始行)]；同一文件里一段占到下一段起始行之前。compile_dirs：源路径为相对路径
    时依次试的编译目录。"""
    inputs, records, line_x = parse(path)
    by_file: dict[Path, int] = {}
    for tag, name in inputs.items():
        p = Path(name)
        candidates = [p] if p.is_absolute() else [d / p for d in compile_dirs]
        for c in candidates:
            try:
                resolved = c.resolve()
            except OSError:
                continue
            if resolved.is_file() or c is candidates[-1]:
                by_file.setdefault(resolved, tag)
                break
    # 每个文件里各段的起始行（升序），行号落在哪一段由二分查找决定。
    starts: dict[int, list[tuple[int, str]]] = {}
    for pid, spots in blocks.items():
        for file, line in spots:
            tag = by_file.get(file.resolve())
            if tag is not None:
                starts.setdefault(tag, []).append((line, pid))
    for lst in starts.values():
        lst.sort()
    keys = {tag: [line for line, _ in lst] for tag, lst in starts.items()}
    grouped: dict[str, list[tuple[int, float, float, float]]] = {}
    for tag, line, page, x, top, bottom in records:
        lst = starts.get(tag)
        if not lst:
            continue
        i = bisect.bisect_right(keys[tag], line) - 1
        if i < 0:
            continue
        pid = lst[i][1]
        # 写在段落标记之后的标题（%%¶ p 下一行就是 \subsubsection{…}，键为 h:<级>:p）只占它自己那一行，其后的正文仍属段 p。
        if pid.startswith("h:") and line > lst[i][0] and i > 0 and pid.split(":", 2)[2].split("#")[0] == lst[i - 1][1]:
            pid = lst[i - 1][1]
        grouped.setdefault(pid, []).append((page, top, bottom, x))
    mid = right_column(line_x)  # 横坐标 ≥ mid 的记录在右栏
    out: dict[str, list] = {}
    for pid, recs in grouped.items():
        # 只取记录最多的那一簇（相邻记录相隔不超过一页）：标题、书签、关键词之类会在别处留下零星记录。
        recs.sort()
        clusters: list[list] = [[recs[0]]]
        for r in recs[1:]:
            if r[0] - clusters[-1][-1][0] > 1:
                clusters.append([])
            clusters[-1].append(r)
        best = max(clusters, key=len)
        first = best[0]
        last = max(best, key=lambda r: (r[0], r[2]))
        xs = [r[3] for r in best]
        # 分栏带：同页同栏的记录按纵坐标连成带，相隔超过 GAP（中间夹着浮动体或别的段）时另起一带。
        by_col: dict[tuple[int, int], list[tuple[float, float]]] = {}
        for page, top, bottom, x in best:
            by_col.setdefault((page, int(x >= mid)), []).append((top, bottom))
        bands = []
        for (page, col), spans in sorted(by_col.items()):
            spans.sort()
            cur = list(spans[0])
            for top, bottom in spans[1:]:
                if top - cur[1] > GAP:
                    bands.append([page, col, round(cur[0], 1), round(cur[1], 1)])
                    cur = [top, bottom]
                else:
                    cur[1] = max(cur[1], bottom)
            bands.append([page, col, round(cur[0], 1), round(cur[1], 1)])
        out[pid] = [first[0], round(first[1], 1), last[0], round(last[2], 1), round(min(xs), 1), round(max(xs), 1), bands]
    return out, (round(mid, 1) if mid != float("inf") else None)
