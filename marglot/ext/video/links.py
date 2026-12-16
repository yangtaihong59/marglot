"""视频链接只引用登记过的版本，不触发目录扫描、建库或索引写入。"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing

from . import media


def resolve_video(registry, link: dict) -> dict:
    paper = next((p for p in registry.cfg.papers if link.get("paper") in (p.id, p.name)), None)
    if not paper:
        raise ValueError("找不到链接指定的论文")
    version, note = link.get("version", ""), link.get("note")
    if not re.fullmatch(r"[0-9a-f]{64}", version):
        raise ValueError("视频版本 ID 无效")
    if note is not None and not re.fullmatch(r"[0-9a-f]{32}", note):
        raise ValueError("视频批注 ID 无效")
    if "t" in link:
        time = link["t"]
        if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,9})?", time) or float(time) > 86400:
            raise ValueError("视频时间应为 0 到 86400 之间的秒数")

    if "end" in link:
        end = link["end"]
        if ("t" not in link or not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,9})?", end)
                or not float(link["t"]) < float(end) <= 86400):
            raise ValueError("视频区间应有开始时间并严格递增")
    db = registry.state_dir(paper.id) / "video" / "reviews.sqlite"
    if not db.is_file():
        raise ValueError("尚未登记此视频，请先在视频审阅窗口刷新")
    try:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
            reader.row_factory = sqlite3.Row
            row = reader.execute("SELECT * FROM versions WHERE id=?", (version,)).fetchone()
            if not row:
                raise ValueError("该论文没有这个视频版本")
            if note and not reader.execute("SELECT 1 FROM notes WHERE version=? AND id=?", (version, note)).fetchone():
                raise ValueError("此视频版本没有这条批注")
    except sqlite3.Error:
        raise ValueError("暂时无法读取视频审阅记录") from None

    # 原片覆盖后仍能定位历史批注及其截图，单纯播放链接则不能跳到其他版本。
    if not note:
        try:
            file, current = media.inspect(paper.dir, row["path"], dict(row))
            file.close()
        except (OSError, ValueError):
            raise ValueError("原视频已移走或无法读取") from None
        if current["id"] != version:
            raise ValueError("原视频已被覆盖，请选择新版本")
    return {**link, "paper": paper.id}
