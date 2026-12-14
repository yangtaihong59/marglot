# 渲染调校：先调好，再给用户看

先用 `list` 定位，再用 `rebuild --paper P --doc D --json` 看异常数。按 cache.stats 路径查 render.zh 或 render.en。审计脚本逐文档读取统计文件。插件字段和编译详情见 `cache.report`。

Marglot 是面向约定的 LaTeX 渲染器，不认识的宏、没编译出的标签、解析失败的表格都会悄悄降级显示。**接入新论文或大改稿件之后，交给用户看之前，必须先跑完下面的闭环**，让用户看到的是调好的页面，而不是由他发现“这里有个宏没认出来”。

## 四层规则（`docs/guide/render-rules.md`）

对每个不认识的名字，渲染器按层处理，前一层优先：

1. **`[render]`**：论文 `paper-review.toml` 里按名字指定，优先于第 2、3 层；
2. **内置**包括修订标记（`\hl`、`\sout`、`\st`、`\ul`、`\uline`）、算法浮动体（`algorithm`、`algorithm*`）和书籍类结构（`\chapter`、`\frontmatter`、目录索引等）。若高亮只显示文字，先检查旧的 `wrap` 规则是否覆盖了 `hl`。
3. **模板自动归类**：读论文目录内、被 `\documentclass/\usepackage` 引用的 `.cls/.sty/.cfg`，按定义体归类（只存元数据 → 封面键值；只用认识的命令 → 展开；版式命令 → 忽略或只留最后一个参数；开始代码里有 `\chapter*` 之类 → 标题环境；其余环境 → 透明包装）。导言区自己的 `\newcommand/\newenvironment` 照定义展开；
4. **兜底**：只显示文字，加一个可点的淡色标记，并计入未识别统计。

所以要点是两件：**模板文件在不在论文目录里**（不在，第 3 层无从发生）；在了仍认不出的，才写 `[render]`。

## 闭环

1. **编译与解析**。先用 `doctor` 核对编译配置。`builds` 默认启用，确认有 `build` 并核对命令后运行 `python -m marglot rebuild --paper P --compile`。若由外部工具编译，去掉 `--compile`。加 `--all` 可含补充材料。出现虚线编号时核对 `.aux` 中的标签和 `build_dir` 与 `-outdir` 是否一致。
2. **列清单**：

   ```bash
   python3 <本 skill>/scripts/render_audit.py audit --paper P [--compile] [--repo R] [--state-dir D] [--config C] [--json]
   ```

   按文档、语言列出每个未识别的宏/环境：出现次数、首个出现位置（相对论文目录的文件:行与上下文）、在导言或论文目录的 `.tex/.cls/.sty` 里能否找到定义（及片段）、建议的 `[render]` 归类；还列未解析引用 / 引文、虚线编号数、编号不一致数、降级表格数，以及**缺模板文件**（主文件 `\documentclass` 引用了、论文目录里没有）。用了别的 `--config` 时同时给 `--repo`。
3. **缺模板先补**：提示缺 `xxx.cls/.sty` 时，让用户（或从投稿模板包）把文件放进论文目录，再 `rebuild`；多数未识别项会随之被自动归类，不要先去逐个写规则。
4. **逐个判断**（建议只是建议）：读它在稿件里的用法和定义，再选：

   | 方式 | 适用 |
   |---|---|
   | `wrap` | 环境或宏只是包一层版式，内容要显示（如 `Main`、自定义的 `callout`） |
   | `text` | 宏显示最后一个参数的文字（如 `\advisor{…}`、`\fancybox{文字}`） |
   | `drop` | 整个宏连参数或环境连内容都不要（`\printindex`、封面声明、`\sparkle` 这类装饰） |
   | `box` | 想在页面上以带标签的框显示（审阅意见框、结果摘要框） |
   | `heading` | 环境/宏实质是章节标题（致谢、作者简介），可写成 `[render.heading]` 子表指定标题与层级 |
   | `expand` | 无参或简单宏，按给定 LaTeX 展开：`[render.expand]` 里写 `名字 = "展开文字"`（可用 `#1…#9`） |

   表格降级为源码：看表体用了什么不认识的宏，给那个宏指定方式；仍不行就简化表体。
5. **写 `[render]`**，三种途径任选，**保留已有内容**：
   - `python3 <本 skill>/scripts/render_audit.py apply --paper P 名字=wrap 名字2=drop …`（调用 Marglot 的写入函数：只改涉及的行，文件其余内容与注释不变；不支持 `expand`）；
   - 页面上点淡色标记选处理方式，或 `POST /api/papers/<论文>/render-rules`，请求体 `{"name": "Main", "kind": "wrap"}`；
   - 直接编辑 `paper-review.toml`（名字不带反斜杠，同时作用于同名的宏与环境；`heading` 只能二选一：`[render]` 里的数组或 `[render.heading]` 子表）：

     ```toml
     [render]
     wrap = ["Main"]
     drop = ["printindex"]
     text = ["advisor"]
     box  = ["Resume"]
     heading = ["Acknowledgement"]
     chapter_format = "第{cn}章"          # 书籍类稿件识别不出章号格式时

     [render.expand]
     demoUniversity = "示例大学"
     cn = "\\textsc{#1}"
     ```
6. **重来**：`rebuild --compile` 后再 `audit`，直到未识别数为 0、未解析引用/引文为 0、无虚线编号、无降级表格。**剩余项逐条写明理由**（例如“`\codeurl` 是占位宏，显示文字即可，保留兜底标记”），不要含糊放过。
7. **交付时向用户报告**：各文档各语言的未识别数（应为 0）、写入的 `[render]` 条目（原样贴出 toml 片段）、剩余项及理由。

## 其他检查项

| 现象 | 含义 | 处理 |
|---|---|---|
| 未解析引用 `\ref` | 标签在 `.aux` 与源码里都找不到 | 标签写错或没编译；先 `--compile` |
| 未解析引文 `\cite` | `.bbl` 里没有这条文献 | 查 `.bib`，重新编译（`latexmk` 会跑 bibtex/biber） |
| 虚线编号 / “按源码推算的标签” | `.aux` 缺该标签，编号是推算的，可能与 PDF 不一致 | 重新编译，确认对应语言 `build_dir` 下 `.aux` 是新的 |
| 编号与源码不一致 | `.aux` 的编号与推算不同 | `.aux` 过期或编译出错，重新编译；仍不同以 `.aux`（PDF）为准并查源码 |
| `unmarked`（未编号文字） | 有文字没有 `%%¶` | 新稿用 `onboard.md` 的 number；零星几段手写编号行（id 唯一、定下后不改） |
| 同步检查“不可用” | 已指定的脚本不存在或执行失败 | 核对工具路径。单语稿跳过检查，双语稿未配置路径时自动使用随包脚本 |

`cache.stats` 指向的文件中，`render.<语言>` 有明细：`unknown_macro_names`、`unknown_envs`（名字:次数）、`unresolved_refs`、`unresolved_cites`、`refs_from_source`、`ref_mismatch`、`table_fallbacks`。页面阅读窗口顶部的“解析问题”点“定位”会依次跳到这些位置。

## 习惯

- 改完稿或改完规则都要 `rebuild --compile` + `audit`，别等用户截图。
- 模板里的宏多（学位论文）：优先把模板文件留在论文目录；`[render]` 只补自动归类漏掉的。
