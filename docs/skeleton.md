# 论证骨架（插件 `skeleton`）

论文从作者手写的主旨文件出发，骨架用 YAML 展开全文、节、段、句的论证。作者和 AI 改稿时先读主旨与骨架。作者可在网页应用“骨架”里编辑主旨并查看骨架。

## 文件与位置

- 默认 `<稿件目录>/skeleton.yaml`（即正文中文主稿 `zh/main.tex` 所在文档的根目录，如 `manuscript-ieee/skeleton.yaml`）；`main` 以外的文档加后缀，如 `skeleton-supp.yaml`。
- 文件名可在 `config.toml` 里改：`[plugins.skeleton] file = "skeleton.yaml"`。
- 只对中文主稿写。段落编号取自中文源里的 `%%¶ <id>` 编号行，与 Marglot 网页上的段落编号一致。
- schema：`marglot.skeleton.v1`。

## 主旨文件

开写前，作者在骨架同目录手写一份半页以内的 `story.md`。它决定骨架和正文的主线。写、改、审正文前，先读主旨文件，再对照骨架。对主旨有疑问或建议时，在批注或报告里与作者讨论，由作者修改文件。

Markdown 必填标题是 `## 一句话主旨`，取其下第一段非空文字。模板还提供“写给谁、他们卡在哪”“故事怎么展开”“要回答的问题与预期答案”“不讲什么”“定调用语”。其余小标题可以省略、改名或增补。模板的填写提示放在 HTML 注释里。

用 `skeleton story --paper P [--doc main]` 读全文，缺文件时退出码为 2。作者可以加 `--init` 创建模板，或在网页骨架应用的“主旨”视图点击“新建”。“主旨”与“文本”“导图”“顺读”并列，显示全文；骨架待对齐时标签上有橙点。点击“编辑”后保存会立即刷新。还没有骨架文件时没有视图切换，主旨直接显示在提示上方。

作者改了主旨后，先对照 `story.md` 核对并更新骨架的 `thesis`、`frame`、`questions`，再运行 `skeleton story --paper P --ack`。该命令把当前主旨文件的指纹写到骨架顶层 `story`。文件缺失、未写一句话主旨、指纹待确认和词面差异分别由下表的四个 `story_*` 检查项提示。指纹待确认时，网页也显示“骨架待对齐”。

接口 `GET /api/papers/{pid}/skeleton/story?doc=main` 返回 `text`、`thesis`、`fingerprint`、`acked`，缺文件时 `text` 为 `null`。同路径 `PUT` 接收 `{text}`，保存后返回同样的字段。`POST` 创建模板，文件存在时返回 409。

## 格式

```yaml
schema: marglot.skeleton.v1
doc: main
thesis: 一句话主旨
frame: {F: 瓷砖宽度测量}  # 可选：全文框架或方法，可写 F1、F2 等多个编号
questions:
  Q1: {q: 如何取基准, a: 取三次读数的中位数}
  Q2: {q: 如何复测, a: 沿用室温测宽步骤}
  Q3: 如何保留原始读数     # 只有问题时可写纯字符串
parts: [F, Q1, Q2, Q3]       # 可选：全文分点，由顶层节的 supports 挂上
sections:
- ref: sec:intro            # 节的 \label；没有 label 时为标题文字；第一个节标题之前的段（摘要等）在 ref: front
  title: 引言               # 显示用（extract 写入）
  level: section            # section / subsection / subsubsection（extract 写入；front 为 section）
  summary: true             # 可选：总结性节（摘要/前置、引言、结论）
  summary_questions: [Q1]   # 可选，指定本节需要覆盖的问题，all 选全部
  answers: [Q1]             # 可选：本节服务全文的哪些问题（子节继承）
  question: 这节回答什么    # 只含子节、自身无段落的父节可省略 question / answer
  answer: 一句话结论
  takes: 接过什么           # 可选（承接）
  gives: 交出什么           # 可选（承接）
  takes_from: Q1            # 可选（承接）：接自哪里——节 ref 或全局编号，可写列表；不写时为上一个非旁支节
  branch: true              # 可选：旁支节（如相关工作），不参与节间接力，下一节的默认来源跳过它
  parts: [确定测量条件, Q1] # 可选（支撑链）：把 answer 拆成几部分，由本节段或子节的 supports 挂上
  supports: F               # 可选（支撑链）：本节挂到父节（顶层节为全文）parts 的哪一部分
  paras:
  - id: intro-01            # 段落编号
    sha: 1a2b3c4d           # 段指纹（旧键 zh 仍可读）
    role: 动机              # 段作用（词表见下）
    claim: 一句话主张
    home: cost              # 可选：本段是这个主张的主场；一段多个主张时写列表 [cost, speed]
    cites: [scale]          # 可选：引用别处主场的 key
    answers: [Q1]           # 可选：本段回答全文的哪个问题
    from: 递进              # 可选（承接）：与上一段的关系（rel 词表加“转折”）
    link: 测量条件           # 可选（承接）：接住上一段的什么
    supports: 确定测量条件   # 可选（支撑链）：支撑本节 answer 的哪一部分（可写列表）
    points: [记录室温, 确定基准] # 可选（要点）：本段要写的几个要点
    planned: true           # 可选：骨架里先写、尚无正文的段（无指纹，不比对正文）
    sentences_sha: 1a2b3c4d  # 可选：写句级计划时的中文段指纹
    sentences:              # 可选：按需写句级计划
    - role: 主张
      gist: 短概括
      answers: [Q1]         # 可选：本句回答全文的哪个问题
      cites: [coverage]     # 可选：本句引用的主场 key
    - role: 证据
      rel: 因此             # 与上一句的关系；首句可省
      link: 提出            # 可选（承接）：这句接住前文的哪个具体东西
      point: 1              # 可选（要点）：本句服务本段 points 的哪一个（序号从 1 起，或要点文字）
      gist: …
      hint: 原文前 20 字    # extract --sentences 或 refresh 生成，用于刷新时匹配原句
```

| 字段 | 格式 |
|---|---|
| `story` | 骨架已对齐的主旨文件指纹，由 `skeleton story --ack` 更新 |
| `frame` | 全文框架或方法的编号与文字，编号以 F 开头，可用 F、F1、F2 等 |
| `questions` | 问题编号与问题文字，可写成 `{q: 问题, a: 全文答案}`，其中 `a` 选填 |
| `parts` / `supports` | 全文 `parts` 只用已定义的 F / Q 编号。所有节（含 `summary: true`）的 `parts` 与 `supports` 可用局部分点文字或全局编号 |
| `sentences_sha` | 句级计划所依据的中文段指纹，算法同 `zh`。只在需要细排句间逻辑时生成句级计划 |
| `objects` | 顶层可选对象清单，见下方“对象清单” |
| `kind` | 节级可选章节类型，见下方“章节类型” |

全文分点编号在 `show`、`zoom` 和网页中显示为“Q2 沿用室温测宽步骤”。问题未填答案时显示编号和问题。

