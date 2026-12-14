# SPDX-License-Identifier: MPL-2.0

"""``marglot init-config``：在论文仓库根生成 ``marglot.toml``，按预设写好插件开关。

预设名单在组合根 ``marglot.builtin.PRESETS``（default 启用八个可选插件，minimal 仅保留基础插件）。生成的文件列出
全部可选插件及其说明与外部能力（写哪些文件、执行哪些命令），开或关只需改 ``enable`` 一行。
网页和 CLI 的逐项覆盖优先于主配置，生成主配置不会清除这些选择。配置文件的查找顺序见 ``config.load``。"""

from __future__ import annotations

import sys

from .config import LOCAL_CONFIG


def _preset_name(name: str) -> str:
    """旧版命令行仍可使用 author 和 basic。"""
    return {"author": "default", "basic": "minimal"}.get(name, name)


def add_init_config(sub, add_common) -> None:
    from .builtin import PRESETS

    init = sub.add_parser("init-config", help=f"在论文仓库根生成 {LOCAL_CONFIG}：按预设写好插件开关（不加 --write 只打印）")
    add_common(init)
    init.add_argument("--preset", default="default", type=_preset_name, choices=tuple(PRESETS),
                      help="default：启用八个可选插件（默认），minimal：仅保留基础插件")
    init.add_argument("--write", action="store_true", help=f"写入仓库根的 {LOCAL_CONFIG}（已存在时拒绝）")


def render(preset: str) -> str:
    from .builtin import BUILTIN, PRESETS

    on = PRESETS[preset]
    lines = [f"# Marglot 配置：由 marglot init-config --preset {preset} 生成。改完重启服务生效。",
             "# 未指定 --config 且工具目录没有 config.toml 时读取本文件。自动发现论文，也可用 [[papers]] 显式登记。",
             'repo = "."', "", "[server]", 'host = "127.0.0.1"', "port = 8790", "", "[plugins]",
             "enable = [" + ", ".join(f'"{name}"' for name in on) + "]", "",
             "# 网页“设置 → 插件”和 CLI 的开关优先于下方配置。用 marglot doctor 查看覆盖文件。",
             "# 省略 enable 使用默认预设，写 enable = [] 使用最小预设。",
             "# 默认预设下，保存源码会写回原 .tex。配置了 build 时默认自动重编，请先核对命令。",
             "# 可选插件（[x] 为本预设已开启）："]
    for plugin in BUILTIN:
        if plugin.default:
            continue
        mark = "x" if plugin.name in on else " "
        needs = f"（依赖 {', '.join(plugin.requires)}）" if plugin.requires else ""
        lines.append(f"#   [{mark}] {plugin.name}：{plugin.summary}{needs}")
        lines += [f"#         {cap}" for cap in plugin.capabilities]
    return "\n".join(lines) + "\n"


def run_init_config(cfg, args) -> int:
    text = render(args.preset)
    path = cfg.repo / LOCAL_CONFIG
    if not args.write:
        print(text, end="")
        print(f"（预览；加 --write 写入 {path}）", file=sys.stderr)
        return 0
    try:
        with path.open("x", encoding="utf-8") as out:
            out.write(text)
    except FileExistsError:
        print(f"错误：{path} 已存在，可从设置 → 插件或 marglot plugins 调整开关", file=sys.stderr)
        return 2
    print(path)
    return 0
