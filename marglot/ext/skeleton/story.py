"""作者的主旨文件及骨架所确认的版本。"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from . import blind
from .skeleton import issue
from .source import fingerprint

TEMPLATE = """## 一句话主旨
<!-- 用一句话写清文章要让读者接受什么。 -->

## 写给谁、他们卡在哪
<!-- 写出目标读者和他们遇到的困难。 -->

## 故事怎么展开
<!-- 按阅读顺序写下文章的推进过程。 -->

## 要回答的问题与预期答案
<!-- 列出核心问题及各自的预期答案。 -->

## 不讲什么
<!-- 写下本文的范围边界。 -->

## 定调用语
<!-- 记下希望全文沿用的措辞。 -->
"""


def read(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def init(path: Path) -> None:
    with path.open("x", encoding="utf-8") as f:
        f.write(TEMPLATE)


def thesis(text: str) -> str | None:
    visible = re.sub(r"<!--.*?-->", "", text.replace("\r\n", "\n"), flags=re.S)
    heading = re.search(r"^ {0,3}##[ \t]+一句话主旨(?:[ \t]+#+)?[ \t]*$", visible, flags=re.M)
    if heading is None:
        return None
    section = re.split(r"^ {0,3}#{1,6}[ \t]+", visible[heading.end():], maxsplit=1, flags=re.M)[0]
    first = re.split(r"\n[ \t]*\n", section.strip(), maxsplit=1)[0]
    return " ".join(line.strip() for line in first.splitlines()) or None


def payload(text: str | None, skel: dict | None) -> dict:
    sha = fingerprint(text) if text is not None else None
    return {"text": text, "thesis": thesis(text) if text is not None else None, "fingerprint": sha,
            "acked": sha is not None and skel is not None and (skel.get("story") or skel.get("story_zh")) == sha}


def check(skel: dict, data: dict) -> list[dict]:
    if data["text"] is None:
        return [issue("warn", "story_missing", "未写 story.md")]
    issues = []
    if not data["thesis"]:
        issues.append(issue("warn", "story_no_thesis", "story.md 缺少一句话主旨"))
    if not data["acked"]:
        issues.append(issue("info", "story_stale", "主旨已改：对照 story.md 核对 thesis、frame、questions，改完运行 skeleton story --ack"))
    if data["thesis"] and blind.overlap(data["thesis"], str(skel.get("thesis") or "")) < 0.2:
        issues.append(issue("info", "story_thesis_drift", "骨架 thesis 与主旨对不上"))
    return issues


def ack(path: Path, text: str) -> None:
    """只替换 story（旧文件为 story_zh）所在行，或在顶层 thesis 前插入一行；旧键写回时换成 story。"""
    source = path.read_bytes().decode("utf-8")
    keys = {k.value: k.start_mark for k, _ in yaml.compose(source).value}
    old = next((k for k in ("story", "story_zh") if k in keys), None)
    if old is None and "thesis" not in keys:
        raise ValueError("骨架缺少顶层 thesis，无法写入 story")
    key = keys[old] if old else keys["thesis"]
    lines = source.splitlines(keepends=True)
    line = lines[key.line]
    eol = line[len(line.rstrip("\r\n")):]
    value = f"{' ' * key.column}story: '{fingerprint(text)}'"
    if old:
        lines[key.line] = value + eol
    else:
        lines.insert(key.line, value + (eol or "\n"))
    path.write_bytes("".join(lines).encode("utf-8"))
