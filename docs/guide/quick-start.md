# 快速开始

Marglot 是一个本机运行的网页服务：读取 Git 仓库里的 LaTeX 稿件，把中文主稿和英文稿逐段并排显示，让你在段落上批注。它只监听回环地址，页面不访问任何 CDN，也不需要前端构建。

## 准备

- Python **3.11** 或更高版本，以及 Git。
- 可选：`pdfinfo`（poppler-utils），用来显示页数；证据核实另用 `pdftoppm`、`pdftotext`。PDF 插图与 PDF 阅读器由浏览器里的 pdf.js 渲染，不需要外部程序。

```bash
git clone https://github.com/yangtaihong59/marglot.git
cd marglot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 安装为命令 {#install}

上面是从源码目录运行（`python -m marglot`）。也可以把它装成命令 `marglot`，在任意目录使用：

```bash
pipx install "git+https://github.com/yangtaihong59/marglot.git"
uv tool install "git+https://github.com/yangtaihong59/marglot.git"
pip install -e ".[dev]"                             # 开发安装：改源码即生效，并装上 pytest、httpx、playwright、ruff
```

TeX Live、git、poppler 是系统程序，pip 不会装。装好后运行 `marglot doctor` 自检：它列出 Python 依赖、git、latexmk / xelatex / pdflatex / bibtex / biber、pdfinfo / pdftoppm / pdftotext 是否可用，每项标明“必需 / 可选”、对应哪个功能，缺失时按 Linux / macOS / Windows 给出安装命令；必需项缺失时退出码为 1，`--json` 输出机器可读结果。

普通安装不带本机的 `config.toml`。在论文仓库根运行 `marglot serve`，或用 `marglot serve --repo <论文仓库>`。Marglot 会读取该目录的 `marglot.toml`，找不到就用内置默认值。源码运行和可编辑安装优先读工具目录的 `config.toml`。显式指定的 `--config` 始终优先。

### 选一个起步预设 {#presets}

普通安装后，在论文仓库根选一个预设。默认的 `basic` 适合先读稿、批注、看改动和骨架。`author` 另开中英同步检查与徽标、编译、按块编辑、证据核实、轮次事件和[写作倾向](./mcp#style)。

```bash
marglot init-config --preset author          # 预览，基础预设把 author 换成 basic
marglot init-config --preset author --write  # 确认后写入 marglot.toml，不覆盖已有文件
marglot plugins                              # 核对启用的插件
```

预览末尾列出所有默认关闭的内置插件、依赖和写入或执行权限。`[x]` 表示预设已开启。请留意 `block-edit` 保存时会改写 `.tex`，`builds` 允许网页触发编译命令。以后调整 `[plugins]` 的 `enable` 列表并重启服务即可。

### 交给 AI 代理安装 {#agent-install}

把下面这段发给你的 AI 代理：

```text
帮我安装 Marglot（https://github.com/yangtaihong59/marglot），并按仓库里的 skills/marglot-tutor/SKILL.md 带我上手。
开始前先问我：是参考作者的工作流（author 预设），还是从基础开始自己摸索、用到再加插件（basic 预设）。
每次只教一课，让我自己在网页上操作。
```

你选好预设后，代理会安装并运行 `marglot doctor` 自检，在临时仓库用示例稿带你练习“批注 → AI 改稿 → 看改动”，再接入自己的论文。

## 启动

仓库自带一篇虚构的示例论文（`examples/demo-paper`），可以直接打开：

```bash
python -m marglot list                    # 列出已登记的论文与各自的文档
python -m marglot serve --paper example   # 默认端口 8790，只监听 127.0.0.1
```

然后在浏览器打开 <http://127.0.0.1:8790/>。

- `--paper` 只决定默认打开哪篇。换论文用页面顶栏的论文选择器，换文档用文档窗口标题栏的选择器，都不用重启。
- 桌面平铺窗右上角的两个分栏图标可以在右侧或下方新开窗口。点 ⋯ 查看更多命令，点 × 关闭本窗。
- 端口被占用时，用 `--port 8791` 指定，或加 `--next-free` 顺延到下一个空闲端口。
- 想接入自己的稿件，见[配置](./configuration)。

::: tip 包装脚本
仓库根目录的 `./review` 等同于 `python -m marglot`，可以在任意目录调用，例如 `path/to/marglot/review export --paper example`。
:::

## 在远程机器上用 {#remote}

服务只监听回环地址，远程查看请用 SSH 端口转发。在自己的电脑上运行：

```bash
ssh -N -L 8790:127.0.0.1:8790 <服务器别名>
```

再打开 <http://127.0.0.1:8790/> 即可。如果要经私网反向代理访问，见[安全与访问](./security#allowed-hosts)。

## 让服务常驻

服务需要长期运行时，可以放进 tmux。建议用独立的 tmux socket（`-L`），以免误操作你自己的其他 tmux 会话；`env -u TMUX` 让命令在已有的 tmux 里也能执行：

```bash
cd /path/to/marglot
env -u TMUX tmux -L marglot new-session -d -s marglot \
  "bash --noprofile --norc -c 'source .venv/bin/activate && exec python -m marglot serve --paper example'"

