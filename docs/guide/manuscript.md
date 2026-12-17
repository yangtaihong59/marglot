# 稿件组织

Marglot 不是通用的 LaTeX 阅读器。它假定稿件按一套简单约定组织：中文是主稿，英文逐段跟随，两边靠稳定的段落编号对齐。照这个约定写好的稿件，放进 Git 仓库即可使用。

## 目录结构

一篇论文占仓库里的一个目录，稿件放在其下的稿件目录（例如 `manuscript/`）：

```text
my-paper/
├── paper-review.toml        # 可选：文档清单，见下文
├── manuscript/
│   ├── main.tex             # 英文稿
│   ├── sections/*.tex       # 英文各节，经 \input 引入
│   ├── zh/
│   │   ├── main.tex         # 中文主稿
│   │   └── sections/*.tex
│   ├── shared/              # 两种语言共用的宏、表体
│   ├── figures/             # 插图（PDF 图由浏览器直接渲染）
│   └── build/               # 编译产物：.aux、.bbl、.pdf
└── paper-session/           # Marglot 的批注库与缓存，不要提交（加入 .gitignore）
```

- **`zh/` 是唯一的源头。** 先改中文，再同步英文；英文稿和中文稿逐段对应。
- **`shared/`** 放两边共用的内容：宏定义、表格的数字表体等，避免同一个数字在两种语言里各写一遍。
- Marglot 按 `main.tex` 的 `\input` 顺序读取全文，读取各自语言的 `.aux` 与 `.bbl`，使引用编号、`\ref` 编号与 PDF 一致。

## 段落编号 `%%¶` {#paragraph-ids}

每个段落（以及标题、图、表）前面有一行编号注释，两种语言用同一个编号：

```latex
%%¶ intro-01
双语稿件通常先用一种语言写成，再逐段翻译……

%%¶ intro-02
本文的贡献有三点。
```

```latex
%%¶ intro-01 zh=3f9a1c2e
Bilingual manuscripts are usually written in one language first and then translated paragraph by paragraph …
```

- 编号形如 `<前缀>-<数字>`，前缀通常是所在节的缩写。编号**定下后不要改、不要重用**：批注、已读标记和对比都挂在编号上。
- 英文编号行的 `zh=<指纹>` 记下这段英文是对照哪一版中文翻的。中文改了而指纹没更新，页面就标“英文待同步”。指纹由同步脚本计算，不要手工批量改，以免绕过逐段核对。
- 编号行还可以带 `key=value` 元数据，例如 `after=meth-15` 指定图表在页面上放在哪段之后（见下文“图表位置”）。元数据不计入指纹。
- 单语文档只显示已有的语言，不显示同步徽标。双栏视图里连续的单侧段落会折叠成一行。

### 同步英文

中英同步用随包分发的脚本 `marglot/ext/zh_en_sync/zh_en_sync.py`（只依赖 Python 标准库）。一轮常用的几步：

```bash
SYNC="python marglot/ext/zh_en_sync/zh_en_sync.py"
$SYNC changes --root <稿件目录> --since <同步点> --output sync-changes  # 列出中文的新增、改动、删除与调序
# …… 逐段翻译并人工核对译义、数学式与引用，更新英文编号行的 zh= 指纹 ……
$SYNC check   --root <稿件目录> --json                                 # 退出码 0 通过，1 有告警，2 运行错误
$SYNC report  --root <稿件目录> --zh-pdf <中文PDF> --en-pdf <英文PDF>   # 生成对照报告
$SYNC mark-synced --root <稿件目录>                                     # 无告警后建快照与 zh-en-sync/* 标签
```

`check` 检查数字与引用集合、术语和指纹漂移，但不能替代人工核对译文。`mark-synced` 会写 Git 对象和标签，但不会 push。页面上的同步徽标由 `sync-badges` 插件显示，数据来自 `zh-en-sync` 插件调用 `check --json`。这两个插件默认开启。双语稿自动使用随包脚本。若指定自定义路径，优先读取 `[plugins.zh-en-sync] tool`，再读取论文或 `[defaults]` 的 `sync_tool`。单语稿和明确指定 `sync = false` 的文档不运行检查，也不显示徽标。

## 文档清单 `paper-review.toml` {#doc-list}

一篇论文可以有多份 LaTeX 文档：正文、补充材料、cover letter、审稿回复、附件。在论文目录下写 `paper-review.toml` 声明它们：

```toml
[[docs]]
id = "main"                 # 批注库按它区分文档，定下后不要改
name = "正文"
kind = "manuscript"         # manuscript / supplement / cover-letter / response / attachment / other
root = "manuscript"         # 相对论文目录
zh = "zh/main.tex"          # 主文件，相对 root；zh / en 可只写一侧
en = "main.tex"
build_dir = "build"         # .aux/.bbl/.pdf 在 <主文件所在目录>/<build_dir>/ 下
build = { zh = "latexmk -xelatex -interaction=nonstopmode -synctex=1 -outdir=build main.tex", en = "latexmk -pdf -interaction=nonstopmode -synctex=1 -outdir=build main.tex" }
sync = true                 # 参与中英同步检查（只对两种语言都有的文档有效）
page_limit = 12             # 可选：页数上限

[[docs]]
id = "response"
name = "审稿回复"
kind = "response"
root = "letters"
en = "response.tex"
build_dir = "."             # 回复稿的 PDF 与 response.tex 放在一起
build = { en = "latexmk -pdf -interaction=nonstopmode -synctex=1 -outdir=. response.tex" }
```

