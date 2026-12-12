<p align="center">
  <img src="docs/public/seal.svg" width="56" height="56" alt="朱批印章">
</p>

<h1 align="center">Marglot · 朱批</h1>

<p align="center"><strong>中英双语 LaTeX 论文的本地审阅工作台</strong></p>

<p align="center">
  逐段对照中英稿，把批注留在原文上，下一轮直接查看改了哪里。
</p>

<p align="center">
  <a href="#快速体验">快速体验</a> ·
  <a href="#接入自己的稿件">接入自己的稿件</a> ·
  <a href="https://yangtaihong59.github.io/marglot/">完整文档</a> ·
  <a href="LICENSE">MPL-2.0</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="2304" height="1440" alt="Marglot 的平铺审阅工作台，左侧是章节目录，正文窗口并排显示中英文、段内修改和批注">
</picture>

<p align="center"><sub>虚构示例稿件中的逐段对照、行内差异和批注。</sub></p>

## 快速体验

需要 **Python 3.11 或更新版本**和 **Git**。仓库自带一篇虚构的示例论文，启动网页无需前端构建。

```bash
git clone https://github.com/yangtaihong59/marglot.git
cd marglot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m marglot serve --paper example
```

打开 [localhost:8790](http://127.0.0.1:8790/)。默认版面左侧是目录，右侧是正文。切到「双」即可对照中英稿，选中文字就能写第一条批注。端口已占用或需要从另一台机器访问时，见[快速开始](docs/guide/quick-start.md)。

如需把 Marglot 安装为命令，在克隆的仓库根目录运行 `pipx install .` 或 `uv tool install .`。安装后运行 `marglot doctor` 检查环境，进入自己的论文仓库后可直接运行 `marglot serve`。更多安装方式见[快速开始](docs/guide/quick-start.md#install)。

## 一轮审阅怎么走

1. **读稿与批注。** 中文主稿和英文稿用稳定的段落编号对齐。选中文字写批注，后续讨论接在同一条批注下面。
2. **提交一轮。** 确认批注清单后，Marglot 锁定本轮并保存当时的稿件快照，包括尚未提交到 Git 的稿件改动。
3. **改稿与回复。** 合作者可以导出 Markdown 批注清单，也可以让 AI 助手通过 MCP 读取批注并写回处理结果。
4. **复核修改。** 把上一轮设为对比基准，在原段落查看中英增删，逐条接受或追问。标过已读的段落再次变动后，会回到未读并显示读过的版本与当前版本的差异。

[看完整审阅流程](docs/guide/workflow.md) · [命令行与 MCP](docs/guide/mcp.md)

## 把稿件、PDF 和批注放在一起

- **按论文组织文档。** 在同一篇论文下登记正文、补充材料和审稿回复。每份文档各自记录已读进度、批注和对比基准。支持单语文档。
- **按任务安排窗口。** 在桌面把正文、PDF、目录和批注平铺在一起。平板可两格并排，手机可全屏阅读当前文档，布局随设备调整。工作区可一键关闭并撤销，也可以运行 `marglot ui close-workspace 2`。
- **对照定稿版面。** 打开 LaTeX 编译出的 PDF。编译时开启 SyncTeX 后，可以在 PDF 和正文之间定位到句子。
- **检查中英同步。** 启用同步插件后，逐段查看中文改动后英文是否跟上。按块保存 LaTeX 后，可自动重编改动侧的 PDF 并在窗口里更新。论证骨架可在文本和导图中叠加中英文盲读对照，证据核实也可以按需使用。

## 接入自己的稿件

复制根目录的 `config.toml` 为 `config.local.toml`，把内容改成自己的路径。下面以 `../my-papers/my-paper/manuscript/` 下的稿件为例。

```toml
repo = "../my-papers"

[[papers]]
id = "my-paper"
dir = "my-paper"
manuscript = "manuscript"
title = "我的论文"
default_base = "last-round"
```

```bash
python -m marglot serve --config config.local.toml --paper my-paper
```

在中英稿里给对应的段落使用同一个 `%%¶` 编号。如果一篇论文有多份文档，可以用 `paper-review.toml` 指定每份文档的主文件和构建产物。

[配置参考](docs/guide/configuration.md) · [段落编号与文档清单](docs/guide/manuscript.md) · [Marglot 使用 skill 与旧稿接入脚本](skills/marglot/SKILL.md)

## 本地部署与数据

服务监听本机回环地址，网页所用的 KaTeX 和 PDF 阅读器随仓库分发。批注、已读状态和轮次记录保存在每篇论文的 `paper-session/review/`。远程使用可通过 SSH 转发访问。按块编辑和运行稿件编译命令需要显式启用相应插件。

[安全与访问](docs/guide/security.md) · [按块编辑源码](docs/guide/block-edit.md)

## 扩展与开发

Marglot 的内置功能和第三方插件使用同一套接口。插件可以添加页面功能、注册命令或订阅审阅事件。插件注册的命令也会自动成为 MCP 工具。

- [插件总览](docs/plugins/index.md)、[插件开发指南](PLUGINS.md)和[最小示例](examples/marglot-hello/)
- [论证骨架](docs/skeleton.md)与[自定义 LaTeX 渲染规则](docs/guide/render-rules.md)
- [从 paper-review 升级](docs/guide/upgrade.md)和[更新日志](CHANGELOG.md)

测试使用虚拟环境中的开发依赖。

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest
```

## 许可证

Marglot 自有代码采用 [Mozilla Public License 2.0](LICENSE)（`MPL-2.0`）。

随项目分发的 [KaTeX](static/vendor/katex/LICENSE) 和 [CodeMirror 6](static/vendor/codemirror/LICENSE) 使用 MIT 许可证。[PDF.js](static/vendor/pdfjs/LICENSE) 使用 Apache-2.0。
