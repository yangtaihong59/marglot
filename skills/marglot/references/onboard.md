# 把写了一半的旧论文接入 Marglot

接入前先用 `doctor`，有缺项再查 `doctor --json`。按 snapshot → number → verify 完成后，用 `list` 核对文档，预览 `init-docs --paper P`，确认后再写。

场景：一篇已经写了一半、可能是别人的论文（单语或中英双语），可能不在 git 里，也可能不在 papers 仓库里。

**第一原则：绝不丢、不改原稿。** 流程是“存原稿 → 只插入编号行 → 逐字节核对”，每一步都有检查点；任何一步失败都能用 tag 或 tar.gz 恢复。脚本只用 Python 标准库与 git，不改写历史、不 force、不 reset、不删除文件。

脚本：`skills/marglot/scripts/onboard_paper.py`（下称 `onboard`，用 `python3 <路径>/onboard_paper.py` 运行）。`<论文>` 是论文目录。

## 流程

### 0. 体检（只读）

```bash
onboard inspect <论文> [--json]
```

输出：含 `\begin{document}` 的主文件、沿 `\input/\include` 的文件树、每个文件的中文字符占比、已有 `%%¶` 编号数、可编号块数、git 状态，以及与 Marglot 约定（`docs/guide/manuscript.md`）的差距。检查点：

- 主文件找对了吗？中英是否配成一份文档（`zh/main.tex` 与上一级 `main.tex`）？
- 语言放反了（zh 一侧中文占比很低）要先改布局。
- 差距里提到的 git、`paper-review.toml`、`.aux` 在后面步骤处理。

### 1. 布局（需要时才做，手工）

Marglot 的约定布局：

```text
<论文>/
├── paper-review.toml            # 文档清单（步骤 5 生成）
└── manuscript/                  # 稿件目录；名字任意（自动发现只认 manuscript/、manuscript-ieee/）
    ├── main.tex  sections/*.tex # 英文稿（有英文时）
    ├── zh/main.tex  zh/sections/*.tex   # 中文主稿：源头，英文逐段跟随
    ├── shared/  figures/  build/
```

何时需要挪文件：

- **已经单语、主文件名任意**：不用挪。`paper-review.toml` 的 `zh = "…"` 或 `en = "…"` 可指向任意相对路径（只写一侧即单语）。各章节放在 `sections/` 下最省事（Marglot 把 `sections/`、`supp/` 下的文件和含 `%%¶` 或章节命令的文件当作正文）。
- **已经双语但中文稿不在 `zh/` 下，或两份稿件目录结构不一致**：把中文稿挪到英文主文件同级的 `zh/`，目录结构镜像（`zh/sections/x.tex` 对应 `sections/x.tex`）；脚本只在对应文件路径一致时给中英配对编号。

脚本不自动挪文件。**挪完以后必须在挪动之后再 snapshot 一次**：先 `git mv`（或普通移动）、提交，再 snapshot，这样 tag 记录的是最终布局的原稿。挪动本身是改动，不要与编号放在同一步。

文件不是 UTF-8（如 GBK）：先转码并单独提交，脚本遇到非 UTF-8 文件会拒绝。

### 2. snapshot：存原稿（先于一切改动）

```bash
onboard snapshot <论文> [--backup-dir <备份目录>]
```

- **已在 git 仓库内**：本目录有未提交改动就只 add 本目录并提交为“接入前原稿快照”（暂存区里别处的改动不进这个提交），没有改动就用 HEAD；然后打带注释 tag `marglot-onboard/<目录名>/original`。tag 已存在则报错退出，绝不覆盖。
- **不在 git 仓库内**：`--backup-dir` 必填（不给就拒绝执行；不能在论文目录内）。先把整个目录打成 `<目录名>-<时间>.tar.gz` 并写 `.sha256`，再在论文目录 `git init`、写最小 `.gitignore`（只忽略 LaTeX 中间产物、`build/`、`paper-session/`；已有 `.gitignore` 不动）、提交全部文件、打同名 tag。
- 输出 JSON：tag、提交、备份路径与 sha256、`ignored_files`（被 `.gitignore` 忽略因而**不在 tag 里**的文件；有 `.tex/.bib/.sty/.cls/图片` 就先处理再继续）。
- 检查点：`git -C <论文> show marglot-onboard/<目录名>/original --stat` 看到全部源文件；`sha256sum -c` 备份校验通过。

### 3. number：加编号行（先预演）

```bash
onboard number <论文>            # 预演：只打印计划，不写盘
onboard number <论文> --write    # 写入；写完自动 verify
```

