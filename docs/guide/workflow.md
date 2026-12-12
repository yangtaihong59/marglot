# 一轮审阅

重建时用 `--json` 逐文档看统计，按 `cache.stats` 查异常，按 `cache.report` 查插件字段、编译详情与基准。

Marglot 的工作单位是“轮”。作者在页面上读稿、写批注，然后提交一轮；处理方（合作者，或者一个 AI 代理）用命令行导出这一轮的批注，改稿，逐条回复；作者下一次打开时，页面以上一轮提交时的稿件为基准，标出这一轮改了什么。

```text
 作者（网页）                          处理方（命令行）
 ───────────────                       ─────────────────────────
 ① 对照阅读、写批注
 ② 提交本轮  ──────────────────────▶  ③ export 导出批注
                                       ④ 改中文主稿，同步英文
                                       ⑤ reply 逐条回复，rebuild 刷新
 ⑥ 看本轮修改与回复：接受 / 再改  ◀──
```

## 1. 阅读与批注

- **窗口**：正文、补充材料、PDF、目录、批注、证据都开在平铺窗口里（启动器 `mainMod+Enter` 或顶栏“+”）；点交叉引用在旁边新开窗口看目标。每个工作区放一篇论文。
- **视图**：双栏 / 仅中文 / 仅英文，在文档窗口的标题栏切换，每个窗口各自记。手机首次打开默认仅中文，轻点一段可以“看英文”对照这一段。
- **写批注**：每段右上角有“+ 批注”。先在段落里选中文字再点浮出的“+ 批注”，批注会带上这段引文，引文在正文中高亮。Enter 保存，Shift+Enter 换行，Esc 取消。
- **AI 写给作者的批注**用 `note add --by NAME` 记录模型名（最多 40 字）。卡片和批注总览显示“AI · 模型名”。AI 写的根批注在 `open` 且无人追问时显示“待确认”。点顶栏“待确认 n”可在焦点文档窗口逐条查看，也可在批注总览按“待确认”筛选。
- **跨段批注**：选区从一段拖到另一段可以建一条跨段批注。批注框只有文本框，不另选分类。
- **已读**：逐段“标为已读”，顶栏圆环显示进度；段落之后被改动，会自动回到未读。
- **读后有改动**：标为已读之后又被改过的段按未读计（看起来像“已读丢了”，其实是段落变了），段头有“读后有改动”徽标。顶栏进度旁显示“N 段读后有改动”（手机在底部栏，写作“读后改 N”），点它或在文档窗口按 `i`，逐段跳到这些段并原位展开“标为已读时 → 现在”的差异；看完点差异说明行末的“重新标为已读”（或段头同名按钮），记下当前版本，计数减一。没有“全部重新标为已读”，每段的改动都要看过再确认。
- **离线草稿**：网络断开时批注暂存在浏览器里，顶栏显示“待发送 n 条”，恢复后自动补发；后端按请求 ID 去重，不会重复。

## 2. 提交一轮

点顶栏的“提交批注 (n)”，先弹出提交页：按文档、按段落列出本轮全部批注。确认后：

- 本轮锁定为只读，之后写的批注进入下一轮；
- 记下提交时间、Git HEAD、同步点，以及**稿件快照**：工作区干净时就是 HEAD；有未提交改动时，用临时索引把工作区写成一个提交（不碰 `.git/index`），由 `refs/paper-review/<论文目录>/round-<轮>` 指住，防止被 gc。这些 ref 不随普通 `git push` 推送。

## 3. 导出（export）