要在加号菜单里给某一份文档换图标，在它的 `[[docs]]` 下加一行 `icon = "chart"`。例如，下面这份附件会显示柱状图。修改后刷新网页即可，文档类型和批注归属保持不变。

```toml
[[docs]]
id = "charts"
name = "实验图表"
kind = "attachment"
icon = "chart"
root = "manuscript"
en = "charts.tex"
```

可用的内置名称为 `doc`、`supplement`、`cover-letter`、`response`、`attachment`、`chart`、`toc`、`notes`、`briefs`、`docs`、`pdf`、`video`、`image`、`skeleton`、`evidence`、`style`、`search`、`history`、`settings`、`help`、`sdk-demo`、`plugin`。

省略 `icon` 或名称无效时，补充材料、投稿信、审稿回复和附件沿用各自类型的图标，其余文档用 `doc`。仅支持内置名称，不加载图片路径、网址或自定义 SVG。

不想手写时，用 `init-docs` 生成：

```bash
python -m marglot init-docs --paper my-paper            # 打印推测出的清单
python -m marglot init-docs --paper my-paper --write    # 写入 paper-review.toml
```

`init-docs` 会逐份检查主文件旁和 `build/` 下的同名 PDF。双语文档共用一个 `build_dir`，优先选包含更多语言版本 PDF 的目录，数量相同时优先选配有同名 `.synctex.gz` 的目录。若仍相同或尚未编译，沿用原目录（默认 `build`）。中英文产物分散在两种位置时，核对生成的目录后把两侧都编到各自主文件下的相同相对位置。

每种语言单独选引擎。主文件导言区直接使用 `ctex` 文档类或宏包、`xeCJK`、`fontspec` 时生成 `latexmk -xelatex`，其余生成 `latexmk -pdf`。命令包含 `-interaction=nonstopmode`、`-synctex=1` 和与 `build_dir` 一致的 `-outdir`。模板间接加载宏包时请核对引擎。已有的编译命令会保留。

用 `marglot doctor` 检查 PDF 位置、编译命令和插件是否匹配，`--json` 结果中的 `hints` 列出修改建议。生成清单和检查配置都不会编译。`builds` 默认启用，写入清单前请核对命令。没有 `build` 时不会编译。需要编译时见[常见问题](./quick-start#faq)。

**没有声明文件时**，Marglot 会自动猜：稿件目录里的 `main.tex`、`supplementary.tex`（中文版在 `zh/` 下同名），以及论文目录里文件名含 cover、response、rebuttal、reply、letter、appendix、attach，且含 `\begin{document}` 的 `.tex`（中文版放在同级 `zh/`，或文件名带 `_zh` / `-zh`）。`archive/`、`materials/`、`video/` 等目录不会被搜索。猜出来的清单在“文档管理 → 文档与构建”里标“自动识别”；声明文件有错时也会退回猜测，并显示原因。

每份文档都有独立的批注、已读、对比基准与页数。批注的**轮次按论文计**：一次提交覆盖这篇论文的全部文档。

## 图表位置 {#floats}

为了 PDF 版面，LaTeX 源码里的浮动体常常放得比引用它的段落早。页面默认按段落的逻辑位置排图表（LaTeX 与 PDF 不受影响），规则按优先级：

1. 中文编号行写 `%%¶ fig-03 after=meth-15`，显式放在某段之后；`after=source` 固定在源码位置。
2. 段号前缀错位的图表（比如 `meth-03` 夹在 `intro-02` 与 `intro-10` 之间），移到第一个同前缀且引用它的段落之后。
3. 图表在源码中先于第一次 `\ref` 它的段落，移到那段之后。
4. 其余不动。

被移动的图表上方会注明它在 PDF 里的位置和移动依据。页面的“设置 → 常规 → 文档显示 → 图表位置”可以切回 LaTeX 源码顺序；在配置里写 `floats = "source"` 可以整体关掉（见[配置](./configuration)）。

## 渲染范围

Marglot 是面向这套约定的 LaTeX 渲染器，不追求支持全部宏：

- 数学式用本地 KaTeX 排版；`\citep` / `\citet` 显示为 [n]，悬停显示文献条目；`\ref` / `\eqref` 显示构建产物中的真实编号。
- 表格从 tabular / booktabs 转成 HTML，包括 `\multicolumn`、`\multirow`、`\cmidrule`；解析失败时折叠显示 LaTeX 源码。
- 书籍类结构（`\chapter`、`\part`、`\frontmatter` 等）内置；不认识的宏与环境先按论文 `paper-review.toml` 的 `[render]`、再按论文目录内模板（`.cls` / `.sty`）的定义自动归类，仍不认识的只显示文字，加一个可点的淡色标记（点开可指定处理方式），并计入解析统计。见[渲染规则](./render-rules)。
