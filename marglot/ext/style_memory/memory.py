# SPDX-License-Identifier: MPL-2.0

"""两层写作倾向。读取不建目录，写入只替换一个文件。"""

import fcntl
import os
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ...store import StoreError
from . import sources

SCHEMA = "marglot.style-memory.items.v1"
LABELS = {"paper": "论文", "global": "全局"}
ADVICE = "建议不超过每层 8 条/每条 60 字，条目越多模型越难照做，建议先合并或删减"
RULES = ('写作倾向只管表达。作者要求和规则优先，论文层优先于全局层。作者锁定条目不可改。更新前须有依据批注并获作者同意。\n'
         '选稿或换稿后，用 style(action="show",paper="P") 读两层。')


def paths(paper, state_root):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "marglot"
    result = {}
    if paper:
        result["paper"] = (paper.state_dir(state_root) if state_root else paper.dir) / "writing-style.yaml"
    result["global"] = state_root / "global-writing-style.yaml" if state_root else config / "writing-style.yaml"
    return result


def line(value, label, limit):
    if not isinstance(value, str) or any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in value):
        raise ValueError(f"{label}须为单行文字，不能含控制字符或换行")
    value = value.strip()
    if not 1 <= len(value) <= limit:
        raise ValueError(f"{label} {len(value)}/{limit} 字，请填写 1–{limit} 字")
    return value


def validate(scope, items):
    if len(items) > 30:
        raise ValueError(f"{LABELS[scope]}第 31 条超出硬上限，每层最多 30 条")
    for pos, item in enumerate(items, 1):
        label = f"{LABELS[scope]}第 {pos} 条"
        item["text"] = line(item.get("text"), label, 200)
        item["by"] = line(item.get("by"), label + "署名", 40)
        refs = item.get("sources")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
            raise ValueError(f"{label}需要 1–3 个来源")
        for i, ref in enumerate(refs):
            number = ref
            if scope == "global":
                if not isinstance(ref, dict) or not isinstance(ref.get("paper"), str):
                    raise ValueError(f"{label}来源缺少论文目录")
                number = ref.get("id")
            if type(number) is not int or number < 1 or ref in refs[:i]:
                raise ValueError(f"{label}需要不同的正整数来源号")


def over_limit(items):
    return len(items) > 8 or any(len(item["text"]) > 60 for item in items)


def load(path, scope):
    try:
        with path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
            stamp = os.fstat(f.fileno()).st_mtime
    except FileNotFoundError:
        return dict(scope=scope, rev=0, updated_at=None, items=[])
    except yaml.YAMLError as exc:
        raise ValueError(f"{LABELS[scope]}倾向文件解析失败：{exc}") from exc
    if (not isinstance(data, dict) or data.get("schema") != SCHEMA or type(data.get("rev")) is not int
            or not isinstance(data.get("items"), list)):
        raise ValueError(f"{LABELS[scope]}倾向文件格式错误")
    items = data["items"]
    for pos, item in enumerate(items, 1):
        if not isinstance(item, dict) or type(item.get("id")) is not int or type(item.get("locked")) is not bool:
            raise ValueError(f"{LABELS[scope]}第 {pos} 条格式错误")
    validate(scope, items)
    updated = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return dict(scope=scope, rev=data["rev"], updated_at=updated, items=items)


def layers(paper, state_root):
    return {scope: load(path, scope) for scope, path in paths(paper, state_root).items()}


def render(paper, state_root, *, initial=False):
    lines, local = [], set()
    total = 0
    for scope, layer in layers(paper, state_root).items():
        title = f"{LABELS[scope]} {layer['updated_at']}"
        for item in layer["items"]:
            if scope == "global" and item["text"] in local:
                continue
            if scope == "paper":
                local.add(item["text"])
            total += 1
            if initial and total > 8:
                continue
            if title:
                lines.append(title)
                title = None
            lines.append("- " + ("[锁] " if item["locked"] else "") + item["text"])
    if initial and total > 8:
        lines.append(f'还有 {total - 8} 条，用 style(action="show") 读')
    return "\n".join([RULES, *lines]) if lines else ""


