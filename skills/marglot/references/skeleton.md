# 论证骨架（skeleton 插件）

作者手写 `story.md` 为论文定调，骨架再用 YAML 展开全文、节、段、句的论证。格式、词表、全部检查项见 `docs/skeleton.md`。

## 文件

- 默认 `<稿件目录>/skeleton.yaml`（正文中文主稿所在文档的根目录）；`main` 以外的文档加后缀，如 `skeleton-supp.yaml`；文件名可在 `config.toml` 的 `[plugins.skeleton] file` 改。
- 只对中文主稿写；段编号取中文源里的 `%%¶ <id>`，与页面一致。schema 为 `marglot.skeleton.v1`。
- 主旨文件 `story.md` 与骨架同目录，取 `## 一句话主旨` 标题下的第一段非空文字作为一句话主旨。

## 主旨文件硬规则

1. 写、改、审任何正文前，先读 `story.md`。缺文件时请作者补写。
2. 主旨文件由作者手写与修改。Agent 不得修改 `story.md`，只能在批注或报告里提出建议。
3. 作者改了主旨后，先对照主旨核对并更新骨架的 `thesis`、`frame`、`questions`，再运行 `skeleton story --paper P --ack`。

## 按目标读取

以下链中省略重复的 `python -m marglot skeleton` 和 `--paper P`。MCP 可直接回放 `nextSteps`，已知定位符可直达。

- 写改审前先读 `story` 全文，再用 `show` → `show --section sec:intro` → `zoom --level 3 --block intro-01`。要看句级计划用 `show --section sec:intro --full`，追主场用 `trace --para intro-01`。MCP 的 `view="question"` 和 `view="claims"` 对应两个索引。
- `check --json` → `check --section sec:intro --json` → `check --para intro-01 --json`。核对 `merged_para`、`many_points`、`reread`，按段读原消息。全篇有 error 即退出 1，即使选区没命中。旧解析器用 `check --json --full`。
- 建模板用 MCP `skeleton(action="extract",paper="P")` 看正文目录，同动作加 `section="sec:intro"` 取本节 YAML，或用 `para="intro-01",sentences=true` 取该段指纹和句提示。保存全稿用 `python -m marglot skeleton extract --paper P --sentences > draft.yaml`，勿覆盖人工骨架。
- 统筹用 `blind-pack --out DIR` 分发文件，独立读者只读分配的包。统筹收齐后用一次 `blind-compare --reader R`，多份重复传 `--reader`，MCP 传数组。复查用 `blind-compare --section sec:intro` 或 `blind-compare --para intro-01 --full`，省略 reader 只读已存报告。英文从出包到复查都加 `--lang en`。

## 命令

```bash
python -m marglot skeleton extract --paper P [--doc main] [--section sec:x] [--sentences] > draft.yaml   # 空骨架：节结构、段编号与指纹
python -m marglot skeleton check   --paper P [--json]       # 检查；有 error 退出码 1，没有骨架文件退出码 2
python -m marglot skeleton show    --paper P [--by-question | --claims]    # 结构 / 按问题 / 主张索引
python -m marglot skeleton story   --paper P [--doc main] [--init | --ack]  # 读主旨；--init 由作者新建，--ack 确认已对齐
python -m marglot skeleton zoom    --paper P --level 0|1|2|3 [--block <节ref或段编号>] [--ends]   # 金字塔逐级审读，不给 --block 列出该层全部块与字数
python -m marglot skeleton trace   --paper P --para ID      # 从段与句的 cites 追到主场，同时查看正文直接引用
python -m marglot skeleton refresh --paper P --para ID [--write]  # 并排看现有句级计划和当前切句
python -m marglot skeleton blind-pack    --paper P [--section sec:x] [--lang en] [--out <目录>]   # 只含正文的阅读包
python -m marglot skeleton blind-compare --paper P [--reader reader.json …] [--lang en] [--para ID] [--full]
python -m marglot skeleton dismiss --paper P --para meth-01/2 --reason "前句已给出比较条件"
```

- `extract` 会覆盖重定向的目标文件：已有骨架先备份，别直接重定向覆盖。
- `check` 的等级：error（schema、未知词表值、缺 claim、段不存在、主场重复、悬空引用）必须修；warn（骨架过期 `stale`、句数不一致、缺 rel/question 等）应看；info 是“疑点提示”，读过觉得没问题就不用改，更不要为消提示把段落改成八股。
- 遇到 `section_ref_drift`，对照提示中的两个节 ref，核对骨架定位与正文节标签。
- `zoom` 推荐顺序：先看节块号，需全文问答时用 `--level 0 --block 全文` → 逐节 level 1 看段间推进 → 只对有疑点或改动过的段下钻 level 2/3。
- 细读时给三级 `zoom` 加 `--ends`，按原句顺序看各句首尾。用 `trace --para ID` 核对段与句标的主场和读者能看到的 `\ref` / `\eqref`。
- 盲读：骨架是作者自己写的，读不出断裂。`blind-pack` 导出不含任何骨架内容的阅读包（大稿用 `--out` 分块，每块派一个读者），读者（没看过骨架的代理或人）按包里的 JSON 模板写 `reader.json`，`blind-compare --reader reader.json` 并排对照并存到 `paper-session/review/skeleton/blind-<doc>.json` 供网页骨架的文本和导图视图叠加显示。`--lang en` 为里程碑英文盲读（投稿前、大改后整体同步英文之后才跑，不每轮跑）。
- 统筹核对中文盲读警告后，可用 `dismiss` 标为误报并写明理由。`--para` 照抄 `check` 的位置，句间断裂用 `meth-01/2`（2 是后一句的编号），“读着散”用 `meth-01`。只有这一条降为 info，显示“误报：理由”。重新载入网页后，文本和导图不再为该条标红。该段正文指纹变化后，标记失效，提示改为“已改，待重新盲读”。再次带 `--reader` 运行 `blind-compare` 会覆盖旧报告和其中的标记。
- 先骨后文：骨架里写 `planned: true` 的段表示尚未成文；与用户确认骨架后再成文，成文后去掉 `planned` 并补指纹。

## 改稿时的用法

**硬规则**：改写某段正文前，先运行 `skeleton refresh --paper P --para ID` 看该段的句级计划。过期就先按新稿刷新计划再改正文，改完再运行同一命令加 `--write`。没有句级计划的段只在需要细排句间逻辑时才生成。

1. 改稿前 `skeleton show --section <节>`（或 `zoom --level 1 --block <节>`）读这一节的问答、承接与各段 claim。
2. 改完 `rebuild`，再 `skeleton check`：`stale` 表示段落正文变了、骨架没跟上，按新正文更新该段的 claim，并换上新指纹（已有句级计划，用 `refresh --write`；仅维护段级时，用 `extract --section <节>` 查看新 `zh:` 值）。
3. 骨架里的观点只设一个主场（`home`），别处用 `cites` 引用，不要在多段重复主张。

## 网页

应用“骨架”（`ui open --app skeleton`）有“主旨 / 文本 / 导图”三个视图：主旨视图显示 `story.md` 全文，作者可在此新建和编辑，骨架待对齐时标签带橙点；文本和导图都可叠加盲读对照，已有中英文结果时可切换。正文段头显示 role 小徽标，下一行淡色显示该段的骨架主张。改了骨架文件后，在文档窗口点更新提示条或重新载入即可刷新。