已有骨架若用自由文字作全文分点，可先在 `frame` 或 `questions` 中登记编号，再更新全文 `parts` 和引用这些分点的 `supports`、`takes_from`。

**层级**：节平铺成一个列表，按 `level` 嵌套：父节是前面最近的更高层节。`\subsubsection` 也是节（没有 `\label` 时 ref 为标题文字）。节的 `answers` 与 `summary` 由子节继承。

**主场与引用**：一个观点只设一个主场（段的 `home`），别处用 `cites` 引用它的 key（段或句都可写）。YAML 里只写 key；`show` 与网页把 key 显示成“主场 res-06：&lt;该段 claim 前 20 字&gt;”，网页上悬停看完整 claim 与所在节。

**承接字段（全部选填）**：节的 `takes` / `gives` / `takes_from` / `branch`，段的 `from` / `link` / `supports`，句的 `link`。它们只帮作者和 AI 把“这一层怎么接上一层”想清楚、写出来，不是模板：不要求每段都有框架句，不禁止并列或展开，没填不报任何问题。

**三种节间结构**：多数论文是三种结构混合，`takes_from` 与 `branch` 用来如实写出它们，不要求每节都接紧邻的上一节。

| 结构 | 典型 | 骨架写法 |
|---|---|---|
| 辐射 | 引言提出问题与地图，后面各节回到引言回答其中一问（如结果各小节开头点明回答哪个问题） | 回答某问的节写 `takes_from: Q2`（或 `takes_from: sec:intro`），`takes` 写它接过的那一问；节首段标 `answers` 或作路标 / 引入段 |
| 依赖链 | 方法 → 实验设置 → 结果：后面直接使用前面定义的东西，定义一次、后面引用，不重新介绍 | 默认来源（上一个非旁支节）即可；用到更早节的东西时 `takes_from` 写那一节（可列多个） |
| 旁支 | 相关工作：只给定位，不向后交东西，可以被越过 | `branch: true`；它的下一节默认接它前面的节 |

`takes_gives` 只把本节 `takes` 与来源交出的文字对照：来源是节时取它的 `gives`，是问题时取问题文字，是框架编号时取 `frame` 中的文字；任一来源对上即不提示。

**支撑链与要点（全部选填）**：上层每部分有下层支撑、下层不悬空。全文与节用 `parts` 把 thesis / answer 拆成几部分。段与子节的 `supports` 指向所在节（顶层节取全文）的分点时，支撑关系自动挂接。段用 `points` 列出要写的要点，句用 `point` 指向它服务的要点。它们帮作者先把骨架想清楚、再照骨架成文，并让 `check` 用确定性规则找出没展开的部分、悬空的段与多余的句子；不是模板，没填不报。

**先骨后文**：段写 `planned: true` 即可先在骨架里写出尚未成文的段（编号自取，不写 `zh`），`check` 不比对正文、不报过期；`show` / `zoom` 标“〔待写〕”，网页以虚线“待写”标记显示。与用户确认骨架后再成文；正文写好后去掉 `planned`、补上指纹（`check` 会提示）。

**图表块与元信息**：以 `figure` / `table` 环境开头的编号块不是论证段落：`extract` 不写出，`check` 不报它未覆盖；若写进骨架，段 role 可用“图表”。标题、作者、关键词等段用“元信息”。这两种 role 不要求 claim。只有直接含论证段的节要求 question，只含子节的父节不要求。

**段指纹**：段的中文源码（编号行之后，到下一个编号行、节标题或文件末尾为止）去掉 `%` 注释、合并空白、去首尾空白后，取 sha256 的前 8 位。段级 `zh` 与正文不一致时，`check` 仍报 `stale`。有句级计划且 `sentences_sha` 缺失或与正文不同时，`check` 报 `sentences_stale`，跳过该计划的 warn / info，词表和引用等 error 继续检查。网页文本给每条过期句子加“过期”小标，文本和导图都把句子变淡。

## 顺读

先把相邻两段放在一起。读完第一段，自己最想追问什么？带着这句话读第二段的开头。有时接不上，是因为第一段在已经说清的地方又多走了几句。

在“骨架 → 顺读”选一节。“读段落首尾”只排现稿的首末句，“看作者思路”按阅读顺序排段落的重点和疑问。点段号回到正文。命令行可用以下两种读法。

```bash
python -m marglot skeleton flow --paper my-paper --section sec:intro
python -m marglot skeleton flow --paper my-paper --para res-06
```

第一条含子节，第二条把上段末句、本段和下段首句放在一起。加 `--json` 可取结构化结果。已有段按正文排序，待写段按骨架插入。旧骨架也能用，段落没有计划或旧主张已过期时可直接读现稿首句。看到“骨架过期”时，先核对作者计划与现稿。

### 只在容易失去重点的地方写计划

例如，一节先比较两种测量方案的误差，接着比较耗时。读者看完误差结果后可能会问哪种方案更快。可以在这一段的 YAML 中记下这个问题，并指向回答它的段落。

```yaml
focus: 重复测量能否降低误差
reader:
  expects: 多测几次会更准吗？
  learns: 重复测量降低了样本中的误差
  next: 误差降低后需要多花多少时间？
  answer_at: res-02
stop_when: 读者知道两种方案的误差如何比较
defer:
  - 测量仪器的说明放在实验设置
  - {match: 校准日期, to: 实验设置}
```

这些字段全部选填，写一条 `reader.next` 就能看出它落到哪里。疑问是读者心里的话，正文可以直接往下讲。省略 `answer_at` 时，把疑问带给下一论证段。隔段再答时，`answer_at` 指向真正接住问题的段号，`reader.bridge` 可以说清中间几段为什么值得等。末段可以留白，开放问题也可以留在末尾。

`focus` 写这一段最值得读者记住的一点，`stop_when` 写讲到什么程度就够了。`defer` 可用普通文字记下要移去哪里。只有显式的 `{match, to}` 才查现稿中的字面词，忽略大小写，标出第一次出现的位置。明确知道该在哪里停笔时可另写 `stop_after: 6`，以 Marglot 的切句为准。原文指纹变化后跳过旧的停笔位置，仍可核对字面词。出现这些提示时，通读前后句再决定要不要动笔。

摘要、引言和结论可各有侧重。`summary: true` 只标明节的性质。需要核对覆盖时，在该节写 `summary_questions: [Q1]` 或 `summary_questions: all`。按整节及其子节的段、句 `answers` 合计，即使要求全部覆盖，也允许收束句只讲一个重点。

### 逐段盲读

让没看过骨架的读者在“顺读”里直接填会话名，选范围和语言，点“逐段盲读”。提交本段感受才显示下一段。遇到前面留下的问题，读到答案时勾选即可。读完后，对照作者预计留下的问题和读者真正想问的事，留意读者在哪里分心、到哪一段才得到解答。

独立读者也可以只用 `blind-step`。首次调用不带 `--response`，返回当前段、进度和读者自己的未解问题。下一次在相同命令后加 `--response`，其中 `id` 和 `token` 原样取自上次输出。