先用 `note list --paper my-paper` 看轮次目录。单给文档、段或状态只列命中轮。选轮加 `--round N`，按 ID 用 `note show --paper my-paper --id ID` 读整串。open_count 含追问及待确认项，处理量看导出 count。MCP 可回放 nextSteps，导出回执只引向读取。启用[写作倾向](./mcp#style)时，已提交整轮的 `--status open` 路径回执还会给出完整写法。

```bash
python -m marglot export --paper my-paper --round latest --status open
```

- `--round`：整数、`latest`（默认，最近提交的一轮）、`current`（尚未提交的当前轮）或 `all`。
- `--status`：`open`、`replied`、`closed`、`all`（默认）。
- `--doc <id>` 只导出某份文档；默认全部文档。
- JSON 和 Markdown 默认跳过请作者确认的 AI 批注串。加 `--include-ai-notes` 可一并导出。
- 默认写出 JSON 与 Markdown 两个文件到 `<论文>/paper-session/review/exports/`，标准输出打印路径；`--print md` 会额外打印 Markdown。打印超过 32 KiB 时终端和管道收不到正文，命令退出 3。请按提示读取已写好的文件，勿重复导出。

Markdown 按文档、按段落分组，列出所在章节、中英文件与行号、引文、批注内容和已有回复，适合直接交给处理方；JSON 另含每段摘录与“批注后段落是否又改过”，适合程序处理。

## 4. 改稿

按批注修改**中文主稿**，再同步英文，并更新英文编号行的 `zh=` 指纹。小改动可以直接在页面里改：启用 `block-edit` 插件后，每一块段头有“源码”，见[按块编辑源码](./block-edit)。同步的约定与检查脚本见[稿件组织](./manuscript#paragraph-ids)；启用 `zh-en-sync` 插件后，页面会逐段标出英文是否跟上。

## 5. 回复（reply）

单条回复：

```bash
python -m marglot reply --paper my-paper --id 12 --status replied --reply "已改为具体数字，英文同步。"
```

批量回复：先写一个 JSON 文件，

```json
[
  { "id": 12, "reply": "已改为具体数字，英文同步。" },
  { "id": 13, "declined": true, "reply": "这里保留原表述，理由是……" }
]
```

再执行 `python -m marglot reply --paper my-paper --batch replies.json`。批量回复先校验全部条目，任何一条不合法就整批不写。

作者写批注或点“再改”后，状态为 `open`（待处理）。回复后转为 `replied`（待确认），作者点“接受”后整串转为 `closed`（已完结）。未采纳时，单条加 `--declined`，批量在条目中写 `"declined": true`。网页和 Markdown 都会在回复旁标注“未采纳”。

改完稿后执行 `rebuild` 重新解析（页面也会每 20 秒检查一次稿件变化并提示“重新载入”）：

```bash
python -m marglot rebuild --paper my-paper            # 正文
python -m marglot rebuild --paper my-paper --all      # 这篇论文的全部文档
python -m marglot rebuild --all-papers                # 全部论文
```

`rebuild` 会打印解析统计：段数、对齐数、单侧编号、未识别的宏、未解析的引用、降级的表格、本轮修改数等，是改稿后快速自查的好办法。

## 6. 看改动，接受或再改

作者再打开页面时：

- 每段与**对比基准**比较，中文逐字、英文逐词标出删除（红色删除线）和插入（蓝色），并标“本轮修改 · 中英 / 中 / 英”“本轮新增”“本轮删除”。
- 批注卡片上出现处理方的回复，以及“接受”与“再改”。“再改”会把追问挂在原批注下面形成对话串，原批注回到待处理，随下一轮一起提交。
- 请作者确认的 AI 批注卡片可直接点“接受”关闭对话串，或点“再改”写一条追问。追问提交后，处理方可按普通待办导出和处理这串批注。
- 已提交轮次的卡片可以展开“改前 / 改后”，看这一段在提交时与现在的行内差异。

## 对比基准

“本轮改了什么”取决于和谁比。文档窗口的筛选面板（标题栏漏斗）里可以随时切换基准：最近的同步点、HEAD、任一提交、最近几轮提交时的稿件，或手填一个 ref。

默认基准由配置决定：

| 配置 | 基准 |
|---|---|
| `default_base = "last-round"`（推荐） | **最近一轮提交批注时页面上的稿件**：依次取该轮的稿件快照、提交时的 HEAD、同步点；都不可用时退回自动规则并在页面上说明原因 |
| 未配置 | 自动取本稿最近的同步点；没有时用 HEAD |
| 任意 ref，如 `default_base = "v1-submitted"` | 固定和这个 ref 比 |

推荐 `last-round`：这样“本轮修改”恰好就是上一轮批注之后的改动。

## 其他命令

```bash
python -m marglot list [--json]                         # 论文与各自的文档
python -m marglot note list --paper my-paper [--status open]          # 批注（JSON）
python -m marglot note add  --paper my-paper --para intro-01 --text "…" [--quote "…"] [--by NAME]
python -m marglot note followup --paper my-paper --id 3 --text "…"     # 追问；accept 接受处理
python -m marglot round submit --paper my-paper [--note "…"]          # 提交一轮（与网页相同）
python -m marglot dedupe --paper my-paper               # 只读：列出疑似重复的批注
python -m marglot dedupe --paper my-paper --apply --yes # 确认后合并：每组保留最小编号，先备份
```

网页上的批注与轮次操作都有对应命令（`note list|show|add|edit|delete|accept|followup`、`round list|submit`），MCP 选 note 或 round 并传 action，导出和回复分别用 note.export 和 note.reply，见[命令行与 MCP](./mcp)。

`note add` 省略 `--by` 时使用作者名 `user`，表示人写的批注。`note list` 和 `note show` 用根批注的布尔字段 `awaiting_human` 表示是否需要作者确认 AI 批注。

`dedupe` 默认只读，`--apply` 必须同时加 `--yes` 才会执行，执行前在批注库同目录留一份备份。
