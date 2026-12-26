# 处理一轮批注

作者在页面上读稿、写批注，点“提交”结束一轮；处理方导出批注、改稿、逐条回复；作者再打开页面时以上一轮提交时的稿件为基准，标出“本轮修改”。下面 `P` 是论文编号（`python -m marglot list` 列出）。

## 查看批注

先看轮次索引，再选一轮读摘要，最后按批注编号读全文。下面的 `N` 取自索引的 `round`，`ID` 取自摘要的 `id`。

```bash
python -m marglot note list --paper P
python -m marglot note list --paper P --round N
python -m marglot note show --paper P --id ID
```

例如 `note list` → `note list --round 1` → `note show --id 2`。MCP 从 `note(action="list",paper="my-paper")` 开始，依次回放两次 nextSteps。默认优先最近提交的匹配轮，没有则看当前轮。追问按所在轮和 parent_id 找整串。

未指定轮次或选 all 时，筛选只返回命中轮，默认目录含空轮、轮号倒序。`doc_counts` 是全库统计，`open_count` 含 open 追问与待确认项。网页 pending 只数已提交且无需等作者确认的 open 根串。`round list --round N` 查看单轮备注和快照。待确认事项先用 `note list --para P` 选轮核对已有串，需要时才署名新建，按返回 ID 核对并开批注列表。

已读用 `reads list --doc main` → `reads list --para rel-01` 核对时间和版本。mark/unmark 后只读复核，MCP 的 paras 为数组。

## 处理整轮

1. 从索引锁定已提交的 N，导出后按 count 核对文件内 ID，按串看上下文。

   ```bash
   python -m marglot export --paper P --round N --status open
   ```

   - `--round`：整数、`latest`（最近提交的一轮，默认）、`current`（尚未提交的当前轮）、`all`。
   - `--status`：`open`、`replied`、`closed`、`all`（默认）。`--doc <id>` 只导出某份文档（默认全部）。
   - 启用 `style-memory` 时，整轮路径回执的 `writingStyle` 含全部倾向。先读主旨，再核对这些写法。没走整轮导出或切稿时用 `style show --paper P`。未启用就继续原流程。
   - 先看回执的 `count` 和两个路径。文件写到 `<论文>/paper-session/review/exports/`（`--out` 改目录）。小轮直接读 Markdown，大轮按段分批读，最后按编号和总数核对。JSON 另含文档、所在段摘录和批注后段落是否又改过。
   - `note list --paper P --round latest --status open` 包含待作者确认的 AI 批注（`awaiting_human=true`）。导出默认跳过这类批注，加 `--include-ai-notes` 可一并导出。
   - `--print md` 或 `--print json` 在写完文件后打印。超过 32,768 字节时，终端和管道收到空 stdout，退出码为 3。直接按 stderr 中的路径读文件，不要重复导出。
   - Markdown 按文档、按段落分组：所在章节、中英文件与行号、引文、批注内容、已有回复。批注编号 `#12` 就是回复时的 `--id`。

2. 先读主旨和骨架，按批注改稿。核对译文、数字、引用和公式后，用 `marglot sync align` 逐段记录，详见 docs/guide/migration.md。
   - 改段前看 `skeleton check --para P` 的 `merged_para`、`many_points`、`reread`。命中的段和批注说“乱、读不顺”的段都从骨架要点出发整段重写，不在原句上加限定语。

3. **重建并编译**：

   ```bash
   python -m marglot rebuild --paper P --compile            # 先按 paper-review.toml 的 build 编译，再重新解析正文
   python -m marglot rebuild --paper P --all --compile      # 这篇论文的全部文档（补充材料等）
   python -m marglot rebuild --all-papers                   # 全部论文
   ```

   `--doc supp` 选文档，`--base <ref>` 指定对比基准，`--json` 输出统计，`builds` 默认启用，编译前核对论文的 `build` 命令。

4. **解析问题自查**：照 `render-tuning.md` 看 `rebuild` 打印的统计，有未识别宏、未解析引用、降级表格、虚线编号就先处理。

