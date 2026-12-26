<h1 align="center"><img src="docs/public/seal.svg" width="38" align="top" alt="朱批"> Marglot · 朱批</h1>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL--2.0-a83226" height="20" alt="License MPL-2.0"></a>
  <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-385c7d" height="20" alt="Python ≥3.11">
  <a href="https://yangtaihong59.github.io/marglot/"><img src="https://img.shields.io/badge/Docs-Guide-146fba" height="20" alt="Docs"></a>
  <img src="docs/public/readme/latex.svg" height="20" alt="LaTeX">
</p>

<p align="center"><strong>与 AI 一起审阅双语 LaTeX 论文，逐段对照中英文，在原句旁批注、回复、核对修改。</strong></p>

<p align="center">
  <a href="https://yangtaihong59.github.io/marglot/demo/"><strong>观看演示</strong></a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="https://yangtaihong59.github.io/marglot/">使用文档</a> ·
  <a href="README.en.md">English</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/readme/review-dark.png">
  <img src="docs/public/readme/review-light.png" width="100%" alt="示例论文的两轮批注。中文侧核对公式指数，英文侧讨论是否注明定理名称。每条回复都可接受、再改或查看前后对比。">
</picture>

**在浏览器里读稿，在原来的 Git 仓库里改稿。** 你选中一句话写下问题，合作者或 AI 助手通过[命令行与 MCP](docs/guide/mcp.md) 逐条回复。提交时的稿件会保留一份快照，之后可以回到原段落[核对每一轮修改](docs/guide/workflow.md)。

## 快速开始

准备好 **Python 3.11+、Git 和 pipx**。示例在本机运行，读稿和批注无需安装 TeX，也无需接入 AI。[其他安装方式](docs/guide/quick-start.md)

```bash
git clone https://github.com/yangtaihong59/marglot.git
cd marglot
pipx install .
marglot serve --config config.toml --paper example --next-free
```