`--write` 要求原稿 tag 已存在。可用 `--main <相对路径>`（可重复）只编指定主文件；默认编论文目录内全部含 `\begin{document}` 的 `.tex`（跳过 `build/archive/materials/figures/video` 等目录）。

**切块规则（与 Marglot 读取一致）**

- 只处理“结构文件”：主文件 `\begin{document}` 之后的正文，以及沿 `\input` 引入的 `sections/`、`supp/` 下的文件、含 `%%¶` 或章节命令的文件、独占一行的 `\input`；`shared/` 与浮动体/表格里的 `\input` 不编。`\begin{document}` 之前、`\end{document}` 之后不插入。
- 空行分段：花括号与环境（含 `figure/table/itemize/verbatim` 等）内部的空行不切；环境内部、`%` 注释、verbatim 内都不插入。
- 一个浮动体（`figure`、`table`、`algorithm` 及 `*` 版本）整体一块。`equation/align/\[…\]` 等 display 数学独立成段时并入上一段，不单独切。
- 章节标题（连同 `\label`）不单独成块，与其后的第一段合并，编号行放在标题前；文件末尾孤立的标题不编。
- 只有注释、`\maketitle`、`\bibliography`、`\newcommand` 之类不可见内容的段不编。`abstract`、`IEEEkeywords` 环境内的段落单独编号（编号行放在 `\begin{…}` 之后）。
- 已有 `%%¶` 的文件整体跳过并报告；已用过的 id 不会重用。

**编号 id**：`<前缀>-<两位数字>`，如 `intro-01`。前缀取所在节：标题含引言/Introduction → `intro`，相关工作/背景 → `rel`，方法 → `meth`，设置 → `setup`，实验 → `exp`，结果 → `res`，分析 → `ana`，讨论 → `disc`，结论 → `conc`，致谢 → `ack`，附录 → `app`，摘要 → `abs`；认不出时取标题里第一个英文词的前 5 个字母，再退到文件名，再退到 `s<序号>`；第一个章节前的标题、作者为 `front`。同一论文内唯一，计数不随语言变化。

**双语配对**：以中文稿为主稿编号；英文稿的对应文件（相对各自语言根的路径相同）只在“块数与块类型序列（有无标题、是否浮动体）完全一致”时复用同一组 id。不一致时该英文文件**不编**并列入报告 `manual_align`，要人工对齐；中文对应文件已有编号而英文没有同样列入 `manual_align`；英文独有的文件自己编号（报告 `en_only`）。不猜。

脚本**只插入新的注释行**，原有任意一行文字不动，换行符（`\n`/`\r\n`）与原文件一致；不写英文的 `zh=` 指纹（那是“英文已按这版中文翻好”的声明，由人确认后用同步脚本 `mark-synced` 写）。

检查点：预演报告里每个文件的 `ids` 范围合理；`manual_align`、`skipped_has_markers` 逐项有人看过；抽查一两个文件 `git diff` 只有 `+%%¶ …` 行。

### 4. verify：证明原文一字未改

```bash
onboard verify <论文>
```

把当前稿件里**本次新增**的 `%%¶` 行去掉后，与 tag 里的内容逐字节比较（所有 tag 里的文件，含非 `.tex`），不一致列出文件并以非零退出，且提示恢复办法。`number --write` 会自动跑一次；之后手工编辑过稿件，再提交前也跑一次。检查点：`"ok": true`。

### 5. 接入：文档清单、编译、重建、自查、提交

```bash
cd /path/to/marglot
python -m marglot init-docs --paper <论文> [--repo <仓库>]          # 预览
python -m marglot init-docs --paper <论文> [--repo <仓库>] --write  # 核对后写入
python -m marglot doctor [--repo <仓库>]                          # 检查 PDF 位置和编译配置
python -m marglot rebuild --paper <论文> [--repo <仓库>] --all      # 核对 build 后可加 --compile
```

`init-docs` 会生成每份文档的 `build_dir` 和分语言的 `build` 命令。核对正文、补充材料和回复稿各自的同名 PDF 在 `build/` 还是主文件旁（`build_dir = "."`）。中英文共用一个相对目录，优先选有更多 PDF 的位置，同数时优先有 SyncTeX 的位置。`-outdir` 应与 `build_dir` 一致。主文件导言区直接加载 `ctex`、`xeCJK`、`fontspec` 时选 `latexmk -xelatex`，其余选 `latexmk -pdf`。若由模板间接加载，请人工核对引擎。已有清单时按 `doctor` 提示逐项修正，保留手写配置。

