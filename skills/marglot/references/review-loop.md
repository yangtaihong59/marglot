# 处理一轮批注

作者在页面上读稿、写批注，点“提交”结束一轮；处理方导出批注、改稿、逐条回复；作者再打开页面时以上一轮提交时的稿件为基准，标出“本轮修改”。下面 `P` 是论文编号（`python -m marglot list` 列出）。

## 流程

1. **导出**这一轮待处理的批注：

   ```bash
   python -m marglot export --paper P --round latest --status open --print md
   ```

   - `--round`：整数、`latest`（最近提交的一轮，默认）、`current`（尚未提交的当前轮）、`all`。
   - `--status`：`open`、`replied`、`closed`、`all`（默认）。`--doc <id>` 只导出某份文档（默认全部）。
   - JSON 与 Markdown 默认跳过请作者确认的 AI 批注。加 `--include-ai-notes` 可一并导出。
   - 不加 `--print` 时写 JSON 与 Markdown 到 `<论文>/paper-session/review/exports/`（`--out` 改目录），标准输出打印路径；`--print json` 直接打 JSON（每条批注带 `doc`、所在段摘录、批注后段落是否又改过）。
   - Markdown 按文档、按段落分组：所在章节、中英文件与行号、引文、批注内容、已有回复。批注编号 `#12` 就是回复时的 `--id`。

2. **改稿**：改中文主稿（`zh/…`）为准，英文同步：数字、引用、公式照源头核对；英文编号行的 `zh=<指纹>` 由同步脚本维护，不要手改（`docs/guide/manuscript.md` 的“同步英文”）。小改动也可在页面“源码”里按块编辑（需启用 `block-edit` 插件）。
   - 改段前看 `skeleton check` 的 `merged_para`、`many_points`、`reread`。命中的段和批注说“乱、读不顺”的段都从骨架要点出发整段重写，不在原句上加限定语。

3. **重建并编译**：

   ```bash
   python -m marglot rebuild --paper P --compile            # 先按 paper-review.toml 的 build 编译，再重新解析正文
   python -m marglot rebuild --paper P --all --compile      # 这篇论文的全部文档（补充材料等）
   python -m marglot rebuild --all-papers                   # 全部论文
   ```

   `--doc supp` 选文档，`--base <ref>` 指定对比基准，`--json` 输出统计，编译需启用 `builds` 插件。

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

6. **打开批注框**给用户看：`python -m marglot ui open --app notes --round all --status replied`（见 `ui.md`）。

作者在页面上对回复点“接受”（整串变为 `closed`，已完结）或“再改”（追问，根批注回到 open，随下一轮提交）。下一轮从第 1 步重来。

## AI 改完稿写批注给人看

AI 主动改动实验、数字或结论，需要作者拍板取舍，或发现改动会影响稿件别处时，给作者留一条批注。每处一条，两三句写清要核对什么、为什么要核对。挂到具体段落，用 `--quote` 引用相关文字，用 `--by` 填写模型名。小改集中汇报即可，批注留给需要作者判断的地方，避免复述 diff。

```bash
python -m marglot note add --paper P --para exp-02 --quote "对照组使用相同的训练集" \
  --text "新增对照组只统一了训练集。请确认是否也要统一采样次数，这会影响附录表格的比较口径。" \
  --by "Review Assistant"
```

卡片会显示署名和“待确认”。作者点“再改”写下追问后，按普通待办处理这串批注。

## 其他批注命令

```bash
python -m marglot note list   --paper P [--doc main] [--round all|current|latest|N] [--status open] [--para ID]   # JSON
python -m marglot note show   --paper P --id 12                    # 对话串（根批注与追问）
python -m marglot note add    --paper P --para intro-01 --text "…" [--doc main] [--quote "…"] [--by NAME] [--category 措辞] [--tag 逻辑] [--also-para ID …]
python -m marglot note edit   --paper P --id 12 [--text "…"] [--quote "…"]     # 只能改本轮未提交的
python -m marglot note delete --paper P --id 12                    # 只能删本轮未提交的
python -m marglot note accept --paper P --id 12                    # 接受处理，整串 closed
python -m marglot note followup --paper P --id 12 --text "…"       # 追问，根批注回到 open
python -m marglot round list  --paper P
python -m marglot round submit --paper P [--note "…"]              # 与网页“提交”相同：记 HEAD、同步点与稿件快照，开始新一轮
python -m marglot reads list|mark|unmark --paper P [--doc main] [--para ID …]   # 已读（与网页“标为已读”同一份记录）
python -m marglot dedupe --paper P                                 # 只读：列出疑似重复批注
python -m marglot dedupe --paper P --apply --yes                   # 用户确认后才合并：每组保留最小编号，先备份
```

- `note add --tag` 可选：措辞、逻辑、数据核对、删减、引用；`--category` 可选：措辞、内容、数字、图表、引用、删改、其他。
- 批注的轮次按论文计，一次提交覆盖这篇论文的全部文档。
- 对比基准默认 `last-round`（上一轮提交时的稿件）：页面上“本轮修改”恰好是上一轮批注之后的改动。

## 经 MCP

`python -m marglot mcp` 把以上命令都暴露成工具（`note_add`、`round_submit`、`export`、`reply`、`rebuild`、`ui_goto` …），参数名取命令行的 `dest`。写批注库的几个工具建议在客户端保留调用确认。
