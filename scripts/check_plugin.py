"""在工具根目录执行 python -m scripts.check_plugin。只检查显式选择的可信插件。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from marglot.plugins import PluginError, PluginHost, available_plugins


def inspect_plugin(available, name, enabled=(), expected=1):
    def create(active):
        host = PluginHost(
            available,
            dict(
                enable=[*enabled, *([name] if active else [])],
                disable=[] if active else [name],
            ),
        )
        info = host.sdk()
        if info["version"] != expected:
            raise PluginError("宿主 SDK 版本与要求不符")
        return host, next(row for row in info["plugins"] if row["name"] == name)

    host, on = create(True)
    offhost, off = create(False)
    _, again = create(True)
    if not on["version"] or not on["enabled"] or off["enabled"] or on != again:
        raise PluginError("未提供版本号或重新加载后的注册不一致")
    fields = (
        "hooks",
        "links",
        "history",
        "notes",
        "search",
        "events",
        "scripts",
        "styles",
        "services",
        "commands",
    )
    if any(off[field] for field in fields):
        raise PluginError("禁用后仍注册了扩展")
    for asset in on["scripts"] + on["styles"]:
        if not (Path(__file__).resolve().parents[1] / asset).is_file():
            raise PluginError("资源缺失：" + asset)
    try:
        PluginHost(
            [*available, next(p for p in available if p.name == name)],
            dict(enable=[*enabled, name]),
        )
    except PluginError as exc:
        if "重名" not in str(exc):
            raise
    else:
        raise PluginError("宿主接受了重名插件")
    if name in offhost.enabled or name not in host.enabled:
        raise PluginError("启停清单不一致")
    return dict(
        ok=True,
        sdk=expected,
        plugin=on,
        checks=["enable", "disable", "reload", "assets", "duplicate", "version"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", default="sdk-demo")
    parser.add_argument(
        "--with-plugin", action="append", default=[], dest="dependencies"
    )
    parser.add_argument("--sdk", type=int, default=1)
    args = parser.parse_args()
    try:
        if args.name == "sdk-demo":
            from examples.sdk_demo import PLUGIN

            available = (PLUGIN,)
        else:
            from marglot.builtin import BUILTIN

            available = available_plugins(
                BUILTIN, dict(enable=[*args.dependencies, args.name])
            )
        result = inspect_plugin(available, args.name, args.dependencies, args.sdk)
    except PluginError as exc:
        print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
