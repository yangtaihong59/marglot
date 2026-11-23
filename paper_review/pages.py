"""正文与补充材料的当前页数（读构建产物 PDF，用 pdfinfo），及距页数上限的余量。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_CACHE: dict[tuple[str, int], int | None] = {}


def pdf_pages(path: Path) -> int | None:
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    key = (str(path), stamp)
    if key not in _CACHE:
        try:
            out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=20).stdout
            match = re.search(r"^Pages:\s+(\d+)", out, re.M)
            _CACHE[key] = int(match.group(1)) if match else None
        except (OSError, subprocess.SubprocessError):
            _CACHE[key] = None
    return _CACHE[key]


def current_pages(manuscript: Path, build_dir: str) -> dict:
    """{"zh": {"main": n, "supp": n}, "en": {...}}；PDF 不存在时为 None。"""
    result = {}
    for lang, root in (("zh", manuscript / "zh"), ("en", manuscript)):
        result[lang] = {"main": pdf_pages(root / build_dir / "main.pdf"),
                        "supp": pdf_pages(root / build_dir / "supplementary.pdf")}
    return result


def page_summary(manuscript: Path, build_dir: str, limit: int, previous: dict | None) -> dict:
    now = current_pages(manuscript, build_dir)
    en_main = now["en"]["main"]
    summary = {"current": now, "limit": limit, "previous": previous,
               "margin": (limit - en_main) if en_main is not None else None, "delta": {}}
    if previous:
        for lang in ("zh", "en"):
            for part in ("main", "supp"):
                a, b = now[lang][part], (previous.get(lang) or {}).get(part)
                if a is not None and b is not None:
                    summary["delta"][f"{lang}.{part}"] = a - b
    return summary
