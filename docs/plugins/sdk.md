# Marglot 插件 SDK v1

先看 [公共能力与边界](../guide/platform) 和 [插件作者指南](./authoring)。SDK 使用现有 Python 宿主、浏览器窗口和发行包入口。可选插件只在启用时提供能力。已安装的 Python 包具有本机代码执行能力，只加载可信包。

## 安装版和开发文件

wheel 包含 Python 运行时的 PluginContext、PluginHost、开发者目录接口以及浏览器脚本。开发者使用的 examples、scripts、tests、skills、docs 位于源码仓库。开发资料包解压到与宿主相同的源码结构即可查看示例，运行脚本或测试需要有对应版本的 Marglot 和开发依赖。

## 运行一个只读窗口

在工具根目录和装有 Marglot 测试依赖的环境执行以下命令。第一条只创建临时宿主。第二条还会在临时示例稿和独立端口验证 HTTP、对象往返、实际窗口和刷新。浏览器测试需要 Playwright 与 Chromium，请核对结果中没有跳过的项。

```sh
python -m scripts.check_plugin
python -m pytest -v tests/test_plugin_sdk.py tests/test_boundaries.py
```

模板包含三个文件。

- `examples/sdk_demo.py` 声明默认关闭的 sdk-demo，注册版本化对象、窗口脚本和只读路由。
- `static/shell/apps/sdk-demo.js` 用 Tiling.app 注册窗口，用 registerLink 把目标交给 env.showApp。只保留论文编号，每个窗口单独保存状态。
- `tests/test_plugin_sdk.py` 直接把模板传给测试宿主。有效链接为 `marglot:sdk-demo/demo?revision=1`，版本 2 返回 stale，关闭后返回 disabled。

复制模板时给包名、插件名、窗口名、资源和对象类型换成自己的命名空间。发行包入口可照 `examples/marglot-hello/pyproject.toml`，在 `[project.entry-points."marglot.plugins"]` 注册 `my-plugin = "my_package:PLUGIN"`，入口名须与 Plugin.name 一致。脚本需随宿主部署到许可的 static 子目录。仅安装 Python 包不会把静态文件复制过去。通过插件设置点名启用，移除第三方启用项可停用。不要在插件中改写用户配置。

## 发现、契约与版本

GET /api/sdk 返回 version、plugins、events、hooks。版本 1 的目录只公开声明、已登记名称和资源，不暴露处理函数、配置或用户追加的工具。停用插件可保留声明，但不提供注册项。第三方包未被点名时可能不在目录中。Plugin.version 描述插件实现版本，SDK version 描述接口主版本，ref.version 描述内容版本，三者分别处理。

| 目标 | 公开入口 | 约束 |
| --- | --- | --- |
| HTTP 与命令 | ctx.add_routes、add_command、add_serve_args | HTTP 写操作继承宿主守卫，命令显式声明 MCP 分组和动作。不要把后台进程暴露成 MCP 调用 |
| 对象和复制 | ctx.add_link、ObjectCatalog.resolve、env.objects | 详见[对象目录](../objects)。路径给身份，查询或片段给位置，version_field 给版本。只读解析不得建任务、导入文件或调用外部服务 |
| 批注 | ctx.add_note_source | scan 只读，dispatch 检查权限和版本。保留 target 供写入，ref 供导航。动作从 actions 发现。见[公共批注](../common-notes) |
| 任务 | GET、POST /api/papers/{pid}/tasks | id 加 revision 防止重复领取和覆盖。 Agent 只提交结果，用户验收。见[任务](../tasks) |
| 搜索 | ctx.add_search_source(name, scan=scan) | scan(registry,pid) 返回 ref、title、text、type，可附 status、assignee、updated。索引可重建，源文件权限与版本仍由来源判断 |
| 历史 | ctx.add_history_source、activity.guard | 普通历史源只读，支持撤销的批注需在写事务里比对操作前历史。见[历史](../history) |
| 通知 | ctx.on("activity.changed", handler) | handler(pid,change) 在任务和可逆操作提交后收到事件。详情见[通知](../notifications) |
| 界面 | Tiling.app、docExt、readerExt、env.ui、env.objects | 共用窗口与卡片，复用选择、菜单、按钮、布局和输入。见公共界面与对象定位指南 |

新增可选字段时保留旧字段的含义。破坏性变更应另设版本并提供兼容读取或明确降级。缺版本、歧义、文件被覆盖和插件停用须返回明确状态。禁止把失效的固定版本静默替换为最新版。对象链接永远只导航。写操作须重新校验论文、标识和目标版本，禁止从请求拼接任意磁盘路径。

## 依赖、生命周期与错误

1. 依赖在 requires 中显式声明，经 provide / service 交付。启动按拓扑排序，依赖缺失、重名和循环直接报错。可选能力用宿主已有的 many 钩子和 providers，提供者为空时维持基本功能。禁止插件互导私有实现。
2. setup 只登记扩展。宿主装载后调用路由登记器。round.submitted 和 activity.changed 属于同步通知，监听器报错会记录，不保证重试和跨进程送达。需要一致结果的操作直接调用服务并处理异常。
3. 窗口 create 或阅读扩展 attach 建立窗内状态。切换目标前处理未保存内容，异步响应比对工作区、论文、版本和请求序号。close、destroy 时清理监听、观察器、定时器和延迟响应。持久化只保存恢复所需身份和位置。
4. 宿主重建时重新注册，禁用不删除用户记录。禁止依赖进程全局单例保存当前论文。遇到未识别的 SDK 主版本先停止写入，保留可用的只读入口并说明原因。

## 提交前验收

```sh
python -m scripts.check_plugin my-plugin --sdk 1
python -m scripts.check_plugin my-plugin --with-plugin required-plugin
python -m pytest -v tests/test_plugins.py tests/test_plugin_sdk.py tests/test_boundaries.py tests/test_mcp_payload.py
```

预检从现有内置清单或已安装且点名的入口加载插件。它检查版本、启用、停用、重载、资源存在性和重名拒绝，缺声明依赖时失败。附加依赖可重复传入。工具会执行可信插件的 setup，不连接运行中的服务。它不检查业务授权、任意路由冲突和页面可用性。另写分领域测试覆盖真实请求、禁用后旧地址、跨工作区、失效版本、请求并发、失败重试和用户草稿。技能入口为 `skills/marglot-plugin-dev/SKILL.md`。

## Agent 只读查询

从已授权的本机服务地址读取目录即可，不需要打开浏览器。以下示例假定环境变量 MARGLOT_URL 指向该实例的根地址，不含末尾斜线。

```sh
curl -fsS "$MARGLOT_URL/api/sdk"
curl -fsS "$MARGLOT_URL/api/objects"
curl -fsSG "$MARGLOT_URL/api/objects/resolve" --data-urlencode 'url=marglot:doc/demo/main'
marglot plugins --json
```

SDK 响应中 events 列出核心事件名称，hooks 描述扩展点。plugins 中 services、events 分别列出该插件已提供的服务名称和订阅的事件。它们用于发现接口，不包含事件内容、后台运行日志或实时消息。objects 返回当前有效的定位类型。要验证具体目标，调用 resolve 后检查 ok、status 和 reason。CLI 显示本机选定配置的插件清单，运行中实例以该实例的 HTTP 响应为准。