打开终端显示的地址，默认是 [127.0.0.1:8790](http://127.0.0.1:8790/)。用仓库附带的[示例稿](examples/demo-paper/manuscript/)复现上图的第一条批注。

1. **划一句。** 在「阅读」窗口选「双」，划选引言第二段的「公式」，点「＋ 批注」。输入“中英文公式里的指数一致吗？”后按 <kbd>Enter</kbd> 保存。
2. **提交批注。** 在顶栏确认提交。Marglot 会保存这一刻的稿件快照，此后新写的批注归入下一轮。
3. **核对回复。** 让合作者或 [AI 助手](docs/guide/mcp.md)处理，也可以自己在另一个终端回复。回到原段落，点「改前 / 改后」检查修改，满意就「接受」，有疑问就点「再改」。

<details>
<summary>自己试一次命令行回复</summary>

在另一个终端进入刚克隆的 `marglot` 目录。先查看提交的批注，再把第二条命令里的 `1` 换成实际编号。

```bash
marglot export --config config.toml --paper example --print md
marglot reply --config config.toml --paper example --id 1 --status replied --reply "两边三个指数均为 2。"
```

本例只核对公式。如果你还修改了源文件，先运行 `marglot rebuild --config config.toml --paper example` 检查解析结果，再用 `marglot sync-reader --config config.toml --paper example` 更新已打开的阅读窗口。

</details>

## 复查一篇论文

**“偏差有多大？”** 在这篇虚构的城市热环境论文中，作者要求补上误差值。看引言第二段，中文和英文都增加了 **1.8 °C**，原批注和回复就在下方。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="100%" alt="双语稿件的目录、段落对比与历史批注。蓝色标出新增误差值，红色删除线标出旧的表述。">
</picture>

| 想确认什么 | 从哪里看 |
| --- | --- |
| 上次读完之后，哪几段又改了？ | [阅读窗口](docs/guide/ui.md)把改过的段落重新标为未读。按 <kbd>↓</kbd> 跳到下一处，按 <kbd>←</kbd> 对比，按 <kbd>→</kbd> 标为已读。 |
| 这句话在成稿里排在哪里？ | 编译时启用 SyncTeX，按住 <kbd>Alt</kbd> 单击，在[正文和 PDF](docs/public/readme/pdf-synctex.webp)之间相互定位。 |
| 引用的论文能支持这个结论吗？ | 打开已登记的[文献 PDF](docs/pdf-evidence.md)，对照摘录、译文与评价，回到本文核对措辞。 |
| 从方法到结论，论证有没有跳步？ | 展开[论证骨架](docs/skeleton.md)，从章节追到段落和句子，也可以顺读、逐段盲读、核对篇幅和锁定定稿。[查看示例图](docs/public/readme/skeleton.webp) |
| AI 助手有哪些事需要我决定？ | 在[简报](docs/guide/briefs.md)里看待决定事项与正式任务，从[站内链接](docs/guide/links.md)回到对应段落或批注。 |

按 <kbd>Ctrl</kbd> / <kbd>⌘</kbd> + <kbd>K</kbd> 打开[本地搜索](docs/search.md)。首次使用时点按钮建立索引。要一起审阅配图或演示片段，可在「设置 → 插件」开启[图片审阅](docs/image-review.md)或[视频审阅](docs/video-review.md)，两项默认关闭。

## 接入自己的论文

已按上文安装可直接使用。若跳过示例，运行 `pipx install "git+https://github.com/yangtaihong59/marglot.git"`。

如果你的论文在 Git 仓库里，可以先从一对主文件开始。在[中文稿](examples/demo-paper/manuscript/langs/zh/sections/introduction.tex)与[英文稿](examples/demo-paper/manuscript/langs/en/sections/introduction.tex)对应的段落前写相同的编号，例如 `%%¶ intro-02`。移动段落时保留编号，批注就能跟着它走。

升级前先读[旧稿迁移指南](docs/guide/migration.md)。新稿参照[示例清单](examples/demo-paper/paper-review.toml)配置语言。

```text
my-papers/
└── my-paper/
    ├── paper-review.toml
    └── manuscript/langs/
        ├── zh/main.tex
        └── en/main.tex
```

按 <kbd>Ctrl</kbd> + <kbd>C</kbd> 停止示例服务。进入论文仓库根目录 `my-papers/`，预览并确认配置后启动。

```bash
marglot init-config
marglot init-config --write
marglot doctor
marglot serve --paper my-paper --next-free
```

> **保存源码会写回原始 `.tex` 文件。** 如果文档清单指定了编译命令，保存后还可能触发本机编译。接入陌生仓库前请先[检查配置](docs/guide/security.md)。

批注、已读状态和轮次记录默认保存在 `my-paper/paper-session/review/`，建议将 `paper-session/` 加入论文仓库的 `.gitignore`。正文、补充材料和审稿回复可以在同一份[文档清单](docs/guide/manuscript.md)中登记。

## 更多帮助

<details>
<summary>配置、插件与数据</summary>

用 `marglot init-docs --paper my-paper` 预览编译命令和文档清单，确认后加 `--write` 写入。只需基本的阅读和批注时，可用 `marglot init-config --preset minimal --write` 创建精简配置。网页里的插件开关优先于配置文件，用 `marglot doctor` 查看覆盖位置。

如果带批注的段落被删除，在「批注列表」点原批注，仍能回看回复。编辑源码前请阅读[按块编辑指南](docs/guide/block-edit.md)。

[平铺工作区](docs/public/readme/workspaces.webp) · [Agent 使用指南](skills/marglot/SKILL.md) · [交互式教学](skills/marglot-tutor/SKILL.md)

</details>

<details>
<summary>指定论文目录，默认与上一轮对比</summary>

要让正文默认对比最近一次提交批注时的稿件，在 `my-papers/` 下创建 `config.local.toml`。其中 `repo` 相对于配置文件，`dir` 相对于仓库。

```toml
repo = "."

[[papers]]
id = "my-paper"
dir = "my-paper"
manuscript = "manuscript"
default_base = "last-round"
```

```bash
marglot serve --config config.local.toml --paper my-paper --next-free
```

未设置 `default_base` 时，Marglot 自动选择同步点，找不到时使用 Git HEAD。正文、补充材料和审稿回复可以在 `my-paper/paper-review.toml` 中逐份声明。

[配置参考](docs/guide/configuration.md) · [编号与文档清单](docs/guide/manuscript.md) · [旧稿接入脚本](skills/marglot/scripts/onboard_paper.py) · [Marglot skill](skills/marglot/SKILL.md)

</details>

<details>
<summary>升级与自动检查</summary>

如果旧版还没有 `upgrade` 命令，且你按上文示例用 pipx 从本地克隆安装，首次需手动升级。在原 Marglot 克隆目录确认工作区干净后运行

```bash
git pull --ff-only
pipx install --force .
```

之后在平时运行 Marglot 的终端执行 `marglot upgrade --check` 查看更新，运行 `marglot upgrade` 并输入 `y` 确认升级，`marglot --version` 显示当前日期与短提交号。升级后按原启动命令重启服务。其他安装方式见[升级说明](docs/guide/quick-start.md)。

**自动检查更新**

`marglot serve` 启动后默认在后台每 6 小时只读查询一次上游提交（不上传本地信息），结果缓存在 `$XDG_CACHE_HOME/marglot/update.json`。发现新版本时，网页顶栏会出现「有新版本」面板，本机访问时可直接点「升级并重启」在后台一键升级并原地重启服务；交互式命令行每天最多在 stderr 末尾提醒一次（`--json`、MCP 与非 TTY 不受影响）。

如需关闭自动检查更新，可在网页「设置 → 常规」中关闭「自动检查更新」，或设置环境变量 `MARGLOT_NO_UPDATE_CHECK=1`。

</details>

<details>
<summary>本地部署与远程访问</summary>

服务默认监听回环地址。KaTeX 和 PDF 阅读器随包分发，无需构建前端。可通过 SSH 端口转发远程访问。

[安全与访问](docs/guide/security.md)

</details>

<details>
<summary>扩展与开发</summary>

插件可添加界面、命令和审阅事件处理。MCP 可调用稿件命令，插件开关仅供查询。`default` 预设提供多个领域工具，可用 `action="help"` 查参数，按 `nextSteps` 从轮次、证据或骨架目录逐项查看详情。

- [任务](docs/tasks.md) · [插件 SDK](docs/plugins/sdk.md) · [插件总览](docs/plugins/index.md) · [开发指南](PLUGINS.md) · [最小插件](examples/marglot-hello/) · [窗口设计规范](skills/marglot-ui-design/SKILL.md)
- [双向引用](docs/guide/crossrefs.md) · 按图表、章节或公式查被引位置，按段落反查引用目标
- [命令行与 MCP](docs/guide/mcp.md) · [简报](docs/guide/briefs.md) · [LaTeX 渲染规则](docs/guide/render-rules.md)
- [从 paper-review 升级](docs/guide/upgrade.md) · [更新日志](CHANGELOG.md)

</details>

<details>
<summary>运行测试</summary>

在 Marglot 源码目录的虚拟环境中执行以下命令。

```bash
python -m pip install -e ".[dev]"
python -m playwright install chromium
python -m pytest
ruff check .
```

</details>

<details>
<summary>许可证</summary>

Marglot 采用 [Mozilla Public License 2.0](LICENSE)。随包分发的 [KaTeX](static/vendor/katex/LICENSE) 和 [CodeMirror 6](static/vendor/codemirror/LICENSE) 使用 MIT 许可证。[PDF.js](static/vendor/pdfjs/LICENSE) 使用 Apache-2.0。

</details>

## 开发与发布

稳定版使用 `main`，日常开发使用 `dev`。提交改动前请阅读[分支与发布流程](CONTRIBUTING.md)。
