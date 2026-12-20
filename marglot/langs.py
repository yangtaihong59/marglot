"""语言档案的核心侧：合并插件经钩子 ``lang.profile`` 提供的档案；核心不认任何具体语言名。"""

from __future__ import annotations

# 前端需要的档案子集（随 /document 下发）。
FRONTEND_FIELDS = ("name", "native", "label", "short", "html_lang", "script", "count", "sentence", "diff_tokens", "number")


def minimal(code: str) -> dict:
    """没有插件提供档案的语言：只带代码本身。"""
    return {"name": code, "native": code, "html_lang": code}


def profiles(host, langs) -> dict:
    """{语言: 档案}。后加载的插件覆盖先加载的同名字段；没有任何档案时用最小档案。"""
    merged: dict[str, dict] = {}
    for provider in (host.hooks("lang.profile") if host else []):
        for code, profile in (provider() or {}).items():
            merged.setdefault(code, {}).update(profile)
    return {code: dict(minimal(code), **merged.get(code, {})) for code in langs}


def frontend(profile_map: dict) -> dict:
    return {code: {k: p[k] for k in FRONTEND_FIELDS if k in p} for code, p in profile_map.items()}


def cells_of(row: dict) -> dict:
    """一行里各语言的单元格 {语言: 单元格 或 None}。"""
    return row.get("cells") or {}