env -u TMUX tmux -L marglot ls                          # 查看
env -u TMUX tmux -L marglot attach -t marglot           # 看输出，Ctrl-b d 退出
env -u TMUX tmux -L marglot kill-session -t marglot     # 停止；重启即先停再启动
```

`bash --noprofile --norc` 避免交互式 shell 配置干扰服务启动。用 systemd 用户服务等其他方式常驻也可以，只要监听地址保持为回环。

## 常见问题 {#faq}

### 改了 .tex 或 paper-review.toml，怎么在原处看结果？

点文档顶部更新提示条里的「重新载入」。也可以打开「文档管理」，在对应文档旁点「重新解析」。要同时更新 PDF，点「编译并解析」。这个按钮需要启用 `builds`，并为文档配置 `build`。切换论文或文档后，地址栏会跟着更新，刷新仍会打开当前稿件。

### 怎么开启按块编辑和编译？保存后要手动编译吗？

基础预设默认关闭这两个插件。`block-edit` 会写入 `.tex`，`builds` 会执行本机命令。请先确认稿件可信，核对每份文档的 `build` 命令，再在服务实际读取的配置文件（如仓库根的 `marglot.toml`）中加入下面两项，保留已启用的其他插件，然后重启服务。

```toml
[plugins]
enable = ["builds", "block-edit"]
```

在段落上按 `s` 或点「源码」，修改后按 `Ctrl+S`（Mac 上按 `⌘S`）。配置好编译命令后，[按块编辑](./block-edit)默认在后台自动重编 PDF，打开的 PDF 窗口会随之更新。只改了一种语言就只编这一侧，改共享文件会两侧都编。

### 为什么 PDF 菜单里缺一份文档？

先用 `marglot doctor` 检查。若 PDF 和主文件放在一起，在[文档清单](./manuscript#doc-list)中找到对应的 `[[docs]]`，设 `build_dir = "."`，并核对编译命令的 `-outdir`，然后重新载入。阅读器只查配置的目录。

### 修订标记和算法还要手配吗？

`\hl` 已显示为高亮，`\sout`、`\st` 显示为删除线，`\ul`、`\uline` 显示为下划线。`algorithm` 和 `algorithm*` 会显示带编号的算法标题。自定义宏或环境仍可用 [`[render]` 规则](./render-rules#config)。如果以前把 `hl` 加进了 `wrap`，请先移除这一项再重新载入，手写规则优先于内置样式。

## 下一步

- [稿件组织](./manuscript)：中文主稿、段落编号与文档清单。
- [一轮审阅](./workflow)：从批注到回复的完整流程。
- [插件总览](../plugins/)：哪些功能默认开启，怎么开关。