5. **回复**：单条与批量。

   ```bash
   python -m marglot reply --paper P --id 12 --status replied --reply "已改为具体数字，英文同步。" --by "Review Assistant"
   python -m marglot reply --paper P --batch replies.json --by "Review Assistant"
   ```

   `replies.json`（条目里的 `by` 优先于 `--by`；也可写成 `{"replies": [...]}`）：

   ```json
   [
     { "id": 12, "reply": "已改为具体数字，英文同步。" },
     { "id": 13, "declined": true, "reply": "这里保留原表述，理由是……", "by": "Review Assistant" }
   ]
   ```

   批量先校验全部条目，任何一条不合法整批不写。回复后，批注从 `open`（待处理）变为 `replied`（待确认）。未采纳时写清理由，单条加 `--declined`，批量在对应条目写 `"declined": true`。网页和 Markdown 会在回复旁标注“未采纳”。

6. **打开批注列表**给用户看：`python -m marglot ui open --app notes --round N --status replied`（见 `ui.md`）。

刚回复不提炼写作倾向。作者接受或追问再改后，复盘相关轮次，或按明确要求单独整理。先提议，获授权才写回，见 `style.md`。

作者在页面上对回复点“接受”（整串变为 `closed`，已完结）或“再改”（追问，根批注回到 open，随下一轮提交）。下一轮从第 1 步重来。

## AI 改完稿写批注给人看

整批各语言稿件改完后，先按渲染和语言同步流程检查。检查通过再执行一次 `python -m marglot sync-reader --paper P`，让打开的阅读窗口更新。中间写入和重建只用于改稿及检查。

AI 主动改动实验、数字或结论，需要作者拍板取舍，或发现改动会影响稿件别处时，给作者留一条批注。每处一条，两三句写清要核对什么、为什么要核对。挂到具体段落，用 `--quote` 引用相关文字，用 `--by` 填写模型名。小改集中汇报即可，批注留给需要作者判断的地方，避免复述 diff。

```bash
python -m marglot note add --paper P --para exp-02 --quote "对照组使用相同的训练集" \
  --text "新增对照组只统一了训练集。请确认是否也要统一采样次数，这会影响附录表格的比较口径。" \
  --by "Review Assistant"
```

卡片会显示署名和“待确认”。作者点“再改”写下追问后，按普通待办处理这串批注。

## 其他批注命令

```bash
python -m marglot note list   --paper P [--doc main] [--round all|current|latest|N] [--status open] [--para ID] [--limit N] [--offset M]
python -m marglot note show   --paper P --id 12                    # 对话串（根批注与追问）
python -m marglot note add    --paper P --para intro-01 --text "…" [--doc main] [--quote "…"] [--by NAME] [--category 措辞] [--tag 逻辑] [--also-para ID …]
python -m marglot note edit   --paper P --id 12 [--text "…"] [--quote "…"]     # 只能改本轮未提交的
python -m marglot note delete --paper P --id 12                    # 只能删本轮未提交的
python -m marglot note accept --paper P --id 12                    # 接受处理，整串 closed
python -m marglot note followup --paper P --id 12 --text "…"       # 追问，根批注回到 open
python -m marglot round list  --paper P [--round N]
python -m marglot round submit --paper P [--note "…"]              # 与网页“提交”相同：记 HEAD、同步点与稿件快照，开始新一轮
python -m marglot reads list|mark|unmark --paper P [--doc main] [--para ID …]   # 已读（与网页“标为已读”同一份记录）
python -m marglot dedupe --paper P                                 # 只读：列出疑似重复批注
python -m marglot dedupe --paper P --apply --yes                   # 用户确认后才合并：每组保留最小编号，先备份
```

- `note list` 指定轮号、`latest` 或 `current` 后，默认每页列 20 条摘要，正文只留前 60 字。继续处理时保持筛选条件，用 `offset` 加本页 `annotations` 条数作为下一页 `--offset`，直到达到 `matched` 或遇空页。先收齐编号再改状态，避免翻页漏项。用 `note show --id ID` 读整串，用 `round list --round N` 查该轮快照。
- `note add --tag` 可选：措辞、逻辑、数据核对、删减、引用；`--category` 可选：措辞、内容、数字、图表、引用、删改、其他。
- 批注的轮次按论文计，一次提交覆盖这篇论文的全部文档。
- 对比基准默认 `last-round`（上一轮提交时的稿件）：页面上“本轮修改”恰好是上一轮批注之后的改动。

## 经 MCP

批注用 note，提交用 round.submit，重建用 paper.rebuild，遥控用 ui。导出、回复和去重分别用 note.export、note.reply、note.dedupe。按动作授权，仅能按组授权时保留确认。先看 `isError` 和第二段 stderr，超限时写入可能已完成。超长单串用 CLI 重定向到普通文件。导出打印用 `print_format`。
