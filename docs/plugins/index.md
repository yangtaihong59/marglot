# 插件总览

Marglot 的核心只做五件事：论文、文档与插件的注册和依赖解析；段落模型与中英对齐；批注存储的协议；HTTP、访问守卫与事件总线；插件加载。其余功能，包括 LaTeX 解析、公式、对比、同步、导出、编译、证据，连目录、批注总览、阅读进度和字数统计在内，都是插件，内置的共 27 个。核心不按名字认插件，只经钩子、事件与服务调用它们；内置插件的实现在 `marglot/ext/<插件>/`。内置插件与第三方插件用的是同一套接口。

与“万物皆插件”并列的另一条原则是**命令行与 MCP 皆可**：网页能做的事，命令行和 MCP 都能做；插件登记的命令行子命令自动同时是 MCP 工具，见[命令行与 MCP](../guide/mcp)。

## 怎么开关

在配置的 `[plugins]` 表里写：

```toml
[plugins]
enable  = ["zh-en-sync"]   # 打开默认关闭的插件
disable = ["drafts"]       # 关掉默认开启的插件
```

依赖要一起处理：关掉 `evidence` 时也要关掉 `evidence-ui`，打开 `sync-badges` 时也要打开 `zh-en-sync`。名字写错或依赖缺失时，服务在启动时直接报错，而不是悄悄改变行为。完整规则见[配置 → 插件](../guide/configuration#plugins)。

运行中的服务可以用 `GET /api/plugins` 查看全部插件、启用状态、钩子、命令和外部命令声明。

## 公开版默认关闭的插件

下面八个插件依赖特定的本地约定、会执行外部命令或写稿件，公开版默认不启用，需要时在 `enable` 里点名：

| 插件 | 为什么默认关 |
|---|---|
| `builds` | 会执行稿件仓库里 `paper-review.toml` 声明的编译命令 |
| `zh-en-sync`、`sync-badges` | 依赖中英同步的编号与指纹约定；`sync-badges` 是它的页面徽标 |
| `evidence`、`evidence-ui` | 依赖本地 PDF 与证据库 |
| `round-events` | 写提交事件文件，供外部脚本守望，单人使用时用不上 |
| `style-memory` | 写入论文及运行账号的倾向文件，全局条目跨仓库使用 |
| `block-edit` | 会把页面里的编辑写回稿件 `.tex` 源文件 |

## 内置插件

<PluginTable />

## 第三方插件

第三方插件用 Python entry points 分发，安装后在 `[plugins] enable` 里点名才会加载。怎么写一个，见[插件作者指南](./authoring)。
