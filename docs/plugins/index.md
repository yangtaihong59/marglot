# 插件总览

Marglot 的核心只做五件事：论文、文档与插件的注册和依赖解析；段落模型与中英对齐；批注存储的协议；HTTP、访问守卫与事件总线；插件加载。其余功能，包括 LaTeX 解析、公式、对比、同步、导出、编译、证据，连目录、批注列表、阅读进度和字数统计在内，都是插件，内置的共 27 个。核心不按名字认插件，只经钩子、事件与服务调用它们；内置插件的实现在 `marglot/ext/<插件>/`。内置插件与第三方插件用的是同一套接口。

插件登记的稿件操作同时提供[命令行与 MCP](../guide/mcp) 入口。插件开关会改变服务能执行的命令和能写入的文件，因此 MCP 只提供查询。

## 怎么开关

点击页面栏的齿轮，选择 **插件**。每行显示插件名、作用、依赖和开关。访问守卫和当前存储后端是服务必需项，不能关闭。开关影响这份配置下的所有论文。

- 开启 `sync-badges` 时，如果缺少 `zh-en-sync`，确认后会自动一起开启。关闭 `evidence` 时会列出将一起关闭的 `evidence-ui`。取消会保留原设置。
- 开启涉及写文件、执行命令的插件时，确认框会合并列出本次授权。请先核对 `builds` 可能执行的编译命令以及 `block-edit` 保存时写回的源文件。
- 切换前请先保存或取消正在编辑的内容。服务在同一端口重建路由，成功后通知各页面重新加载。其他页面有草稿时会等到编辑结束。

也可在同一仓库、同一主配置下运行以下命令。需要确认时，先阅读命令列出的联动和权限，再加 `--yes` 重试。

```bash
marglot plugins list
marglot plugins --id builds
marglot plugins disable builds
marglot plugins enable builds
```

网页和命令行共用[逐项覆盖文件](../guide/configuration#plugins)，优先于主配置。手写主配置也可指定初始集合。

```toml
[plugins]
enable  = ["zh-en-sync"]   # 在基础插件上只加开同步检查
disable = ["drafts"]       # 关掉默认开启的插件
```

手写配置时依赖要一起处理。关掉 `evidence` 时也要关掉 `evidence-ui`，打开 `sync-badges` 时也要打开 `zh-en-sync`。名字写错或依赖缺失时，服务在启动时直接报错。完整规则见[配置 → 插件](../guide/configuration#plugins)。

运行中的服务可以用 `GET /api/plugins` 查看内置和已加载的第三方插件、启用状态、钩子、命令和外部命令声明。

## 默认预设和最小预设

没有 `[plugins]` 或省略 `enable` 时使用 `default`。下面八个插件默认开启。运行 `marglot init-config` 可预览完整列表和权限。只需要基础功能时用 `--preset minimal`，或将已有配置改为 `enable = []`，核对并移走已有覆盖文件后重启。

| 可选插件 | 何时起作用 |
|---|---|
| `builds` | 手动编译或保存后自动重编时执行 `paper-review.toml` 的 `build`，未声明则跳过 |
| `zh-en-sync`、`sync-badges` | 双语稿默认用随包脚本检查并显示徽标，单语稿跳过 |
| `evidence`、`evidence-ui` | 查看主张和本地证据。未建库时显示空状态 |
| `round-events` | 提交一轮后写事件文件，供外部脚本读取 |
| `style-memory` | 写入论文及运行账号的倾向文件，全局条目跨仓库使用 |
| `block-edit` | 点“源码”后保存会直接写回原 `.tex` 文件 |

## 内置插件

<PluginTable />

## 第三方插件

第三方插件用 Python entry points 分发，安装后可从设置开启，或在主配置里点名。未开启时列表优先显示发行包简介，选择开启时会导入模块，读取具体声明。请只安装可信插件。怎么写一个，见[插件作者指南](./authoring)。
