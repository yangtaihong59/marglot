# 配置

Marglot 只读一份主配置，按以下顺序查找。

1. 子命令后用 `--config` 指定的文件。
2. 工具目录的 `config.toml`（源码运行或可编辑安装）。
3. 论文仓库根（`--repo` 指定的目录，未指定时为当前目录）的 `marglot.toml`。其中的 `repo` 默认为文件所在目录。

未指定文件且两处都没有配置时使用内置默认值。普通安装可直接生成[起步预设](./quick-start#presets)。从源码运行时，可以复制一份不提交的本地配置并显式指定它。

```bash
cp config.toml config.local.toml
python -m marglot serve   --config config.local.toml --paper my-paper
python -m marglot rebuild --config config.local.toml --paper my-paper
```

## 完整示例

```toml
# 论文所在的 Git 仓库，相对本配置文件（也可以写绝对路径）
repo = "../my-papers"
# discover = false          # 关闭自动发现，只用下面显式登记的论文

[server]
host = "127.0.0.1"          # 只能是 127.0.0.1 / localhost / ::1
port = 8790

[defaults]                  # 对全部论文生效，单篇可覆盖
# sync_tool = "tools/zh_en_sync.py"   # 相对 repo 的路径，留空默认使用随包脚本
# floats = "source"                   # 图表按 LaTeX 源码位置显示，关闭逻辑排版
# float_prefix_rule = false           # 只关闭“段号前缀错位”这条规则

[[papers]]
id = "my-paper"             # 命令行 --paper 与链接 ?paper= 用的简称
name = "MyPaper"            # 页面左上角显示的名字
dir = "my-paper"            # 论文目录，相对 repo
manuscript = "manuscript"   # 稿件目录，相对论文目录
title = "我的论文"
default_base = "last-round" # 对比基准，见“一轮审阅 → 对比基准”
page_limit = 12             # 英文正文页数上限，顶栏显示余量

[plugins]
# enable = []               # 去掉注释切到最小预设
disable = ["drafts"]        # 关掉默认开启的插件

[plugins.zh-en-sync]        # 每个插件自己的配置命名空间
# tool = "tools/zh_en_sync.py"
```

## 论文：`[[papers]]`

| 键 | 说明 |
|---|---|
| `id` | 简称，命令行 `--paper` 与页面链接使用；不写时取目录名 |
| `name` | 页面上显示的名字 |
| `dir` | 论文目录，相对 `repo` |
| `manuscript` | 稿件目录，相对论文目录 |
| `title` | 论文标题 |
| `default_base` | 默认对比基准：`last-round`、任意 Git ref，或不写（自动） |
| `page_limit` | 正文页数上限，默认 12 |
| `build_dir` | 编译产物目录，默认 `build` |
| `sync_tool` | 本篇单独使用的同步脚本 |
| `floats`、`float_prefix_rule` | 图表位置规则，见[稿件组织](./manuscript#floats) |

工具拒绝越出这些目录的路径。

**自动发现**：除了显式登记，`repo` 根目录下含 `paper-review.toml` 或 `manuscript*/main.tex` 的目录也会被当作论文。每次请求都会重新扫描，新增或删掉一篇论文后刷新页面即可。写 `discover = false` 可以关闭。

每篇论文的**文档清单**不写在这里，而写在论文目录下的 `paper-review.toml`，见[稿件组织](./manuscript#doc-list)。

## 插件：`[plugins]` {#plugins}

**优先级从高到低依次为网页或命令行保存的逐项开关、主配置、默认预设。** [设置 → 插件](../plugins/) 和 `marglot plugins enable/disable` 共用 `$XDG_CONFIG_HOME/marglot/plugins/<标识>.json`（默认在 `~/.config` 下）。标识由仓库与主配置的绝对路径确定，换 `--state-dir` 不改变这份选择。只保存改动和联动的开关。手写注释、排版和插件参数原样保留。

用 `marglot doctor` 查文件位置，`doctor --json` 的 `plugin_settings.overrides` 列出覆盖项。想完全恢复主配置时，停服后将该 JSON 文件移到别处再启动。`init-config` 只生成主配置，不清除开关。手写配置示例如下。

```toml
[plugins]
enable  = ["builds", "zh-en-sync"]   # 仅加开编译和同步检查
disable = ["drafts"]                 # 关闭：默认开启的插件
```

- `marglot init-config` 预览 `default`，`marglot init-config --preset minimal` 预览最小预设。加 `--write` 写入。
- 没有配置、没有 `[plugins]` 或省略 `enable` 时，使用 `default` 的[八个可选插件](../plugins/)。需要关闭其中某项可用 `disable`。
- 显式写了 `enable` 时，基础插件之外只加载列出的插件。空列表 `enable = []` 对应 `minimal`。从生成的列表里删除某项即可关闭，修改后重启服务。
- **手写列表需要自行处理依赖**。关掉一个插件时，依赖它的插件也要关；启用一个插件时，它的依赖也必须已启用。网页与命令行切换时会提示并联动。手写列表里名字写错、依赖缺失、同一个名字同时出现在 `enable` 与 `disable` 里，都会在启动时直接报错。
- `access-loopback` 与 `store-sqlite` 是基座，不能关闭。
- **第三方插件**可用网页开关、命令行或 `enable` 列表启用。只支持本机已安装的入口。

### 插件命名空间

每个插件在 `[plugins.<插件名>]` 下有自己的配置表，插件代码里经 `ctx.config` 读取。内置插件目前用到的：

| 表 | 键 | 说明 |
|---|---|---|
| `[plugins.zh-en-sync]` | `tool` | 脚本路径，优先于论文和 `[defaults]` 的 `sync_tool`。都未指定时双语稿自动使用随包脚本 |
| `[plugins.builds]` | `tools` | 编译命令额外允许的可执行文件，例如 `["make"]`；默认只允许 latexmk、xelatex、pdflatex、lualatex、bibtex、biber |

## 命令行通用参数

所有子命令都接受：

- `--config <文件>`：配置文件。
- `--repo <目录>`：临时改读另一个稿件仓库的 checkout，比如预览一个分支。
- `--state-dir <目录>`：把批注库与缓存放到别处，适合演示和测试，不碰真实批注。

## 环境变量

| 变量 | 说明 |
|---|---|
| `MARGLOT_ALLOWED_HOSTS` | 额外放行的 `Host` 主机名，逗号分隔，见[安全与访问](./security#allowed-hosts) |

旧前缀 `PAPER_REVIEW_` 仍然接受，两者都设置时以 `MARGLOT_` 为准。

## 数据存放在哪里

批注与缓存都在 `<论文>/paper-session/review/` 下，请把 `paper-session/` 加入论文仓库的 `.gitignore`：

| 路径 | 内容 |
|---|---|
| `annotations.sqlite` | 批注、已读标记、轮次记录 |
| `cache/` | `rebuild` 写出的渲染快照与统计 |
| `builds/` | 编译日志与结果（`builds` 插件） |
| `events/` | 提交一轮时写出的事件（`round-events` 插件） |
| `exports/` | `export` 写出的 JSON 与 Markdown |
| `server.json` | 正在运行的服务的端口，`rebuild` 据此通知页面刷新 |

时间一律以 UTC 存储，网页按浏览器本地时间显示。
