<p align="center"><strong>中文</strong> · <a href="README.en.md">English</a></p>

<h1 align="center"><img src="docs/public/seal.svg" width="40" alt="朱批印章" align="top"> Marglot · 朱批</h1>

<p align="center">人与 AI 共同写作 LaTeX 论文的本地工作台：作者读稿、批注、定方向，AI 经命令行与 MCP 改稿、编译、回复。</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL--2.0-a83226" alt="License MPL-2.0"></a>
  <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-385c7d" alt="Python ≥3.11">
</p>

<p align="center">
  <a href="#用示例稿试一轮">试用示例稿</a> ·
  <a href="#接入自己的稿件">接入自己的稿件</a> ·
  <a href="docs/guide/workflow.md">审阅指南</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="2304" alt="虚构的城市热环境论文，左侧是目录，中文主稿和英文译稿并排显示增删，段下保留批注和回复">
</picture>

引言第二段的批注要求补上误差值。红色删除线标出原文，中英文都用蓝色标出了新增的 **1.8 °C**。

## 目标

Marglot 让人与 AI 高效地共同写一篇 LaTeX 论文。作者负责判断与取舍，AI 负责起草、改稿与检查。Marglot 把双方接在同一份稿件上，让每一轮往返更快、信息不丢：

- **作者一侧**：读稿、批注、看本轮改动、核对论证骨架都在同一页面完成，一眼看出 AI 改了什么、有没有照批注改。
- **AI 一侧**：命令行与 MCP 都支持稿件操作，包括导出批注、改稿、编译、逐条回复、写 AI 批注，以及让作者的页面跳到某一句。
- **共同依据**：段落编号、轮次快照、论证骨架与主旨文件，让双方指着同一段、同一句、同一个论点说话。

## 用示例稿试一轮

用 Python 3.11+、Git 和 pipx 启动仓库自带的[虚构示例稿](examples/demo-paper/manuscript/)。读稿和批注无需安装 TeX。

```bash
git clone https://github.com/yangtaihong59/marglot.git
pipx install ./marglot
marglot serve --config marglot/config.toml --paper example --next-free
```

打开终端显示的本地地址（默认端口 `8790`）。在「阅读」窗口选「双」，找到第二段的公式。

1. **写批注。** 选中中文的「公式」，点「＋ 批注」，输入“中英文公式里的指数一致吗？”并按 Enter 保存。
2. **提交本轮。** 点「提交批注」并确认。Marglot 在本地保存稿件快照，之后新写的批注归入下一轮。
3. **处理批注。** 你或合作者可以从命令行导出本轮批注，按需改稿，再逐条回复。

<details>
<summary>在另一个终端回复这条批注</summary>

在刚才运行 `git clone` 的目录执行。第一条命令列出最近提交的批注。如果编号不是 `#1`，请替换第二条命令中的 `1`。

```bash
marglot export --config marglot/config.toml --paper example --print md
marglot reply --config marglot/config.toml --paper example --id 1 --status replied --reply "已核对，两版的三个指数都是 2。"
```

本例只需核对公式。若修改了 `.tex` 文件，运行 `marglot rebuild --config marglot/config.toml --paper example` 刷新正文。也可以让 AI 助手通过 [MCP](docs/guide/mcp.md) 读取和回复批注。

</details>

**收到回复后**，展开「历史批注」，点「改前 / 改后」对照提交时的段落。问题解决就点「接受」，还想追问就点「再改」。下图是示例稿同一段落上的两轮批注。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/readme/notes-dark.webp">
  <img src="docs/public/readme/notes-light.webp" width="1564" alt="示例稿 intro-02 的两轮批注。中文侧核对公式指数，英文侧讨论是否写出定理名称，两条回复下方都有接受和再改按钮">
</picture>

## 接入自己的稿件

Marglot 按段落编号对齐中文主稿和英文译稿。例如，在[中文稿](examples/demo-paper/manuscript/zh/sections/introduction.tex)和[英文稿](examples/demo-paper/manuscript/sections/introduction.tex)的对应段落前，各写一行 `%%¶ intro-02`。移动段落时保留编号，批注会跟着段落走。改过的段落会重新标为未读。

点击「读后有改动」可对照上次阅读时的段落。看完按 `r` / `→` 或点段落右上角的「重新标为已读」。焦点在阅读窗口时（不在输入框、菜单或弹窗里），也可用 `↓` / `u` 与 `↑` / `p` 跳到下 / 上一段未读、`←` / `d` 开关当前段对比、`→` / `r` 切换已读。要一次标记当前语言视图的所有未读段落，点「⋯ → 全部标为已读」并确认。筛选隐藏的段落也会计入，点提示中的「撤销」可恢复原记录。