主配置与论文清单分开。没有 `[plugins]` 时已启用 `default` 的八个可选插件。普通安装可在仓库根用 `marglot init-config` 预览，确认后加 `--write`。只有用户需要最小功能时才加 `--preset minimal`。已有主配置保留原 `enable` 列表，所有命令使用和服务相同的 `--config` 和 `--repo`。

先用 `marglot plugins list` 核对实际集合。网页齿轮 → 插件与命令行共用逐项覆盖，优先于主配置，`doctor --json` 可查位置和内容。调整时请用户核对联动项与权限，保存编辑后再切换。服务原端口生效，页面自动刷新。MCP 只查插件，不修改开关。

首次使用前说明，`block-edit` 的“保存”会写回原 `.tex` 文件。`builds` 只执行 `paper-review.toml` 声明的 `build` 命令，保存源码后默认自动重编。请先确认稿件可信并核对每条命令，不需要编译时从清单中去掉 `build`。

然后：

1. **渲染调校闭环（必做，交给用户看之前）**：照 `render-tuning.md`——`render_audit.py audit` 列出全部未识别宏/环境、未解析引用、虚线编号、降级表格与缺失的模板文件；先把缺的 `.cls/.sty` 放进论文目录，再逐个判断写 `[render]`，重新 rebuild，直到未识别数为 0（或剩余项逐条写明理由）。交付时向用户报告未识别数与写入的 `[render]` 条目。
2. 打开页面看一眼（`serve.md`、`ui.md`）：`ui goto --paper <论文> --para <某个id>`；确认正文、编号、图表显示正常。
3. **单独提交**“接入 Marglot”，与原稿快照提交分开：

   ```bash
   git -C <论文> add paper-review.toml <编号后的文件…>      # 不要 git add -A 带进 build 产物与 paper-session
   git -C <论文> commit -m "接入 Marglot：段落编号与文档清单"
   onboard verify <论文>                                   # 提交后再核对一次
   ```

   `paper-session/` 要在 `.gitignore` 里（不在 git 的论文，snapshot 已写；已在仓库里的论文检查一下）。

### 论文在哪里：让 Marglot 找到它

Marglot 把仓库根目录**下一层**含 `paper-review.toml` 或 `manuscript/main.tex`、`manuscript-ieee/main.tex` 的目录当作论文（自动发现）。

- 论文本来就在指定的论文仓库根目录下：不用额外配置。
- 论文在别处：用 `--repo <论文的父目录>` 让工具读那个目录（所有子命令与 `serve` 都接受，写在子命令之后）；父目录里的其他子目录若也含稿件会一并被发现。
- 要长期登记、或论文不在仓库根的下一层：写自己的 `config.local.toml`（不提交）：

  ```toml
  repo = "/path/to/parent"        # 相对本配置文件或绝对路径
  [[papers]]
  id = "my-paper"                 # 命令行 --paper 与链接 ?paper= 用
  dir = "sub/my-paper"            # 相对 repo
  manuscript = "manuscript"       # 相对论文目录
  title = "我的论文"
  ```

  运行时加 `--config config.local.toml`。批注库默认放在 `<论文>/paper-session/review/`；不想写进论文目录用 `--state-dir`。

## 失败与恢复

所有恢复都以 tag（或 tar.gz）为准，不依赖脚本：

```bash
# 看改了什么
git -C <论文> diff marglot-onboard/<目录名>/original -- .
# 整个目录恢复到原稿（覆盖追踪文件的内容并写入暂存区；新增文件如 paper-review.toml 不动）
git -C <论文> checkout marglot-onboard/<目录名>/original -- .
# 只恢复一个文件
git -C <论文> checkout marglot-onboard/<目录名>/original -- <文件>
# 论文目录整个坏了：从 tar.gz 恢复到新位置，再核对 sha256
(cd <备份目录> && sha256sum -c <备份>.tar.gz.sha256)
mkdir <新位置> && tar -xzf <备份>.tar.gz -C <新位置>
```

- 论文在父仓库里时，`checkout <tag> -- .` 要在论文目录内执行（pathspec 相对当前目录）。
- 回退编号后想重来：恢复原稿，再 `number`（预演）→ `number --write`。tag 不删不改。
- `number --write` 后 verify 失败：说明除编号行外有文字被改，不要提交；按上面恢复，并把 `verify` 输出的文件名告诉维护者。
- 误提交了不想要的接入提交：它是独立提交，`git revert` 它即可，不要 reset。

## 之后

编号行定下后不改、不重用。有英文稿时，让同步代理逐段核对译文，再用同步脚本写 `zh=` 指纹（`docs/guide/manuscript.md` 的“同步英文”）；双语稿默认使用随包脚本，无需改配置。单语稿或 `sync = false` 跳过检查。