```bash
python -m marglot skeleton blind-step --paper my-paper --section sec:intro --session first
python -m marglot skeleton blind-step --paper my-paper --section sec:intro --session first \
  --response '{"id":"intro-01","token":"替换为本次返回值","learns":"作者用重复测量估计误差","next":"测量条件是否一致？"}'
# done 为 true 后，作者再看对照
python -m marglot skeleton flow --paper my-paper --section sec:intro --session first
```

`learns` 用自己的话写，没读懂也可以直说。`next` 可留空。`resolved` 填这段解答的未解问题的来源段号，例如 `["intro-01"]`。`why` 可记下打断思路的一句。跨几段再解答也能追溯。MCP 的 `response` 是 JSON 字符串。HTTP 用 `GET` 和 `POST /api/papers/{pid}/skeleton/blind-step`，后者直接提交作答对象。完成后用 `GET /api/papers/{pid}/skeleton/flow`。两者都用查询参数 `session`、`doc`、`lang`、`section`。

会话按论文、文档、语言、范围和名称区分，首次交卷时写入状态目录的 `skeleton/steps.sqlite`。重用同一组参数可续读或回看。读过的版本或顺序有变时换会话名重读。会话独立于 `blind-compare` 的整块报告。工具不做语义评分。

## 对象清单

在 `skeleton.yaml` 顶层写可选 `objects:` 列表，登记全文追踪的被测系统、数据集、对照或指标，以便 `check` 查出“只在表里或结果节出现、实验设置未交代”“设而未用”或“两个并列主对象结果层级不齐”等结构问题：

```yaml
objects:
- id: four-state
  kind: system            # system / dataset / baseline / metric / other
  name: 四状态线性模型
  aliases: [四状态线性模型, 四状态模型, 4-state]
  rank: primary           # primary（默认，并列主体）或 secondary（附属）
  default: true           # 可选（仅用于 system / dataset，同 kind 最多一个）：全文隐含主体
  table: tab:data         # 可选：表格 \label，表示该对象应出现在此表中
- id: l96
  kind: system
  name: Lorenz-96
  aliases: [Lorenz-96, 40 维系统, 40 维非线性]
  rank: primary
  table: tab:data
- id: diverge
  kind: metric
  name: 发散
  rank: secondary
  per: [four-state, l96]  # 可选（用于 metric / other）：该指标需对哪些系统在 setup/method 节分别定义
```

- 匹配时同时使用 `name` 与 `aliases`（中英均可），在非图表正文段中做子串匹配；匹配前先做轻量 TeX 规范化（去掉 `$`、`\(` `\)`、`{` `}`，`\,` 与 `~` 换作空白），再大小写不敏感并忽略空白。
- `table:` 为可选字段：仅对显式写了 `table:` 的对象核对表格单元格并显示 `✓` / `✗`，未写 `table:` 的对象不做表格核对。
- `default:` 为可选布尔值，仅用于 `system` 或 `dataset` 类对象，同一 `kind` 最多声明一个（类型不符报 `object_default_invalid`，重复报 `object_default_duplicate`，均为 `error`）。表示全文隐含主体：在非总结性的 `setup` 或 `method` 节中，未点名任何同类对象的段落均计为该默认对象的交代，用于 `object_scope_undefined`、`object_coverage_imbalance` 与 `object_method_missing` 判定。
- `per:` 为可选列表（用于 `metric` 或 `other`），填目标对象 `id`；`check` 核查每个目标对象是否在非总结性的 `setup` 或 `method` 节中与该指标至少同段出现一次（目标为 `default: true` 时，未点名任何同类对象的同段亦算），缺则报 `object_scope_undefined`。
- 可先用 `skeleton inventory --paper P --suggest` 从表格首列和带 `\label` 的节标题列出候选对象（只打印、不写文件），挑选后写入 `objects:`；再运行 `skeleton inventory --paper P [--json]` 查看每个对象在各类节里的首次出现位置和出现次数表。

## 章节类型

节新增可选 `kind:`，取值：`intro` / `related` / `setup` / `method` / `results` / `analysis` / `discussion` / `conclusion` / `front`：

```yaml
sections:
- ref: sec:setup
  title: 实验设置
  level: section
  kind: setup
- ref: sec:results
  title: 实验结果
  level: section
  kind: results
```

- 子节未写 `kind:` 时，优先继承最近显式声明 `kind:` 的祖先节；仍未声明时按启发式推断：取本节段落 `role` 的多数票（`设定`→`setup`、`方法`→`method`、`结果`→`results`、`分析`→`analysis`、`引入`或`动机`→`intro`），并在相关 issue 消息中注明“推断”。
- 总结性节（`summary: true` 及其子节）不参与对象清单检查与角色—章节匹配检查；在 `inventory` 表里不再归到 `unknown`——写了 `kind:` 按 `kind:` 显示，未写时按标题推断 `front` / `intro` / `conclusion`（摘要、前置、引言、结论、Abstract、Introduction、Conclusion），无法推断时归为 `summary`。

## 词表

段 `role`：

| 值 | 含义 |
|---|---|
| 引入 | 引出话题、交代背景 |
| 动机 | 说明问题为什么重要、现有方法缺什么 |
| 方法 | 讲本文做法 |
| 设定 | 实验或问题的设置、约定、数据 |
| 结果 | 报告结果（数字、比较） |
| 分析 | 解释结果的原因、机制 |
| 总结 | 收束一节或全文 |
| 路标 | 告诉读者接下来讲什么（如引言末段的组织说明）；句子级时不要求“主张”句 |
| 定义 | 给出术语或符号的定义 |
| 图表 | 图表块（figure / table 环境），不要求 claim |
| 元信息 | 标题、作者、关键词等非论证段，不要求 claim |

句 `role`：

| 值 | 含义 |
|---|---|
| 主张 | 本段要读者接受的观点（每个句子级段落至少一句） |
| 证据 | 支撑主张的数字、结果、文献 |
| 解释 | 说明原因或机制 |
| 举例 | 具体例子 |
| 限定 | 条件、范围、局限 |
| 过渡 | 承上启下 |
| 框架 | 交代视角、对象或讨论范围 |
| 定义 | 给出术语或符号的定义 |
| 小结 | 收束本段 |

句 `rel`（与上一句的关系）：展开、因此、因为、对比、并列、让步、递进。

段 `from`（与上一段的关系）：上面的 rel 加“转折”。

## 命令（也是 MCP 工具）

写改审前先读 `skeleton story` 全文。MCP 调用 `skeleton(action="help",topic="show")` 查参数。带导航的结果可直接回放一项 `nextSteps`，已知节或段可直达。

