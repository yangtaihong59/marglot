"""由语言档案（lang.profile 钩子）生成 lang_sync.py 的 --lang-rules JSON。脚本内置规则只作兜底。"""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager

from ... import langs as langmod

NUMBER = {"plain": (".", [","]), "comma-thousands": (".", [","]), "dot-thousands": (",", [".", " "])}
TERM_MATCH = {"substring": "substring", "word-boundary": "word"}


def build(providers, codes) -> dict:
    """providers：[(插件名, 返回档案字典的函数)]；只写档案里定义了的键。"""
    shim = type("Hooks", (), {"hooks": staticmethod(lambda name: [fn for _owner, fn in providers])})()
    out = {}
    for code, profile in langmod.profiles(shim, list(codes)).items():
        rule = {}
        if profile.get("number") in NUMBER:
            rule["decimal"], rule["thousands"] = NUMBER[profile["number"]][0], list(NUMBER[profile["number"]][1])
        if profile.get("term_match") in TERM_MATCH:
            rule["term_match"] = TERM_MATCH[profile["term_match"]]
        if rule:
            out[code] = rule
    return out


@contextmanager
def rules_file(providers, codes):
    fd, name = tempfile.mkstemp(prefix="marglot-lang-rules-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(build(providers, codes), f, ensure_ascii=False)
        yield name
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass
