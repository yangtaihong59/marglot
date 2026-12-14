# 渲染规则 {#render-rules}

Marglot 分四层处理 LaTeX 的宏和环境。论文中的手写规则优先，未指定的名字会使用内置规则或模板定义。

| 层 | 来源 | 作用 |
|----|------|------|
| 1. 内置 | 渲染器 | 常用命令按语义显示；书籍类结构（`\chapter`、`\part`、`\frontmatter`……）与目录、索引等生成型命令也在内 |
| 2. 用户指定 | 论文 `paper-review.toml` 的 `[render]` | 按名字指定处理方式，优先于第 1、3 层 |
| 3. 自动归类 | 论文目录内的 `.cls` / `.sty` | 读模板里的定义，按定义体归类，不展开版式代码 |
| 4. 兜底 | 渲染器 | 只显示文字，加一个可点的淡色标记 |

稿件导言区里自己写的 `\newcommand` / `\newenvironment` 照旧按定义展开，排在第 1 层之后、第 3 层之前。

## 内置修订标记与算法

- `\hl{新文字}` 高亮，`\st` 和 `\sout` 加删除线，`\ul` 和 `\uline` 加下划线。`\textcolor{red}{文字}` 使用可识别的颜色，`\colorbox` 用底色标出内容。
- `\MakeLowercase` 和 `\MakeUppercase` 在页面上转换大小写。`\romannumeral 14` 显示为 `xiv`。正文忽略 `\expandafter`、`\hrulefill` 指令，保留后续内容。
- `algorithm`、`algorithm*` 按浮动体显示。`\caption` 产生算法标题，算法和插图分别编号。若以往用 `box` 包住算法，移除该规则即可使用内置样式。

## 第 1 层：书籍类结构 {#book}

- `\chapter`、`\chapter*` 是最高一级标题（有 `\part` 时在其下），进目录；节号随之变为“章.节”（`1.1`、`1.2.1`），公式、图、表按章编号并在换章时归零。没有 `\chapter` 的文章类稿件，节号与以前完全相同。
- 章号的显示格式按模板定：导言区或论文目录内类文件里含章号的 `\chaptername`（如 demo-thesis 的 `第\CJKnumber{\thechapter}章`，`\chinese{chapter}`、`\zhnumber` 同样识别），其次 ctex 的 `\CTEXsetup[name={第,章},…]{chapter}` / `\ctexset{chapter={name=…,number=…}}`，`ctexbook` 未设置时为“第一章”。识别不出时可在 `[render]` 写 `chapter_format = "第{cn}章"`（`{n}` 为数字、`{cn}` 为中文数字），它优先于自动识别。只改标题与目录里的章号，节号仍是 `1.1`，引用章仍显示数字。
- `\frontmatter`、`\mainmatter`、`\backmatter`、`\appendix` 与 `\tableofcontents`、`\listoffigures`、`\listoftables`、`\printindex`、`\makeindex`、`\maketitle` 不产生正文，静默忽略。
- 独占一行、不在图表环境里的 `\input`（如 `\input{frontmatter/abstract_cn}`）与章节文件一样按文件遍历，其中的段落各自成块。

## 第 2 层：`[render]` {#config}

写在论文目录的 `paper-review.toml` 里（与 `[[docs]]` 同一个文件）。名字不带反斜杠，同时作用于同名的宏与环境：

```toml
[render]
wrap = ["Main"]                 # 透明包装：只显示内容（宏：全部参数的文字）
drop = ["printindex", "demodeclare"]   # 忽略：宏连同参数、环境连同内容
text = ["advisor"]              # 只留文字：宏显示最后一个参数；环境同 wrap
box  = ["Resume"]               # 带标签的框
heading = ["Acknowledgement"]   # 当作标题（标题取环境参数或模板定义里的标题，层级沿用定义，否则 section）

# heading 也可写成子表，给出标题与层级（part / chapter / section / subsection / subsubsection）：
# [render.heading]
# Acknowledgement = { title = "致谢", level = "chapter" }
# Resume = "作者简介"            # 只给标题

[render.expand]                 # 按给定 LaTeX 展开（可用 #1…#9）
demoUniversity = "示例大学"
cn = "\\textsc{#1}"
```

`heading` 只能二选一：写成 `[render]` 里的数组，或写成 `[render.heading]` 子表。另有 `chapter_format`（见上节）。

改动 `[render]` 后刷新即生效（服务按文件时间重新解析）；`python -m marglot rebuild` 也会读它。稿件与模板文件同样如此：服务记下每次解析实际读过的全部文件（`\input` 到任意子目录的章节、类文件、`.cfg`），其中任何一个改动后刷新即重新解析。

### 在页面上指定 {#menu}

兜底显示的淡色标记可以点：弹出的菜单列出“透明包装 / 当作标题 / 忽略 / 只保留文字 / 带标签的框”，选好后服务把名字写进这篇论文 `paper-review.toml` 的 `[render]`（只改动涉及的行：单行数组改写那一行，多行数组只增删相应元素所在的行，保留其余元素的缩进与行尾注释；文件其余内容与注释不变；没有 `[render]` 时追加在文件末尾），再重新解析这篇论文的全部文档。写入走与其他写操作相同的保护（须带 `X-Paper-Review` 请求头，只写论文目录内的 `paper-review.toml`）。接口为 `POST /api/papers/<论文>/render-rules`，请求体 `{"name": "Main", "kind": "wrap"}`。

## 第 3 层：自动归类 {#auto}

渲染器读取被 `\documentclass` / `\usepackage`（及模板里的 `\LoadClass`、`\RequirePackage`、`\input`、`\InputIfFileExists`）引用、并且**实际存在于论文目录内**的 `.cls`、`.sty`、`.cfg` 等文件，解析其中的 `\newcommand`、`\def`、`\newenvironment`，按定义体归类。

解析定义之前先按 `\documentclass` 的实际选项取条件分支：`\newif\ifX` 的初值与紧随的 `\Xtrue` / `\Xfalse`，加上所选选项的 `\DeclareOption` 代码（在 `\ProcessOptions` 处按声明顺序执行），得出各开关的值；`\ifX…\else…\fi` 只留实际取的分支，`\ifdefstring{\X}{…}{…}{…}` 在 `\X` 的值由选项或顶层 `\def` 给出时同样取分支。值未知的条件原样保留。这样 `\documentclass[doctor]{demo-thesis}` 用博士分支的封面标签，不会被写在后面的本科分支覆盖。

| 定义体 | 归类 | 例（demo-thesis） |
|--------|------|------|
| 宏只把参数存进 `\@xxx` 内部宏或置开关 | 封面元数据：显示为一行键值，键名取 `\<名>pre` 标签，没有时取所存内部宏的标签（`\degree` 存进 `\@appdegree` → `\appdegreepre`），都没有时用宏名 | `\advisor`、`\studentid`、`\degree` |
| 宏只用渲染器认识的命令 | 照常展开 | `\universityname` → 示例大学 |
| 不带参数、含版式命令 | 忽略 | `\song`、`\xiaosihao` |
| 带参数、含版式命令 | 只显示最后一个参数的文字 | |
| 环境的开始代码里有 `\chapter*{…}` 等标题命令 | 该级标题 + 透明包装；标题取环境参数、默认值或对应 `\@xxxtitle` 的定义 | `Acknowledgement` → 致　谢 |
| 其余环境（开始、结束代码里没有别的环境） | 透明包装 | `Main` |

模板把内置命令重定义成多参数时（如 `\title{中文}{中文副}{英文}{英文副}`、`\author{中}{英}`），多出的参数作为副标题显示；模板给摘要环境加了关键词参数（`\begin{abstract}{关键词}`）时，关键词显示在摘要末尾。当作标题的环境，标题之外的必选参数也照此显示在该节末尾；结束代码里以 `\item[标签] \@内部宏` 显示它的，用这个标签（如 demo-thesis `englishabstract` 的英文关键词显示为“Keywords …”）。

## 第 4 层：兜底 {#fallback}

仍不认识的宏只显示最后一个有文字的参数（没有参数时什么文字也不显示），后面跟一个淡色小标记，悬停显示宏名；不认识的环境透明包装，只在环境开头那一块显示一个小标签。不再显示 LaTeX 源码。

未识别的名字仍计入解析统计（`rebuild` 输出与阅读窗口顶部的“解析问题”提示），点“定位”依次跳到这些标记，便于发现后在 `[render]` 里指定。

## 示例：使用虚构模板的博士论文

demo-thesis 模板把正文包在 `\begin{Main} … \end{Main}` 里，用 `\advisor{…}{…}{…}{…}` 等宏登记封面信息，致谢、作者简介是带标题的环境。把模板文件（`demo-thesis.cls`、`demo-thesis-utf8.cfg`）留在论文目录里，不写任何 `[render]` 就能得到：

- 各章标题与目录显示为“第一章 绪论”，节号 `1.1`、`2.3`，公式 `(2.1)`；
- 正文段落不再带 `\begin{Main}`；
- 封面信息显示为“学号 000123”“申请学位类别 工学博士”“一级学科名称 材料科学”……一行键值（按博士分支的标签）；
- 致谢、作者攻读学位期间的研究成果、英文摘要、缩略语表各有标题，英文摘要末尾显示英文关键词。

想换个显示方式时再写 `[render]`，例如把封面信息整段隐藏（多行数组同样可由页面菜单增删）：

```toml
[render]
drop = ["categorynumber", "UDC", "secretlevel", "studentid", "advisor", "degree", "major", "submajor",
        "defenddate", "authorizedate", "committeechair", "department", "duration", "address"]
```