如果删掉了带批注的段落或标题，可以从「批注列表」或顶栏「待确认」跳到文末的「原段落已删除的批注」，继续接受回复或追问。

如果你的 Git 仓库里有下面这两个文件，Marglot 可以自动找到 `my-paper`。

```text
my-papers/
└── my-paper/manuscript/
    ├── zh/main.tex    # 中文主稿
    └── main.tex       # 英文译稿
```

<details>
<summary>没运行示例？单独安装 Marglot</summary>

准备好 Python 3.11+、Git 和 pipx，再运行以下命令。[其他安装方式](docs/guide/quick-start.md)

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
```

</details>

在论文仓库根运行 `marglot init-config` 可预览 `default` 预设，加 `--write` 生成 `marglot.toml`。未指定 `enable` 时，默认开启[九个官方扩展插件](docs/plugins/index.md)，包括论证骨架、编译、按块编辑和证据核验。双语稿自动用随包脚本检查同步。只需基础功能时，用 `marglot init-config --preset minimal --write` 新建配置，或把已有配置的 `[plugins]` 下的 `enable` 改为 `[]`。也可以让 AI 按 [marglot-tutor](skills/marglot-tutor/SKILL.md) 带你练习。

在「设置 → 插件」中按「官方 · 基础」「官方 · 扩展」「第三方」三个分区与 7 个功能分类浏览、搜索和切换插件，或用 `marglot plugins` 查看，再用 `marglot plugins enable` 或 `disable` 加插件名调整。网页端开关先写入草稿并即时标注依赖联动，离开插件页或关闭设置时自动一次性应用并刷新（保留工作区与阅读位置）；逐项覆盖按仓库和配置文件分别保存在用户配置目录，优先于主配置。用 `marglot doctor` 查看覆盖文件的位置。

**请先核对稿件和编译命令。** 保存源码会直接写回原 `.tex` 文件。如果 `paper-review.toml` 声明了 `build`，保存后默认会执行相应命令重编 PDF。

如果示例仍在运行，按 Ctrl+C 停止服务。进入 `my-papers/`，检查环境、查看论文列表并启动审阅。

```bash
marglot doctor
marglot list
marglot serve --paper my-paper --next-free
```

用 `marglot init-docs --paper my-paper` 预览探测到的 PDF 目录和各语言的编译命令。核对后加 `--write` 写入文档清单，再用 `marglot doctor` 检查配置。

批注、已读状态和轮次记录保存在 `my-paper/paper-session/review/`。建议把 `paper-session/` 加入论文仓库的 `.gitignore`。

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

## 简报

不同 AI 会话可以把实验结果、夜间进度和待决定事项写入全局简报库（默认 `$XDG_DATA_HOME/marglot/briefs/`，可在主配置 `[briefs] dir` 修改）。网页端打开「简报」应用按状态分组查看（`waiting` 置顶、`done` 默认折叠），点开正文划句批注；AI 会话运行 `marglot brief inbox --session exp-agent` 查待处理批注，再用 `note show` / `reply --paper _briefs` 回复。

有待决简报或待确认回复时，顶栏会显示待决提示（窄屏收进 ⋯ 菜单）。无论从启动器打开「简报」、点击顶栏提示，还是运行 `marglot ui briefs`（MCP `ui(action="briefs")`），都会排布为左侧简报列表、右侧首条待决简报（无待决时只开列表）。简报正文支持 `marglot:` 站内链接（可用 `marglot brief link` 生成并校验论文段落、批注、轮次或简报链接）；已有看板目录也可用 `marglot brief import-board ~/board --dry-run` 预览并只读导入。详情见[简报指南](docs/guide/briefs.md)。

## 升级

如果旧版还没有 `upgrade` 命令，且你按上文示例用 pipx 从本地克隆安装，首次需手动升级。在原 Marglot 克隆目录确认工作区干净后运行

```bash
git pull --ff-only
pipx install --force .
```

之后在平时运行 Marglot 的终端执行 `marglot upgrade --check` 查看更新，运行 `marglot upgrade` 并输入 `y` 确认升级，`marglot --version` 显示当前日期与短提交号。升级后按原启动命令重启服务。其他安装方式见[升级说明](docs/guide/quick-start.md#upgrade-faq)。

### 自动检查更新

`marglot serve` 启动后默认在后台每 6 小时只读查询一次上游提交（不上传本地信息），结果缓存在 `$XDG_CACHE_HOME/marglot/update.json`。发现新版本时，网页顶栏会出现「有新版本」面板，本机访问时可直接点「升级并重启」在后台一键升级并原地重启服务；交互式命令行每天最多在 stderr 末尾提醒一次（`--json`、MCP 与非 TTY 不受影响）。

如需关闭自动检查更新，可在网页「设置 → 常规」中关闭「自动检查更新」，或设置环境变量 `MARGLOT_NO_UPDATE_CHECK=1`。

## 其他审阅工具

从启动器打开「阅读」「批注列表」或「帮助」。窗口标题按「应用名 · 当前对象」显示，例如「阅读 · 补充材料」。

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="docs/public/readme/skeleton.webp"><img src="docs/public/readme/skeleton.webp" width="272" alt="论证导图中，红线标出加热与复测两句之间的衔接问题"></a><br>
      <strong>论证骨架</strong><br>
      逐层展开章节、段落和句子，查看<a href="docs/skeleton.md">盲读</a>标出的衔接问题。
    </td>
    <td width="33%" valign="top">
      <a href="docs/public/readme/pdf-synctex.webp" title="编译时加上 -synctex=1"><img src="docs/public/readme/pdf-synctex.webp" width="272" alt="网页正文和编译出的 PDF 同时高亮引言第一句"></a><br>
      <strong>PDF 与 SyncTeX</strong><br>
      按住 Alt 单击正文或 PDF 中的句子，在另一侧定位原句。
    </td>
    <td width="33%" valign="top">
      <a href="docs/public/readme/workspaces.webp"><img src="docs/public/readme/workspaces.webp" width="272" alt="示例论文的工作区从左到右平铺目录、正文和第一轮批注"></a><br>
      <strong>平铺窗口与工作区</strong><br>
      在同一工作区平铺目录、正文和批注，点批注跳回原文。
    </td>
  </tr>
</table>

在平板上，底栏显示当前文档的阅读进度，右侧两键可跳到上一段或下一段未读。

桌面平铺窗右上角有两个分栏按钮，可在右侧或下方新开窗口。点 ⋯ 打开菜单，上半部管理窗口，下半部调整本窗配置。正文的「显示」和「筛选」也在这里。点 × 关闭本窗。源码或主旨有未保存的修改时，关窗前会请你确认。

阅读窗口底栏显示全文和选区的字数统计，可在「设置 → 常规 → 文档显示」中关闭。点击正文或表格中已绑定的数字，可用[证据插件](docs/guide/mcp.md#data)查看来源和复算结果；也支持将主张绑定到同论文其他文档或本稿件的 `\label`/段落（[`kind="xref"` 内部引用](docs/guide/mcp.md#xref)），卡片点击直接跳转，并用 `marglot evidence xref-orphans` 反查未被指向的带标签节、表、图。

用键盘操作时，焦点移到 ⋯ 后按 Enter 或空格打开菜单，按 ↑ 或 ↓ 选择，按 Esc 关闭菜单并回到 ⋯。

用 [`block-edit` 插件](docs/guide/block-edit.md)按块编辑并预览 LaTeX。保存后阅读窗口保留原来的位置，重编后 PDF 也保留页码和滚动位置。

<details>
<summary>本地部署与远程访问</summary>

服务默认监听回环地址。KaTeX 和 PDF 阅读器随包分发，无需构建前端。可通过 SSH 端口转发远程访问。

[安全与访问](docs/guide/security.md)

</details>

<details>
<summary>扩展与开发</summary>

插件可添加界面、命令和审阅事件处理。MCP 可调用稿件命令，插件开关仅供查询。`default` 预设提供 10 个领域工具，可用 `action="help"` 查参数，按 `nextSteps` 从轮次、证据或骨架目录逐项查看详情。

- [插件总览](docs/plugins/index.md) · [开发指南](PLUGINS.md) · [最小插件](examples/marglot-hello/) · [窗口设计规范](skills/marglot-ui-design/SKILL.md)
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

## 共用审阅与本地搜索

正文、PDF、视频及可选图片审阅复用批注卡片、历史和动作，登记对象使用统一链接。本地搜索默认启用，需在搜索窗显式建立派生索引；旧版升级后可手动更新一次。正式任务并入简报，SDK及任务API保留，不再提供独立开发工具页和任务窗口。参见[搜索](docs/search.md)、[任务](docs/tasks.md)和[插件SDK](docs/plugins/sdk.md)。
