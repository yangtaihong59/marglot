# 稿件组织

旧用户请先看[多语言迁移指南](./migration.md)。新论文可以从任意语言开始。下面用西班牙语和英语举例。

## 目录结构

```text
my-paper/
├── paper-review.toml
└── manuscript/
    ├── langs/
    │   ├── es/main.tex
    │   ├── es/sections/intro.tex
    │   ├── en/main.tex
    │   └── en/sections/intro.tex
    ├── shared/
    └── SYNC.json
```

每种语言在自己的目录里编译。共用的宏、图表和数据放在 `shared/`，在编译配置里把稿件根目录加入搜索路径。`SYNC.json` 由同步工具维护，首次对齐前可以没有。

## 文档清单 `paper-review.toml` {#doc-list}

```toml
langs = ["es", "en"]

[[docs]]
id = "main"
name = "正文"
kind = "manuscript"
root = "manuscript"
main = "main.tex"
sync = true
build_dir = "build"
build = { default = "latexmk main.tex" }
```

`langs` 写在第一个表之前，顺序决定展示顺序，各语言都可以先改。`main` 指向各自的 `langs/<语言>/` 下同名文件。主文件路径不同，可以把 `main` 换成 `files = { es = "texto.tex", en = "english/main.tex" }`，路径相对 `root`。单语论文可以写 `langs = ["es"]` 和 `files = { es = "main.tex" }`，保留原目录。

正文、补充材料和回复信各用一个 `[[docs]]`。文档 ID 关联批注，定下后不要改。编译命令可选，在对应主文件所在目录执行。无需参与同步的文档写 `sync = false`。

每份文档可以用 `icon` 指定图标，如 `icon = "chart"`。可用的内置名称为 `doc`、`supplement`、`cover-letter`、`response`、`attachment`、`chart`、`toc`、`notes`、`briefs`、`docs`、`pdf`、`video`、`image`、`skeleton`、`evidence`、`style`、`search`、`history`、`settings`、`help`、`sdk-demo`、`plugin`。

省略 `icon` 或名称无效时，补充材料、投稿信、审稿回复和附件沿用各自类型的图标，其余文档用 `doc`。仅支持内置名称，不加载图片路径、网址或自定义 SVG。

## 段落编号 `%%¶` {#paragraph-ids}

在两份引言里分别写入同一个段号。

```tex
%%¶ intro-01
Medimos la distancia cada segundo.
```

```tex
%%¶ intro-01
We measure the distance every second.
```

每个编号独占一行，作用到下个编号或文件末尾。移动段落时保留编号，删除后不复用。新增语言时沿用已有编号，在 `langs` 里加入语言代码，并为该语言填写术语表列。

## 逐段同步

默认启用 `lang-sync` 和网页徽标 `sync-badges`。先用 `marglot sync status --paper my-paper` 找出缺段、未对齐或分歧的段落。逐段确认语义、数字、公式和引用，再执行 `marglot sync align --paper my-paper intro-01`。最后用 `marglot sync check --paper my-paper` 检查。工具只记录对齐状态，译文由作者核对。更多命令见[下一轮改稿](./migration.md)。

## 图表位置 {#floats}

为了 PDF 版面，LaTeX 源码里的浮动体常常放得比引用它的段落早。页面默认按段落的逻辑位置排图表（LaTeX 与 PDF 不受影响），规则按优先级：

1. 编号行写 `%%¶ fig-03 after=meth-15`，显式放在某段之后；`after=source` 固定在源码位置。
2. 段号前缀错位的图表（比如 `meth-03` 夹在 `intro-02` 与 `intro-10` 之间），移到第一个同前缀且引用它的段落之后。
3. 图表在源码中先于第一次 `\ref` 它的段落，移到那段之后。
4. 其余不动。

被移动的图表上方会注明它在 PDF 里的位置和移动依据。页面的“设置 → 常规 → 文档显示 → 图表位置”可以切回 LaTeX 源码顺序；在配置里写 `floats = "source"` 可以整体关掉（见[配置](./configuration)）。

## 渲染范围

Marglot 是面向这套约定的 LaTeX 渲染器，不追求支持全部宏：

- 数学式用本地 KaTeX 排版；`\citep` / `\citet` 显示为 [n]，悬停显示文献条目；`\ref` / `\eqref` 显示构建产物中的真实编号。
- 表格从 tabular / booktabs 转成 HTML，包括 `\multicolumn`、`\multirow`、`\cmidrule`；解析失败时折叠显示 LaTeX 源码。
- 书籍类结构（`\chapter`、`\part`、`\frontmatter` 等）内置；不认识的宏与环境先按论文 `paper-review.toml` 的 `[render]`、再按论文目录内模板（`.cls` / `.sty`）的定义自动归类，仍不认识的只显示文字，加一个可点的淡色标记（点开可指定处理方式），并计入解析统计。见[渲染规则](./render-rules)。
