---
name: marglot-plugin-dev
description: 为 Marglot 设计、开发和验证可独立启停的插件、对象与窗口，检查 SDK 版本、跨插件依赖、状态隔离和旧链接兼容。
---

# Marglot 插件开发

在工具根目录操作。先读 `docs/plugins/sdk.md`、`docs/plugins/authoring.md` 和 `docs/guide/platform.md`。按需读 `docs/guide/ui.md`、`docs/guide/object-ui.md`、`docs/objects.md` 与专项接口文档。

1. 写明用户场景、可见入口、只读行为、写入目标和必须启用的依赖。优先复用已登记对象、窗口和批注。不得读真实稿件做样例。
2. 以 `examples/sdk_demo.py` 和 `static/shell/apps/sdk-demo.js` 为起点，分配唯一名称。使用现有 PluginContext 和 Tiling。第三方发行包参照 `examples/marglot-hello`。默认关闭，写权限和工具能力显式列出。
3. 先写失败测试。对象使用公开 ref 和最新或固定版本，写操作独立核对目标与权限，旧链接继续导航。不要让只读查询创建任务或修改来源。跨插件能力用 requires / service 或已声明的可选钩子。
4. 仅在临时配置、合成稿件、独立状态和本机随机端口运行。对可信包运行 `python -m scripts.check_plugin 名称 --sdk 1`，按需加 `--with-plugin 依赖`。运行 `python -m pytest -v tests/test_plugin_sdk.py tests/test_boundaries.py tests/test_plugins.py tests/test_mcp_payload.py` 和实际业务测试。检验启用、关闭、重启、失效版本、跨论文、异步返回与草稿。浏览器用例跳过时单列未验证内容。
5. 交付变更范围、公开接口、测试日志、版本兼容性与停用方式。仅在获得授权后安装、上线或变更用户设置。

## 只读发现

已获授权的本机实例可直接 GET /api/sdk 与 /api/objects，无需浏览器。用 SDK 的 plugins[].services 和 plugins[].events 检查服务、事件订阅，用顶层 hooks 查看钩子声明。接口只给当前注册信息，不返回后台消息。实例地址未知时不要猜端口，本机可在明确的项目配置下用 `marglot plugins --json` 查清单。可复制的命令见 docs/plugins/sdk.md。
