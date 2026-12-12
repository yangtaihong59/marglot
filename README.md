<p align="center"><strong>中文</strong> | <a href="README.en.md">English</a></p>

<p align="center">
  <img src="docs/public/seal.svg" width="72" height="72" alt="朱批印章">
</p>

<h1 align="center">Marglot · 朱批</h1>

<p align="center">在本地逐段对照中英 LaTeX 论文，写批注，按轮复核改稿。</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL--2.0-a83226" alt="License MPL-2.0"></a>
  <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-385c7d" alt="Python ≥3.11">
  <img src="https://img.shields.io/badge/%E5%89%8D%E7%AB%AF-%E6%97%A0%E9%9C%80%E6%9E%84%E5%BB%BA-57606a" alt="前端无需构建">
</p>

## 快速开始

准备 Python 3.11+、Git 和 pipx。在论文仓库内运行：

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
marglot doctor
marglot serve
```

打开 [127.0.0.1:8790](http://127.0.0.1:8790/)。在正文窗口切到「双」，选中文字写第一条批注。[安装说明](docs/guide/quick-start.md)

<details>
<summary>从源码运行虚构示例</summary>

```bash
git clone https://github.com/yangtaihong59/marglot.git
cd marglot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m marglot serve --paper example
```

</details>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/public/review-dark.webp">
  <img src="docs/public/review-light.webp" width="2304" alt="虚构稿件的审阅界面，章节目录、双语正文、行内差异和批注并排显示">
</picture>

## 功能

<table>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/bilingual.webp" width="400" alt="同一段的中英文并排，段下批注对应高亮的引文"><br>
      <strong>双语对照与批注</strong><br>
      逐段对照中英稿，把批注留在引文旁。
    </td>
    <td width="50%">
      <img src="docs/public/readme/round-diff.webp" width="400" alt="相对上一轮的行内增删"><br>
      <strong>轮次差异</strong><br>
      以上一轮快照为基准，在段落里看增删。
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/pdf-synctex.webp" width="400" alt="正文和 PDF 高亮同一句"><br>
      <strong>PDF 与 SyncTeX</strong><br>
      在网页正文与编译出的 PDF 之间按句定位。
    </td>
    <td width="50%">
      <img src="docs/public/readme/skeleton.webp" width="400" alt="论证骨架导图叠加盲读结果，红线连起断裂的相邻句"><br>
      <strong>论证骨架与盲读</strong><br>
      展开全文、节、段、句，叠加盲读者发现的衔接问题。
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/public/readme/workspaces.webp" width="400" alt="工作区面板的编号、关闭按钮和撤销提示"><br>
      <strong>平铺窗口与工作区</strong><br>
      把目录、正文、PDF 和批注按任务摆在一起。
    </td>
    <td width="50%">
      <img src="docs/public/readme/block-edit.webp" width="400" alt="正文段落内打开 LaTeX 编辑器和即时预览"><br>
      <strong>按块编辑源码</strong><br>
      启用插件后，在原位改一段 LaTeX 并预览。
    </td>
  </tr>
</table>

## 一轮审阅

```mermaid
flowchart LR
  A["批注"] --> B["提交一轮并保存快照"]
  B --> C["改稿／AI 经 MCP 回复"]
  C --> D["对比复核"]
  D --> E["下一轮"]
```

[审阅流程](docs/guide/workflow.md) · [命令行与 MCP](docs/guide/mcp.md)

## 接入自己的稿件

以下配置读取 `../my-papers/my-paper/manuscript/`。将它保存为 `config.local.toml`：

```toml
repo = "../my-papers"

[[papers]]
id = "my-paper"
dir = "my-paper"
manuscript = "manuscript"
```

```bash
marglot serve --config config.local.toml --paper my-paper
```

中英对应段落用同一个 `%%¶` 编号。多文档论文可用 `paper-review.toml` 声明正文、补充材料和审稿回复。

[配置参考](docs/guide/configuration.md) · [段落编号与文档清单](docs/guide/manuscript.md) · [Marglot skill](skills/marglot/SKILL.md) · [旧稿接入脚本](skills/marglot/scripts/onboard_paper.py)

<details>
<summary>本地部署与数据</summary>

服务默认监听回环地址。KaTeX 和 PDF 阅读器随包分发。批注、已读状态和轮次记录保存在每篇论文的 `paper-session/review/`。可通过 SSH 端口转发远程访问。源码编辑和稿件编译需要启用相应插件。

[安全与访问](docs/guide/security.md) · [按块编辑源码](docs/guide/block-edit.md)

</details>

<details>
<summary>扩展与开发</summary>

插件可添加界面、命令和审阅事件处理。插件命令也可通过 MCP 调用。

- [插件总览](docs/plugins/index.md) · [开发指南](PLUGINS.md) · [最小插件](examples/marglot-hello/)
- [论证骨架](docs/skeleton.md) · [LaTeX 渲染规则](docs/guide/render-rules.md)
- [从 paper-review 升级](docs/guide/upgrade.md) · [更新日志](CHANGELOG.md)

</details>

<details>
<summary>运行测试</summary>

在虚拟环境中执行：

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
