"""服务级插件选择。只记录逐项覆盖，主配置及其插件命名空间保持原样。"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path

from .plugins import ENTRY_GROUP, NAME_RE, PluginError, entry_point_plugins, resolve_order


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

    from .builtin import BUILTIN

    builtin = {p.name for p in BUILTIN}
    fixed = {p.name for p in host.available if p.essential} | set(host.hook_owners("store.open"))
    rows = []
    for p in host.available:
        group = "base" if p.default else "optional"
        rows.append({"name": p.name, "display_name": p.display_name or p.name,
                     "summary": p.summary, "requires": list(p.requires),
                     "enabled": p.name in host.enabled, "fixed": p.name in fixed,
                     "group": group if p.name in builtin else "external"})
    known = {p.name for p in host.available}
    for ep in sorted(entry_points(group=ENTRY_GROUP), key=lambda e: e.name):
        if ep.name in known or not NAME_RE.fullmatch(ep.name):
            continue
        known.add(ep.name)
        dist = getattr(ep, "dist", None)
        summary = dist.metadata.get("Summary") if dist else None
        rows.append({"name": ep.name, "display_name": ep.name,
                     "summary": summary or "本机已安装的第三方插件，开启前会检查依赖和权限。",
                     "requires": [], "enabled": False, "fixed": False, "group": "external"})
    return rows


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