- [顺读与逐段盲读](#顺读) 用 `flow` 和 `blind-step` 检查段落之间的衔接。
- `show` 列各层节和直属段数。加 `--section S` 看节问答、承接和直属段，用 `--para P` 读一段的句级计划。问题和主张目录用 MCP 的 `view="question"`、`view="claims"`，按节查看时保留跨节主场段号。三种视图都能按段查，节和段同时指定时取交集。
- `check --json` 列全篇分级和各 code 数、按节计数及无法归节的问题。`--section S` 看位置和节级消息，`--para P` 看原问题，两者取交集。选区有独立命中数，退出码看全篇。
- `extract` 和 `blind-pack` 在终端与 MCP 默认列目录，管道与文件默认取完整 YAML 或 Markdown。前者选节只含直属段，可加 `--para P`。后者选节含子节，可用 `--block B` 取一份分块原件。普通输出超过 32,768 B 整份拒发，缩小选区或直接写到普通文件。勿覆盖手写骨架。
- `blind-compare` 带 `--reader` 才合并作答并覆盖报告，MCP 的 `reader` 为路径数组。回读省略 reader，无需现稿或骨架文件。默认索引的 `paragraphs` 按 `columns` 列每段作答、断裂、松散数。`--section S` 按 ref 查接交，`--para P` 独立按 ID 查段，段上只有标题，不能据此归节。单段结果包含原句、误报理由和指纹。完整 JSON 报告见 `file` 路径。

```bash
# 生成空骨架（节结构、段编号与指纹）；--section 只出一节，--sentences 每段切句并给原文前 20 字作提示
python -m marglot skeleton extract --paper my-paper [--doc main] [--section sec:conclusion] [--sentences] > draft.yaml
# 检查；有 error 时退出码为 1，没有骨架文件时为 2
python -m marglot skeleton check --paper my-paper [--doc main] [--json]
# 节树 → 直属段 → 句级计划
python -m marglot skeleton show --paper my-paper [--doc main] [--section sec:intro] [--para intro-01]
# 按问题：每个 Q 下服务它的节、主场（段自身或所在节标了 Q 的主场段）、引用处（其余自身标了 Q 的段 / 句）
python -m marglot skeleton show --paper my-paper --by-question
# 主张索引：每个 home key 的主场段（编号、所在节、claim）与全部引用处（段 / 句编号与所在节）
python -m marglot skeleton show --paper my-paper --claims
# 金字塔逐级审读：--level 0 列节块、1 一节、2 一段、3 一段原文；不给 --block 时列出该层全部块的编号与字数
python -m marglot skeleton zoom --paper example --level 1 [--block sec:q2]
# 并排看段的现有句级计划和当前切句；--write 更新 sha 和 sentences_sha，句数变动时重建句级计划
python -m marglot skeleton refresh --paper example --para intro-01 [--write]
# 对象清单：列每个对象在各类节里的首次出现位置与出现次数；--suggest 从表首列和带 label 的节标题列候选（只读）
python -m marglot skeleton inventory --paper example [--doc main] [--suggest] [--json]
# 盲读对照：导出只含正文的阅读包（节、段、句编号，纯文本，不含任何骨架内容，附作答说明与 JSON 模板）
python -m marglot skeleton blind-pack --paper my-paper [--section sec:method] > pack.md
# 分块导出（每节一块、超长按段拆，每块一个文件，便于每块单独派读者）；打印文件名与字数
python -m marglot skeleton blind-pack --paper my-paper --out paper-session/blind/pack
# 读者（没看过骨架的人或代理）按模板写 reader.json 后对照；打印索引，报告存到 paper-session/review/skeleton/blind-<doc>.json 供网页叠加显示
python -m marglot skeleton blind-compare --paper my-paper --reader reader.json [--reader reader-2.json …]
python -m marglot skeleton blind-compare --paper my-paper --para intro-01
# 里程碑英文盲读：阅读包取英文稿（同样的段编号），对照仍用中文骨架；结果存 blind-<doc>-en.json
python -m marglot skeleton blind-pack --paper my-paper --lang en --section sec:results > pack-en.md
python -m marglot skeleton blind-compare --paper my-paper --lang en --reader reader-en.json
```

| 命令 | 说明 |
|---|---|
| `skeleton story --paper P [--doc main] [--init \| --ack]` | 打印主旨全文。用 `--init` 新建模板，用 `--ack` 确认当前主旨指纹。MCP 对应 `skeleton` 工具的 `action: story` |
| `skeleton trace --paper P --para ID` | 按原文句序对照段与句的 `cites`、主场及正文的 `\ref` / `\eqref`。主场所在节的问题归属和该段所引各自列出。句级计划过期或句数不齐时显示现稿与段级映射 |
| `skeleton zoom --paper P --level 3 --block ID --ends` | 保留原有句序、编号和骨架对照。纯文本不超过 28 字的句子完整显示，长句显示前 14 字…后 14 字 |
| `skeleton refresh --paper P --para ID [--write]` | 并排显示现有句级计划和当前原文切句，提示取前 20 字。带 `--write` 更新本段两种指纹；没有句级计划的段只更新段指纹，不新建句块。句数变动时，提示相同的旧句整条保留（含 `point`、`answers`），只换 `hint` |
| `skeleton inventory --paper P [--doc main] [--suggest] [--json]` | 列出 `objects:` 中每个对象在各类节里的首次出现位置与出现次数表。带 `--suggest` 时从表格首列和带 `\label` 的节标题提取候选对象，只打印、不写文件（MCP 对应 `skeleton` 工具的 `action: inventory`） |
| `skeleton budget --paper P [--section sec:x \| --para ID] [--json]` | 篇幅对照表：现有字数、折合英文词、参考区间和差额，每节一行。给一节时另列各段字数、已锁的段和偏长时的取舍建议，改稿前先看它 |
| `skeleton budget-apply --paper P [--profile 名或文件] [--map 节=部分 …] [--overwrite]` | 套用期刊画像生成预算初值，见「篇幅预算」 |
| `skeleton locks --paper P [--section sec:x \| --para ID]` | 列出定稿锁。选定范围后显示锁定时的原文和改前改后 |
| `skeleton lock --paper P (--section sec:x \| --para ID) [--reason 理由] [--by 谁]` | 锁定。内容改过后重新锁定须写理由 |
| `skeleton unlock --paper P (--section sec:x \| --para ID) --reason 理由 [--by 谁]` | 解锁，须经用户同意 |

`PYTHONPATH` 若带有无关路径，用 `env -u PYTHONPATH python -m marglot …`。

英文稿切句（`check` 的句数差提示、`--lang en` 盲读）：按 `.!?;` 后接空白或段末切，`e.g.`、`i.e.`、`et al.`、`Fig.`、`Eq.`、`Sec.`、`Ref.`、`vs.`、`cf.`、`No.` 等缩写不切，规则与网页按句定位（`ui goto --sentence --lang en`）相同，数学、花括号、注释与环境行的处理同中文。

中文切句：按“。！？；”及其后的右引号、右括号切；不在 `$…$`、`\(…\)`、`\[…\]`、公式环境与任何花括号（命令参数，如 `\ref{…}`、`\cite{…}`、`\textbf{…}`）内切；英文句点不作句末，小数点与英文缩写不会被切开；`%` 注释、`\label` 与只有 `\begin{…}` / `\end{…}` 的环境行（公式环境除外，如 `\end{abstract}`）不计。

## 检查项

| 等级 | 代码 | 含义 |
|---|---|---|
| error | `schema` | schema 不是 `marglot.skeleton.v1` |
| error | `unknown_role` / `unknown_rel` / `unknown_level` | 段或句的 role、句的 rel、节的 level 不在词表内 |
| error | `missing_claim` | 段缺 claim（图表、元信息除外） |
| error | `unknown_para` | 骨架里的段在正文中不存在 |
| error | `lock_changed` | 已定稿的段在锁定后被改、被删，或整节锁里多了新段 |
| warn | `length_over` | 全文、节或段超出篇幅上限 |
| info | `length_under` | 节或段不足篇幅下限 |
| info | `length_basis` | 稿件没有预算所用的语言，又没写 `convert`，不能判断长短 |
| error | `duplicate_home` | 同一 home key 出现两次（观点只设一个主场） |
| error | `dangling_cite` | 段或句 cites 的 key 没有对应的 home |
| error | `unknown_question` | 节、段或句的 answers 引用了 questions 里没有的编号 |
| error | `unknown_part` | 全文 `parts` 的条目未登记为编号，或 `supports` / `takes_from` 使用了未登记的 F / Q 编号 |
| warn | `summary_only` | 主张的主场在总结性节（含其子节），而非总结性节里没有任何段或句引用它：主张只在摘要/引言/结论出现，正文没有对应段 |
| warn | `question_mismatch` | 段或句标了 answers 且引用某 key，而该 key 主场所在节（含祖先节）的 answers 与之毫无交集：问题归属不一致（主场所在节未标问题时不比较） |
| warn | `no_claim_sentence` | 句子级段落没有“主张”句（路标段除外） |
| warn | `sentence_count` | 骨架的句数与正文切出的句数不一致 |
| warn | `missing_rel` | 非首句缺 rel |
| warn | `stale` | 骨架过期：段指纹与正文不一致 |
| warn | `story_missing` | 有骨架，缺少 `story.md` |
| warn | `story_no_thesis` | `story.md` 缺少“一句话主旨”标题或标题下的正文 |
| info | `story_stale` | 主旨已改：对照 story.md 核对 thesis、frame、questions，改完运行 skeleton story --ack |
| info | `story_thesis_drift` | 一句话主旨与骨架 `thesis` 的字符二元组重叠小于 0.2，提示核对两者 |
| info | `section_ref_drift` | 成文论证段在骨架与正文中的所属节 ref 不一致时，按骨架节与正文节的组合定位首段，供核对节标签 |
| info | `sentences_stale` | 有句级计划，`sentences_sha` 缺失或与正文指纹不符。改写本段前先刷新 |
| info | `part_alias` | 节的 `parts` / `supports` 自由文本与某个全局编号的框架、答案或问题文字的字符二元组重叠 ≥ 0.6，可考虑改用编号 |
| warn | `missing_question` | 直接含段落的节缺 question |
| warn / info | `blind_loose` | 最近一次中文盲读中读着散的段，附读者理由。正文指纹已变时降为 info，等重新盲读 |
| warn / info | `blind_break` | 最近一次中文盲读中接不上的相邻句，附读者理由与后一句的编号。正文指纹已变时降为 info，等重新盲读 |
| info | `uncovered` | 正文段落未写入骨架（图表块不报） |
| info | `list_only` | 疑点：≥4 句的句子级段落，已填的句间 rel 只有展开 / 并列，没有因此、因为、对比、让步、递进——可能只有罗列、没有推理 |
| info | `unframed_parallel` | 疑点：连续 ≥3 项并列（首项后接 rel=并列），首项及其前没有框架或主张句——可能缺一句点明这些并列项是什么 |
| warn | `part_unsupported` | 全文或节写了 `parts`，某部分没有任何段或直接子节的 `supports` 指向它：答案的这一部分可能没有展开 |
| error | `summary_scope` | 总结范围指向未知问题，或该节未标为总结性节 |
| warn | `summary_missing` | 作者在 `summary_questions` 指定的问题在整块的段、句 `answers` 里都没有出现 |
| error | `reader_plan` / `reader_target` | 顺读字段格式不对，或指定的接答段没有对应疑问、段号无效或位置不在后文 |
| info | `reader_wait` | 指定的接答段和发问段之间还有其他段，未说明中间的铺垫 |
| info | `reader_overrun` / `reader_deferred` | 现稿超过作者标出的停笔位置，或出现了作者明确要留给后文的词 |
| warn | `point_missing` | 段写了 `points` 与句子，某要点没有句子的 `point` 指向它：要点没写进正文 |
| warn | `unknown_point` | 句的 `point` 不是本段 `points` 的序号或文字 |
| info | `orphan_para` | 疑点：节写了 `parts`，段的 `supports` 既未指向其中的分点，也没有用本段允许的全局编号：这段可能没挂到本节结论上（孤段）；路标、元信息、图表段豁免 |
| info | `extra_sentence` | 疑点：段写了 `points`，句未标 `point` 且 role 不是过渡 / 框架：可能不对应任何要点（可删候选） |
| info | `long_point` | 疑点：某要点由 ≥4 句服务：这个要点可能写长了 |
| info | `wordy` | 疑点：段写了 `points`，正文字数（纯文本、去空白）/ 要点数 > 120：这段可能写长了 |
| info | `planned_written` | 待写段（`planned`）在正文里已经有了：可去掉 planned 并补指纹 |
| error | `unknown_source` | 节的 `takes_from` 指向不存在的节 ref |
| info | `en_sentence_drop` | 疑点：文档有英文稿时，同编号段英文比中文少 ≥2 句，或中文 ≥3 句且英文句数 ≤ 中文的 80%：英文可能合并或删去了句子、丢了衔接（同步或压页时）。该段有效的句级骨架有句标了 `link` / `point` 时一并列出，最该核对它们在英文里是否还在。列表段（含 `\item`）不比：条目标题在中文自成一句，英文常写成“Prediction:” |
| info | `takes_gives` | 疑点：节写了 `takes`，而来源（`takes_from`；不写时为同一父节下的上一个非旁支节）没写 `gives`，或两者文字互不包含——请对照两者；旁支节不比对 |
| info | `question_lead` | 疑点：节的 `takes_from` 写了它所回答的问题编号（“这一问”的入口节，接的是引言提出的问题；总结性节除外；依赖链上的方法、设置小节不报），而第一个子节之前没有自己的段，或首段既没标 `answers`、role 也不是路标 / 引入、首句也不是框架句：这一节可能缺一句点明它回答哪个问题的开头 |
| error | `object_default_duplicate` | 同一 `kind`（`system` 或 `dataset`）声明了多个 `default: true` 对象 |
| error | `object_default_invalid` | 非 `system` / `dataset` 类型的对象声明了 `default: true` |
| warn | `object_used_before_setup` | 对象在 `results` 或 `analysis` 节首次出现，早于任何 `setup` 节的出现，或 `setup` 节正文里根本没有出现（`summary: true` 节不参与） |
| warn | `object_table_only` | 对象声明了 `table` 且出现在该表的单元格里，但 `setup` 节正文没有交代 |
| info | `object_setup_unused` | 对象在 `setup` 节交代了，但在 `results` 或 `analysis` 节未出现 |
| info | `object_rank_mismatch` | 同一 `kind` 下两个 `primary` 对象的主结果所在节（在 `results` 节出现最多的那一节）不在同一层级（如一个是 `section`，另一个是 `subsection`） |
| warn | `object_scope_undefined` | `metric` 或 `other` 对象声明了 `per: [对象 id…]`，但 `setup` 或 `method` 节中没有任何一段同时出现该指标与目标系统的名称/别名（目标为 `default: true` 时，未点名任何同类对象的同段亦算；“指标 X 在系统 Y 上没有交代定义”） |
| info | `object_coverage_imbalance` | 同一 `kind` 下多个 `primary` 对象在 `setup` 与 `method` 节中出现的段数失衡：最多与最少之比 ≥ 4 且最少 ≤ 2（`default: true` 对象计入该节类型里未点名其他同类对象的段） |
| warn | `object_method_missing` | 同一 `kind`（`system` 或 `dataset`）下某个 `primary` 对象在 `method` 节的交代段数为 0，而另一个同类 `primary` 对象在 `method` 节有段（`default: true` 对象计入未点名其他同类对象的段；“X 在方法节没有交代”） |
| warn | `role_in_results` | `results` 节里段 `role` 为“设定”或“方法”（`summary: true` 节不参与） |
| warn | `result_in_setup` | `setup` 或 `method` 节里段 `role` 为“结果”“分析”或“总结”（`summary: true` 节不参与） |
| info | `mixed_setup_para` | 疑点：段 `role` 为“结果”，超过一半的句级 `gist`（无句级骨架时改按正文句子判断）含设定特征（启发式：数字组合如 `200 条×100 步`，以及数据/训练/样本/对照/配置/设定/参数/种子/生成/划分/上限/迭代/重复/批大小/学习率/轮与 dataset/train/baseline/seed(s)/setup/iterations/repeats/batch/learning rate/epochs） |
| info | `setup_sentence_in_results` | 疑点：`results` 或 `analysis` 节的段落中，单句同时命中硬件模式（GPU/RTX/A100/H100/CPU 型号/MCU/STM32/H743/F411/微控制器/显卡）与规模数字模式（N 条/N 步/N 次/上限/×），即使整段设置句占比低于阈值也定位到段并按句号提示 |

`list_only`、`unframed_parallel`、`takes_gives`、`question_lead` 等 info 提醒读者复核衔接。盲读的 warn 也只记录读者的阅读感受。是否改稿由读者结合上下文判断，觉得衔接自然即可保留原文。段的 `from` 由检查程序核对词表（词表外报 `unknown_rel`），实际承接由盲读核对。

## 需整段重写的信号

网页骨架和 `skeleton check` 会给出三种 info，供改稿前核对。

- `many_points` 表示段内写了三个或更多要点。考虑拆段，或从要点出发整段重写。
- `merged_para` 列出中文主稿的“删除编号，不复用”注释中明确写了“并入”本段的旧编号。“移入”表示搬动。二级和三级 `zoom` 以及 `trace` 的段头也会显示合并来源。
- `reread` 表示相对最近两个已提交轮次中较早的那轮，当前正文已有至少三句改动。基准优先用该轮的稿件快照，旧轮次没有快照时用提交时的 Git HEAD。轮次不足或基准不可读时跳过该项。

`blind-pack --reread` 只导出含 `reread` 或 `merged_para` 段的节，保留节内的阅读上下文，可以加 `--out` 分块。
`zoom --level 1 --block <节 ref> --leads` 并排呈现节问和各论证段的第一句。沿段首句读一遍，由读者判断能否串起论证。

## 篇幅预算

把目标期刊各部分的常见篇幅写进骨架，写每一节时都能看到现在多少、同类论文一般多少、差多少，据此决定写多详细。区间是参考，不是限制，只有写了 `hard: true` 的才是硬上限。不写 `budget` 时，检查、命令和网页都与原来一样。

```yaml
budget: {journal: 某期刊, source: 自己统计的 20 篇, lang: en, min: 5200, target: 6400, max: 7400, convert: {zh: 1.5}}   # 全文
sections:
- ref: sec:intro
  budget: {min: 800, target: 870, max: 1010, convert: {zh: 1.6}, para: {min: 60, max: 150, long: 190}}   # 含子节
  paras:
  - id: intro-08
    budget: {min: 90, target: 120, max: 160, items: {min: 3, max: 4}, item: {min: 25, max: 47}}           # 贡献列表
```

- **计数**：只算正文段落。图注表注、表格、公式另计，命令、引用、公式不计词，`role: 元信息` 的段不计。中文数汉字，英文数词。阅读窗口底栏的字数含标题、图注和夹杂的英文词，所以比这里大。
- **语言**：数字一律按投稿语言 `lang`（默认 `en`）填写。长短按骨架的语言判断，也就是正在写的那种。中文稿的区间由 `convert` 折算，`convert: {zh: 1.5}` 表示每个英文词合 1.5 个汉字。节里没写时用上级节的，再用全文的，都没写就用本稿两种语言的全文字数比。命令和网页同时列出中文字数、折合英文词数、折成中文字数的区间和差额，英文稿按原区间另列一栏。
- **字段**：`min`、`target`、`max` 都可省。只写 `target` 时，区间取其上下 15%。没写预算的子节和段只显示现有字数和占比。
- **段落**：节的 `para` 给出这一部分常见的段落长度，超过 `long` 的段标“长段”，不进检查结果。列表段可写 `items`（条数）和 `item`（每条词数）。
- **提醒**：超出区间 5% 以上才提醒，差一点不提醒。投稿须知规定的上限写 `hard: true`，超一个词也提醒，并且另按投稿语言的稿件核对一次。
- **偏长时**：列出本节最长的三段和骨架里没写明支撑什么的段（段与句都没有 `answers`、`supports`、`home`），供选择删哪段、合并哪段或挪去补充材料。不要靠逐句压缩凑字数。

`skeleton budget --paper P` 输出一张 Markdown 表，可直接贴进对话或简报，MCP 的 `action: budget` 输出同一张表。

### 期刊画像

画像是一份可跨论文复用的 YAML，记录某期刊已发表论文各部分的中位数、四分位区间、有效篇数和来源。内置 `tnnls` 在 `marglot/ext/skeleton/profiles/tnnls.yaml`，由 arXiv 上公开的 LaTeX 源码统计，只算正文段落。自己调研的期刊照它写一份，用文件路径传入。

```bash
python -m marglot skeleton budget-apply --paper P                      # 列出内置画像
python -m marglot skeleton budget-apply --paper P --profile tnnls      # 列出画像的部分和本稿的节
python -m marglot skeleton budget-apply --paper P --profile tnnls --map front=abstract --map sec:intro=introduction --map intro-08=contributions
```

套用只写入 `budget` 一行，骨架其余文字和注释不动。已有预算的节和段跳过并列出，加 `--overwrite` 才覆盖。多个节对应同一部分时，按现有字数分配。写入的是初值，之后可直接改骨架。

画像采用正文段落的词数（`method: prose`）。自行统计时，请使用 LaTeX 源码计数。内置画像用双语稿件各自的正文总字数估算折算比例，有实测比例时可以在骨架中设置 `convert`。

## 定稿锁

一节改定后锁住，之后再有改动，`check` 会报错并列出改前改后。可锁一段、一节（含子节）或摘要（`--section 摘要`）。

- 锁文件是骨架同目录的 `<骨架文件名>-locks.yaml`，记录每段各语言的原文、指纹、字数、时间、锁定人和理由，应随稿件提交。不要手改。
- 换行、空白和段落换位置不算改动。锁定段被删、整节锁里新增段落会报错。只比较锁定时已有的语言，之后新增的译文不报。
- 锁定的节显示“已定稿”，不再提醒长短，按实际字数占用全文预算。`budget` 另列剩余额度和未定稿部分的现有字数。
- 解锁必须写理由。锁定后又改过的内容，重新锁定也必须写理由，旧原文留在 `history`。解开整节锁中的一段，其余段仍锁着。
- **锁属于用户。Agent 须先经用户同意才能解锁或重新锁定，理由里引用用户原话。** 命令行在非终端环境默认记为 Agent，MCP 一律记为 Agent。
- 锁不拦截对 `.tex` 的编辑，改动靠 `check` 查出。通过 `\input` 引入的外部文件内容不在原文记录内。

## 金字塔逐级审读（zoom）

整篇骨架一次塞进上下文，判断力会被稀释。`zoom` 把骨架按高度切成块，一块一块看、每块记一两行结论，再把握全局：

| level | 块 | 内容 |
|---|---|---|
| 0 | 默认列 1 层目录，用 `--block 全文` 读顶层问答 | `story.md` 全文、thesis 与 parts、问题列表、各顶层节的 question / answer / takes / gives / parts / supports；自身无问答、只有子节的顶层节（如“实验结果”）列出其子节的问答 |
| 1 | 一节（节 ref） | 问答与承接、接自（takes_from 来源，默认上一个非旁支节）交出的东西、旁支标记、各段 role + claim + 承上 / 接 / 支撑、子节 answer、下一节接过（takes） |
| 2 | 一段（段编号） | 本段 claim、上一段与下一段的 claim、每句 role / rel / link / gist |
| 3 | 一段原文（段编号；待写段只标“待写，尚无正文”） | 逐句原文（与 blind-pack 同样去 LaTeX 噪声）配句号，每句下附骨架的 role / rel / gist，核对骨架与文字是否一致 |

- level 1–3 的块首面包屑依次显示主旨、所属问题和父节 answer，level 2、3 再加所在节 answer。各层取一句话。
- 不给 `--block` 时列出该层全部块的编号与字数，便于按块逐个派读。level 1 的块超过约 2000 字时按段拆成 `ref@1`、`ref@2`…（重复块头，子节与下一节只在最后一块）。
- 推荐顺序：level 0 看节块号 → 逐节 level 1 看段间推进 → 只对 level 1 有疑点或改动过的段下钻 level 2 / 3。

## 盲读对照

骨架是作者自己写的，作者知道每段想说什么，读不出断裂。盲读对照让一个没看过骨架的读者只读正文作答，再与骨架并排，找出“作者以为接上了、读者没读出来”的地方。插件只做数据准备与对比，不调用模型、不做语义打分。

1. `blind-pack`：阅读包 Markdown，依次是作答说明、正文（节编号 `§0` 为前置，其余按层级 `1`、`1.2`、`1.2.3`；段编号 `[intro-01]`；句号 〔1〕〔2〕… 与 check 的切句一致；引用写成 `[文献]` / `[编号]`，链接写成〔代码链接〕（`\codeurl`）/〔链接〕（`\url{…}`、`\resultsurl` 等无参数链接宏），`\href` 只留文字，其余格式命令去掉只留文字，数学原样；跳过图表块）和 JSON 作答模板。读者要答：全文在回答什么（`thesis`）；每节接住上一节什么、交出什么（`sections[].takes/gives`）；每段一句话要点（`gist`）与上一段的关系（`from`）；段内哪些相邻句读不出衔接（`breaks: [{sentence: 后一句号码, why}]`）；读着散的段（`loose`：理由）。
2. 派一个没看过骨架、也不读 skeleton.yaml 的代理（或人）读阅读包，写 reader.json。大稿用 `--out` 分块导出：每节自身的段为一块（无段的父节不成块），超过约 2000 字按段拆成 `2.1@1`、`2.1@2`…；块头只给节路径（标题取自正文）与上文末句，不给任何骨架内容；分块模板不问 thesis，拆开的节首块答 takes、末块答 gives。每块派一个读者，各自的作答一并交给 `blind-compare`（多次 `--reader`，按节合并 takes / gives，段依次连接）。
3. `blind-compare --reader reader.json`：全文先与 `story.md` 的一句话主旨对照，未写时用骨架 `thesis`，报告标明来源。读者填了承接的节，与骨架的 takes / gives（没写时给 question / answer）并排；每段读者要点与骨架 claim 并排，按字符二元组重叠升序（只作排序参考，越靠前越可能不同），附读者与骨架的“承上”关系；读者标为断裂的相邻句（附前后句原文、骨架该句的 rel 与 link）；读者说读得散的段（附骨架 claim 与句间 rel）。报告写入状态目录后，在网页重新载入即可通过“盲读对照”叠加显示。
4. `skeleton check` 和网页共用最近一次中文盲读的问题。句间断裂和“读着散”默认报 warn。断裂圆点可标在后一句上，缺对应的逐句骨架时标在段上。词面重叠只用于对照排序与叠加提示。
5. 统筹确认误报后，运行 `python -m marglot skeleton dismiss --paper my-paper --para meth-01/2 --reason "前句已给出比较条件"`。句间断裂用段编号和后一句编号，“读着散”只用段编号。理由保存在报告对应的 `breaks` 或 `loose` 条目的 `dismissed` 字段中。`check` 保留读者原话，将该条降为 info 并显示“误报：理由”。网页重新载入后不再显示该条的盲读角标和断裂红线。
6. 报告的 `fingerprints` 按段记录盲读时的正文指纹。旧报告缺少指纹时，首次标为误报会补记该段当前指纹。指纹变动后，该段的盲读问题统一显示为 info“盲读（已改，待重新盲读）”，误报理由失效。改稿后重新出阅读包、盲读并带 `--reader` 运行 `blind-compare`，新报告会覆盖旧报告及其中的误报标记。

**英文盲读（`--lang en`，只在里程碑跑）**：骨架只按中文写，英文由同步代理逐段翻译；同步或压页时删掉衔接句、合并句子，骨架在英文侧就失效了。`check` 的 `en_sentence_drop` 每轮都能低成本地点出可疑段；英文盲读贵，只在里程碑跑：投稿前、大改后整体同步英文之后。不每轮跑。

- 推荐只派 1–2 个读者，只读改动大的节：`blind-pack --lang en --section <节>`（或 `--out` 分块后挑块）。
- 阅读包与中文版同一格式：段编号相同，引用、链接宏（`\codeurl` →〔代码链接〕等）与图表块的处理也相同；正文是英文，句号按英文切分；作答说明要求读者仍用中文作答，便于与中文骨架对照。
- `blind-compare --lang en --reader reader-en.json` 生成，`blind-compare --lang en` 回读。按段编号把读者要点与中文骨架的 claim / from、节的 takes / gives 并排；断裂句附英文原句，只在英文句数与骨架句数相同时附骨架该句的 rel / link（句号对不上时不附，以免张冠李戴）。结果另存 `paper-session/review/skeleton/blind-<doc>-en.json`（接口 `GET …/skeleton/blind?doc=main&lang=en`）；网页按已有结果提供中文和英文切换。
- 读者在英文里读出断裂、中文盲读却没有的地方，多半是同步时丢了衔接：回到中文找该句的连接词，让同步代理补回英文，不要反过来改中文骨架。
## 网页

- 接口：`GET /api/papers/{pid}/skeleton/blind?doc=main[&lang=en]` → `{report}`：最近一次 blind-compare 的结果（没有时为 `null`；`lang=en` 为英文盲读）。
- 接口：`GET /api/papers/{pid}/skeleton?doc=main` → `{skeleton, file, paras: {段落编号: {status, issues}}, issues, views: {by_question, claims, labels, reading, map, issues}}`。顶层 `issues` 包含所有问题，`skeleton check --json` 对它们分组计数。`by_question` / `claims` 与 `show --by-question` / `--claims` 同一份数据，`labels` 为 key 的可读形式，`reading` / `map` / `issues` 由 `marglot/ext/skeleton/reading.py` 生成（网页前端已不再使用）。没有骨架文件时 `skeleton` 与 `views` 为 `null`。
- 应用“骨架”（启动器）：跟随焦点阅读窗口。文本 / 导图两个视图共用同一棵树（全文主张 → 节 → 段 → 句）与头部的“盲读对照”开关，默认打开文本视图，浏览器记住上次的视图和开关偏好。
  - 文本：顶部是全文主张、`parts` 与问题列表；其下按层级缩进列出节（标题 + 一句答，展开后有问 / 接 / 交），节下是段（段作用小标签，按角色着色 + 主张一句），段可再展开到逐句骨架（句作用 + 要点）。默认节展开、段折叠，节和段都可单独折叠 / 展开，状态按论文与文档记在本浏览器。角色之外的标注（关系、key、问题归属、承接与要点、引用）默认隐藏，勾“显示标注”打开；引用显示为“→主场 res-06：…”，悬停看完整 claim，点它跳到主场段，超过两个时折叠为“引用 N 个主场”；待写段（planned）带虚线“待写”标记、claim 变淡；
  - 导图：横向树，左边是全文主张（根），往右依次是节、段主张、句；段与句前的小字是作用，按角色着色。默认只展开根和顶层节（其余折叠，折叠的节点右缘圆里写着子节点数），点节点右缘的小圆（节与根也可直接点节点）展开 / 收起，点段或句节点跳到阅读窗口里的该段并闪烁。拖动平移、滚轮或“＋ / －”缩放、“适应窗口”回到整棵树入框；“全部展开”展开所有节点，“默认折叠”恢复默认。节点文字过长时截断，悬停看全文（段、节另附该节的答）。导图是手写 SVG，颜色取主题变量，深浅色都清楚；
  - 问题不单列页签：有问题的节、段、句在两个视图里都直接标出。文本里是标题 / 主张 / 句子旁的小圆点，导图里是节点左上角的圆点与节点边框（红 = 有错误，橙 = 有警告，灰 = 只有疑点提示），悬停看全部问题；折叠的导图节点把后代的问题汇总到自己身上。勾“只看有问题的”只留自身或后代有问题的节点，并把问题文字直接展开；头部另显示错误 / 警告 / 提示的数量；
  - 盲读对照：头部显示已生成结果的语言，两种都有时可切换。没有结果时开关禁用，悬停可见生成命令。开启后，文本在全文与段的骨架主张下方显示读者要点，在节的接 / 交或问 / 答旁显示读者的接 / 交；导图悬停可看骨架与读者的说法。
  - 段落的字符二元组重叠低于 `0.2` 时标“可能读偏”，导图另用浅蓝边框表示达到阈值的段。这个数只提示人工复看，英文要点与中文骨架的词面重叠通常较低。节的对照由人判断。
  - “读着散”可在文本展开理由；断裂标在后一句前，展开可见理由及前后原句。导图段节点有对应角标，展开后用红线连接断裂的相邻句。句号无法确认对齐时，断裂留在段的对照里（英文报告用骨架的 `rel` / `link` 确认句数对齐）。开启对照时，“只看有问题的”也保留“可能读偏”“读着散”或“有断裂”的段。
  - 浏览器里记着的旧页签（包括盲读）回到文本。
- 文档扩展：正文段头显示该段 role 小徽标，悬停看 claim 与问题；有 error / warn 的段徽标为红 / 橙。段头下另有一行淡色小字“骨架 · &lt;claim&gt;”（页边对照；超长省略，悬停展开），点它打开骨架应用、在文本视图里展开该段所在节并闪烁该段；在阅读 ⋯ → 显示取消勾选“骨架主张”可关闭本窗的页边对照（新窗口沿用最近的选择）。它经文档扩展的 `rowPrefix` 钩子实现：段旁的右侧栏归批注旁注所有、扩展点不提供左侧页边，所以放在段头下而非侧栏；PDF 应用（页面图像）不显示。
- 改了骨架文件后，在阅读窗口的「⋯」菜单选择「重新载入」即可刷新。
- 篇幅与定稿锁：骨架写了预算时，文本视图顶部显示全文字数条，每节右侧显示现有字数、参考区间和“合适”“多 283 字”“少 120 字”，展开后每段也有字数，过长的标“长段”。悬停看折合英文词、中位数和英文稿的情况。阅读窗口 ⋯ → 显示 → “各节篇幅对照”可把同样的数字放到节标题上方，默认关闭。⋯ 菜单的“套用期刊画像”可对应节与部分并写入预算。点节或段旁的锁即锁定，点已锁的锁写理由后解锁，内容改过的可重新锁定。蓝锁为已定稿，红锁为锁定后有改动，正文段头同时显示“已锁”或“锁后有改”。
- 接口：`GET / POST /api/papers/{pid}/skeleton/budget?doc=main` 查看和套用画像，`POST /api/papers/{pid}/skeleton/lock`、`…/unlock` 接收 `{para 或 section, reason}`。