@contextmanager
def locked(directory, name):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / name).open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def save(path, scope, rev, items, allow, **result):
    validate(scope, items)
    if over_limit(items):
        if not allow:
            raise ValueError(ADVICE + "。仅在作者明确坚持时加 --over-limit")
        result["warning"] = ADVICE
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with f:
            yaml.safe_dump(dict(schema=SCHEMA, rev=rev, items=items), f, allow_unicode=True, sort_keys=False, width=1000)
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)
    return dict(scope=scope, rev=rev, **result)


def position(items, number):
    for pos, item in enumerate(items):
        if item["id"] == number:
            return pos
    raise StoreError(f"倾向 #{number} 不存在", 404)


def check_sources(store, paper, scope, numbers):
    if not isinstance(numbers, list) or not 1 <= len(numbers) <= 3:
        raise ValueError("需要 1–3 个来源")
    for number in numbers:
        if type(number) is not int or number <= 0:
            raise ValueError("来源号须为正整数")
        sources.show(store, number)
    if scope == "global":
        return [{"paper": str(paper.dir.resolve()), "id": n} for n in numbers]
    return numbers


def promote(path, paper, store, item, allow):
    with locked(path.parent, "global-writing-style.lock"):
        layer = load(path, "global")
        if any(i["text"] == item["text"] for i in layer["items"]):
            raise ValueError("全局已有相同文字")
        rev = layer["rev"] + 1
        refs = check_sources(store, paper, "global", item["sources"])
        layer["items"].append(dict(item, id=rev, sources=refs))
        return save(path, "global", rev, layer["items"], allow, id=rev)


def apply(paper, state_root, store, op, *, author=False):
    action = op.get("action")
    scope = "paper" if action == "promote" else op.get("scope")
    if scope not in ("paper", "global"):
        raise ValueError("请选择 paper 或 global 层")
    files = paths(paper, state_root)
    path = files[scope]
    lock_dir = paper.state_dir(state_root) if scope == "paper" else path.parent
    with locked(lock_dir, scope + "-writing-style.lock"):
        layer = load(path, scope)
        if type(op.get("rev")) is not int:
            raise ValueError("写入需要 rev")
        if op["rev"] != layer["rev"]:
            raise StoreError(f"{LABELS[scope]}版本冲突，当前 rev={layer['rev']}，请重读后核对", 409)
        rev = layer["rev"] + 1
        items = layer["items"]
        allow = op.get("over_limit", False)
        if action == "add":
            item = dict(id=rev, locked=author)
            items.append(item)
        else:
            pos = position(items, op.get("id"))
            item = items[pos]
            if item["locked"] and not author:
                raise ValueError("作者已锁定该条目")
        result = {"id": item["id"]}
        if action == "promote":
            return promote(files["global"], paper, store, item, allow)
        if action in ("add", "edit"):
            if action == "edit" and op.get("text") is None and op.get("sources") is None:
                raise ValueError("至少修改文字或来源之一")
            item["by"] = "作者" if author else op.get("by")
            if author:
                item["locked"] = True
            if op.get("text") is not None:
                item["text"] = op["text"]
            if action == "add" or op.get("sources") is not None:
                item["sources"] = check_sources(store, paper, scope, op.get("sources"))
            elif scope == "paper":
                check_sources(store, paper, scope, item["sources"])
        elif action == "move":
            to = op.get("to")
            if type(to) is not int or not 1 <= to <= len(items):
                raise ValueError(f"目标位置应为 1–{len(items)}")
            if not author and any(i["locked"] for i in items[min(pos, to - 1):max(pos, to - 1) + 1]):
                raise ValueError("不可跨越锁定项")
            items.insert(to - 1, items.pop(pos))
            result["to"] = to
        elif action == "delete":
            items.pop(pos)
            result = {"deleted": item["id"]}
        elif action == "lock" or (action == "unlock" and author):
            item["locked"] = result["locked"] = action == "lock"
        else:
            raise ValueError("未知写入动作")
        return save(path, scope, rev, items, allow, **result)
