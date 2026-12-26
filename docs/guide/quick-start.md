# 快速开始

Marglot 是一个本机运行的网页服务：读取 Git 仓库里的 LaTeX 稿件，把不同语言的稿件逐段并排显示，让你在段落上批注。它只监听回环地址，页面不访问任何 CDN，也不需要前端构建。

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

普通安装后，在论文仓库根运行以下命令。不写配置也使用 `default`，在读稿、批注、对比和骨架之外，启用多语言同步检查与徽标、编译、按块编辑、证据核实、轮次事件和[写作倾向](./mcp#style)。

```bash
marglot init-config          # 预览默认预设，等同于 --preset default
marglot init-config --write  # 写入 marglot.toml，不覆盖已有文件
marglot plugins              # 核对启用的插件
```

**请先确认稿件可信，核对 `paper-review.toml` 的 `build` 命令。** 网页编辑源码时，保存会写回原 `.tex`，并默认按配置自动重编。没有 `build` 就不会编译。双语稿自动使用随包脚本，单语稿不运行同步检查，也不显示同步徽标。

预览末尾列出可选插件、依赖和权限，`[x]` 表示已开启。只想使用基础功能，首次写入请改用 `marglot init-config --preset minimal --write`。已有配置可将 `[plugins]` 的 `enable` 改为 `[]` 并重启服务。已有开关覆盖仍然优先，可用 `marglot doctor` 查看位置。

### 交给 AI 代理安装 {#agent-install}

把下面这段发给你的 AI 代理：

```text
帮我安装 Marglot（https://github.com/yangtaihong59/marglot），并按仓库里的 skills/marglot-tutor/SKILL.md 带我上手。
请介绍默认预设（default）和最小预设（minimal）的区别，说明保存源码和编译的影响。
每次只教一课，让我自己在网页上操作。
```

代理会安装并运行 `marglot doctor` 自检，在临时仓库用示例稿带你练习“批注 → AI 改稿 → 看改动”，再接入自己的论文。

## 启动

仓库自带一篇虚构的示例论文（`examples/demo-paper`），可以直接打开：

```bash
python -m marglot list                    # 列出已登记的论文与各自的文档
python -m marglot serve --paper example   # 默认端口 8790，只监听 127.0.0.1
```

然后在浏览器打开 <http://127.0.0.1:8790/>。

- `--paper` 只决定默认打开哪篇。换论文用页面顶栏的论文选择器，换文档用阅读窗口标题栏的选择器，都不用重启。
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

## 升级 Marglot {#upgrade}

`marglot serve` 启动后默认在后台每 6 小时做一次只读检查（`git ls-remote` 查询上游最新提交，不上传任何本地信息，超时或断网静默跳过，不阻塞服务启动与改稿）。检查结果缓存在 `$XDG_CACHE_HOME/marglot/update.json`（默认 `~/.cache/marglot/update.json`），多个服务进程共享。

有新版本时，页面顶栏右侧会出现「有新版本」提示，点开可查看当前/最新版本（日期 · 短提交号）、更新要点、一键复制 `marglot upgrade`，或选择「此版本不再提示」。在本机同源页面中，还可以直接点「**升级并重启**」：确认版本变化后，服务在后台执行与 `marglot upgrade --yes` 相同的检查、拉取、重装和验证步骤（升级期间照常阅读，本地有未提交改动或重装失败时保持旧版本运行），通过新环境导入验证后自动原地重启并保留原端口、参数与终端会话；所有已打开的页面会在「正在重启…」提示后自动接回，并恢复工作区、窗口布局与阅读位置。经反向代理或非本机访问时该按钮置灰不可用。普通交互式命令行每天也会在 stderr 末尾提醒一次（非 TTY、`--json` 与 MCP 不受影响）。可在设置 → **常规** → **自动检查更新**关闭，或设置环境变量 `MARGLOT_NO_UPDATE_CHECK=1`。

::: warning 一键升级重启风险
网页一键升级会在重启前用安装后的解释器运行 `python -m marglot --version` 做导入验证；如果新版本通过导入检查，但在实际启动服务时失败，旧服务进程已退出，服务会停止，此时需要在终端手动运行一次 `marglot serve`（必要时先运行 `marglot doctor` 排查）恢复。
:::

手动查看当前版本或升级：

```bash
marglot --version         # 显示当前版本（日期 · 短提交号）
marglot upgrade --check   # 立即检查并刷新缓存，版本号相同时也能看到新提交
marglot upgrade           # 输入 y 确认升级，默认取消
```

用 `pipx install ./marglot` 或 `pip install -e .` 安装时，命令会找到原克隆，按当前分支跟踪的上游快进并重装。用 Git URL 安装时会沿用原地址和指定的版本引用。升级后查看 `doctor` 摘要，按原启动命令重启服务。用过 `--next-free` 时请核对实际端口和 PID。

脚本可用 `marglot upgrade --check --json`，退出码 0 表示无需升级，1 表示有更新，2 表示检查失败。已确认要升级可用 `--yes`。

## 常见问题 {#faq}

### 旧版没有 upgrade 命令，怎么升级？ {#upgrade-faq}

在原克隆目录用 `git status` 确认工作区干净，再运行 `git pull --ff-only`。原来用 pipx 的运行 `pipx install --force .`，可编辑安装在原 venv 中运行 `python -m pip install -e .`。若直接用 Git URL 安装，运行 `python -m pip install -U 'git+<原仓库地址>'`。如果版本号没变，运行后仍找不到新命令，再加 `--force-reinstall --no-deps` 重装 Marglot。重启服务，下次就能直接用 `marglot upgrade`。

### 为 Safari 手改过 PDF 阅读器，升级说有本地改动怎么办？

在命令显示的克隆目录运行 `git diff HEAD -- static/shell/apps/pdf.js static/vendor/pdfjs` 看改动。上游也改了同一文件时，升级会特别标出。先保留补丁，再试新版：

```bash
git stash push -u
marglot upgrade
git stash list
```

重启后测试 PDF。仍需补丁时核对暂存记录，再用 `git stash pop` 恢复，冲突需手动解决。确定要放弃修改时才执行升级提示中的 `git restore` 命令，它也会撤销所列文件的暂存内容。`--yes` 不会替你清理文件或暂存。

### 提示没有上游、分离 HEAD 或不能快进怎么办？

用 `git branch -vv` 和 `git status` 核对分支。切回原来跟踪上游的分支，或给当前分支设置正确的跟踪关系。历史已分叉时先核对双方提交，手动处理后再升级。

### 改了 .tex 或 paper-review.toml，怎么在原处看结果？

在阅读窗口的「⋯」菜单里选「重新载入」。整批改完并检查通过后，可运行 `python -m marglot sync-reader --paper <论文>` 自动更新该论文的阅读窗口。也可以打开「文档管理」，在对应文档旁点「重新解析」。要同时更新 PDF，点「编译并解析」。这个按钮需要启用 `builds`，并为文档配置 `build`。切换论文或文档后，地址栏会跟着更新，刷新仍会打开当前稿件。

### 保存源码后要手动编译吗？

`default` 已开启 `block-edit` 和 `builds`。点击页面栏齿轮 → **插件** 就能开关。先保存正在编辑的内容，再核对依赖和权限提示。切换后页面自动刷新，无需重启服务。也可用 `marglot plugins list`、`marglot plugins enable NAME` 和 `marglot plugins disable NAME`。网页和命令行共用[逐项覆盖](./configuration#plugins)，不改主配置。

在段落上按 `s` 或点「源码」，修改后按 `Ctrl+S`（Mac 上按 `⌘S`）。配置好编译命令后，[按块编辑](./block-edit)默认在后台自动重编 PDF，打开的 PDF 窗口会随之更新。只改了一种语言就只编这一侧，改共享文件会两侧都编。

### 为什么 PDF 菜单里缺一份文档？

先用 `marglot doctor` 检查。若 PDF 和主文件放在一起，在[文档清单](./manuscript#doc-list)中找到对应的 `[[docs]]`，设 `build_dir = "."`，并核对编译命令的 `-outdir`，然后重新载入。PDF 窗口只查配置的目录。

### 修订标记和算法还要手配吗？

`\hl` 已显示为高亮，`\sout`、`\st` 显示为删除线，`\ul`、`\uline` 显示为下划线。`algorithm` 和 `algorithm*` 会显示带编号的算法标题。自定义宏或环境仍可用 [`[render]` 规则](./render-rules#config)。如果以前把 `hl` 加进了 `wrap`，请先移除这一项再重新载入，手写规则优先于内置样式。

## 下一步

- [稿件组织](./manuscript)：语言目录、段落编号与文档清单。
- [一轮审阅](./workflow)：从批注到回复的完整流程。
- [插件总览](../plugins/)：哪些功能默认开启，怎么开关。
