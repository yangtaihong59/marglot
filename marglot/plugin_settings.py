"""服务级插件选择。只记录逐项覆盖，主配置及其插件命名空间保持原样。"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path

from .plugins import (
    CATEGORIES,
    DEFAULT_CATEGORY,
    ENTRY_GROUP,
    NAME_RE,
    PluginError,
    entry_point_plugins,
    plugin_category,
    plugin_source,
    plugin_tier,
    resolve_order,
)


def settings_path(cfg) -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    key = hashlib.sha256(os.fsencode(cfg.repo) + b"\0" + os.fsencode(cfg.path)).hexdigest()[:24]
    return root / "marglot" / "plugins" / f"{key}.json"


def read(path: Path) -> dict[str, bool]:
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(values, dict) or any(not NAME_RE.fullmatch(k) or type(v) is not bool for k, v in values.items()):
        raise PluginError(f"插件设置格式错误：{path}")
    return values


def overlay(base: dict, values: dict[str, bool]) -> dict:
    if not values:
        return base
    from .builtin import BUILTIN, PRESETS

    builtin = {p.name for p in BUILTIN}
    off = list(base.get("disable", []))
    on = list(base["enable"]) if "enable" in base else [n for n in PRESETS["default"] if n not in off]
    for name, enabled in sorted(values.items()):
        on = [n for n in on if n != name]
        off = [n for n in off if n != name]
        if enabled:
            on.append(name)
        elif name in builtin:  # 第三方停用即不加载，不能把未加载的名字交给 disable 校验
            off.append(name)
    return {**base, "enable": on, "disable": off}


def table_for(cfg) -> dict:
    return overlay(cfg.extra.get("plugins", {}), read(settings_path(cfg)))


def catalog(host) -> list[dict]:
    """未启用的第三方插件只读发行包元数据，打开设置不执行其 Python 代码。"""
    from importlib.metadata import entry_points

    fixed = {p.name for p in host.available if p.essential} | set(host.hook_owners("store.open"))
    rows = []
    for p in host.available:
        source = plugin_source(p)
        rows.append({
            "name": p.name, "display_name": p.display_name or p.name,
            "summary": p.summary, "requires": list(p.requires),
            "enabled": p.name in host.enabled, "fixed": p.name in fixed,
            "source": source, "tier": plugin_tier(p, source), "category": plugin_category(p),
        })
    known = {p.name for p in host.available}
    for ep in sorted(entry_points(group=ENTRY_GROUP), key=lambda e: e.name):
        if ep.name in known or not NAME_RE.fullmatch(ep.name):
            continue
        known.add(ep.name)
        dist = getattr(ep, "dist", None)
        summary = dist.metadata.get("Summary") if dist else None
        rows.append({
            "name": ep.name, "display_name": ep.name,
            "summary": summary or "本机已安装的第三方插件，开启前会检查依赖和权限。",
            "requires": [], "enabled": False, "fixed": False,
            "source": "third-party", "tier": "extension", "category": DEFAULT_CATEGORY,
        })
    return rows


def sort_key(item: dict) -> tuple[int, int, int, str]:
    """按 来源（官方 → 第三方）→ 层级（基础 → 扩展）→ 分类（CATEGORIES 顺序，其他在末）排序。"""
    source_rank = 0 if item.get("source") == "official" else 1
    tier_rank = 0 if item.get("tier") == "base" else 1
    cat = item.get("category") or DEFAULT_CATEGORY
    if cat in CATEGORIES:
        cat_rank = (0, CATEGORIES.index(cat), "")
    elif cat == DEFAULT_CATEGORY:
        cat_rank = (2, 0, cat)
    else:
        cat_rank = (1, 0, cat)
    return (source_rank, tier_rank, cat_rank[0], cat_rank[1], cat_rank[2], item.get("name", ""))


def _transitive_requires(available: dict, name: str) -> set[str]:
    seen: set[str] = set()
    stack = list(available[name].requires)
    while stack:
        dep = stack.pop()
        if dep not in seen and dep in available:
            seen.add(dep)
            stack.extend(available[dep].requires)
    return seen


def plan_batch(host, requested: dict[str, bool]) -> dict:
    """批量预检插件开关：按操作顺序计算传递依赖与联动项，不调用 setup 也不写文件。

    安全语义：官方插件一律无需确认；仅当新开启第三方插件且它声明了写目录或执行外部命令的权限时，
    汇总列出所有这类插件和权限并要求服务端 confirmation 校验。
    """
    if not isinstance(requested, dict):
        raise PluginError("changes 必须是插件名到布尔值的映射")
    available = {p.name: p for p in host.available}
    active = set(host.enabled)
    state = {name: (name in active) for name in available}
    fixed = {p.name for p in host.available if p.essential} | set(host.hook_owners("store.open"))

    for name, enabled in requested.items():
        if not isinstance(name, str) or not NAME_RE.fullmatch(name) or type(enabled) is not bool:
            raise PluginError("请指定插件名和布尔开关")
        if enabled:
            def include(key: str) -> None:
                if key not in available:
                    available[key] = entry_point_plugins([key])[0]
                    state[key] = False
                if state.get(key):
                    return
                state[key] = True
                for dep in available[key].requires:
                    include(dep)

            include(name)
        else:
            if name not in available:
                raise PluginError(f"没有已加载的插件 {name}")
            if not state.get(name):
                continue
            off = {name}
            # 反复传播关闭所有依赖已关闭插件的项，直至收敛。
            changed = True
            while changed:
                changed = False
                for key, plugin in available.items():
                    if state.get(key) and key not in off and any(dep in off for dep in plugin.requires):
                        off.add(key)
                        changed = True
            for key in off:
                state[key] = False

    changes = {name: on for name, on in state.items() if on != (name in active)}
    for key, on in changes.items():
        if not on and key in fixed:
            raise PluginError(f"{key} 是服务必需插件，不能关闭")
    final_enabled = [name for name, on in state.items() if on]
    resolve_order(tuple(available.values()), final_enabled)

    # 计算联动项：不在用户显式意图中的变化，找出引发它的直接/传递触发者。
    explicit_on = [k for k, on in changes.items() if on and requested.get(k) is True]
    explicit_off = [k for k, on in changes.items() if not on and requested.get(k) is False]
    linked: dict[str, dict] = {}
    for key, on in changes.items():
        if requested.get(key) is on:
            continue
        if on:
            by = [src for src in explicit_on if key in _transitive_requires(available, src)]
        else:
            reqs = _transitive_requires(available, key)
            by = [src for src in explicit_off if src in reqs]
        if by:
            linked[key] = {"enabled": on, "by": by}

    # 汇总确认：仅针对新开启且声明了写目录或执行外部命令的第三方插件。
    confirm_lines: list[str] = []
    for key, on in changes.items():
        if not on:
            continue
        p = available[key]
        if plugin_source(p) == "official":
            continue
        privileged = [cap for cap in p.capabilities if not cap.startswith("read:")]
        if not privileged:
            continue
        label = p.display_name or p.name
        confirm_lines.append(f"- {label}（{key}，第三方插件）：{p.summary}")
        for cap in privileged:
            confirm_lines.append("  · " + cap.replace("exec:", "执行命令 ").replace("write:", "写入 "))
    message = ("即将开启以下带写入或执行权限的第三方插件（将在服务进程中运行本机代码）：\n" + "\n".join(confirm_lines)) if confirm_lines else ""
    return {"changes": changes, "linked": linked, "message": message, "confirm": bool(confirm_lines)}


def plan(host, name: str, enabled: bool) -> dict:
    """用实际声明计算传递依赖。确认前不调用插件 setup，也不写文件。"""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or type(enabled) is not bool:
        raise PluginError("请指定插件名和布尔开关")
    available = {p.name: p for p in host.available}
    active = set(host.enabled)
    if name not in available and not enabled:
        raise PluginError(f"没有已加载的插件 {name}")
    if (name in active) == enabled:
        return {"changes": {}, "message": "", "confirm": False}
    changes = {}
    if enabled:
        def include(key):
            if key in changes or key in active:
                return
            if key not in available:
                available[key] = entry_point_plugins([key])[0]
            changes[key] = True
            for dep in available[key].requires:
                include(dep)
        include(name)
        resolve_order(tuple(available.values()), [*host.enabled, *changes])
    else:
        changes[name] = False
        for plugin in host.order:  # 拓扑顺序，依赖者一定在后
            if any(dep in changes for dep in plugin.requires):
                changes[plugin.name] = False
        for key in changes:
            if available[key].essential or key in host.hook_owners("store.open"):
                raise PluginError(f"{key} 是服务必需插件，不能关闭")
    action = "开启" if enabled else "关闭"
    lines = [f"{action} {name}"]
    if not enabled and any(key in changes for hook in ("doc.source", "doc.render") for key in host.hook_owners(hook)):
        lines.append("关闭后将无法解析文档，重新开启即可恢复。")
    if len(changes) > 1:
        lines.append(f"将一并{action} " + "、".join(list(changes)[1:]))
    if enabled:
        from .builtin import BUILTIN

        for key in changes:
            p = available[key]
            if p not in BUILTIN:
                lines.append(f"{key} 是第三方插件，会在服务进程中运行本机已安装的代码。{p.summary}")
            for cap in p.capabilities:
                if not cap.startswith("read:"):
                    lines.append(f"{key} · " + cap.replace("exec:", "执行命令 ").replace("write:", "写入 "))
    return {"changes": changes, "message": "\n".join(lines), "confirm": len(lines) > 1}


def save(path: Path, previous: dict, changes: dict) -> dict:
    """同一份配置的命令行和网页写入串行化。原子替换前拒绝覆盖并发改动。"""
    values = {**previous, **changes}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if read(path) != previous:
            raise PluginError("插件设置已变化，请刷新后重试")
        out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
        temp = Path(out.name)
        try:
            with out:
                json.dump(values, out, indent=2, sort_keys=True)
                out.write("\n")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return values
