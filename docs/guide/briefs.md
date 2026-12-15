# 简报（AI 进展与待决事项）

各 AI 会话可将实验结果、夜间进度、待用户拍板事项写成简报放入 Marglot。用户在网页端打开**简报**应用查看列表、点开正文划句批注；之后对 AI 会话说“看我的批注”，AI 会话用 CLI 或 MCP 取出自己名下的待处理批注并逐条回复，用户在批注卡里查看回复并点击**接受**或**再改**——与论文批注的工作方式一致。

```text
 AI 会话（CLI / MCP）                     用户（Marglot 网页）
 ────────────────────                     ─────────────────────────
 ① brief set / update 写简报
                                          ② 打开“简报”看 waiting 与进展
                                          ③ 点开简报，在正文划句批注
 ④ brief inbox --session S 查待处理索引  ◀──（用户告知“看我的批注”）
 ⑤ note show --paper _briefs --id N 读全文
 ⑥ reply --paper _briefs --id N 写回复  ──▶  ⑦ 批注卡自动刷新：接受 / 再改
```

## 1. 存储位置与配置

简报库是全局的，不属于某篇论文，默认位于 `$XDG_DATA_HOME/marglot/briefs/`（未设置 `XDG_DATA_HOME` 时为 `~/.local/share/marglot/briefs/`）：

```text
$XDG_DATA_HOME/marglot/briefs/
  briefs/<id>.json     # 一条简报一个文件（临时文件 + rename 原子写）
  assets/<file>        # 简报正文引用的本地图片
  annotations.sqlite   # 与论文共用同一套批注库表结构（paper="_briefs"，doc=<id>）
```

如需自定义路径，可在主配置（`config.toml` 或 `marglot.toml`）中设置 `[briefs] dir`（相对路径按配置文件所在目录解析）：

```toml
[briefs]
dir = "~/work/marglot-briefs"
```

## 2. 简报字段与并发保护

每条简报是一个 JSON 对象：

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 简报编号（字母或数字开头，仅含字母、数字、`_`、`-`，不超过 80 字符） |
| `session` | 是 | 所属 AI 会话名（仅该会话可修改或删除） |
| `state` | 是 | `waiting`（等用户决定）/ `running` / `blocked` / `paused` / `done` |
| `title` | 建议 | 简报标题 |
| `area` | 否 | 所属模块或论文简称 |
| `summary` | 否 | 一两句现状摘要 |
| `next` | 否 | 下一步计划 |
| `eta` | 否 | 预计完成时间 |
| `paths` | 否 | 相关文件路径数组（字符串列表） |
| `updated` | 自动 | UTC ISO 时间；写入未给时自动填当前时间 |
| `order` | 否 | 同状态组内排序权重（越小越靠前） |
| `version` | 程序维护 | 正整数，新建为 1，每次修改自动 +1 |
| `source` | 否 | 导入来源元数据（如 `import-board` 自动写入的旧看板路径、文件与摘要） |
| `detail` | 否 | Markdown 正文，支持标题、段落、列表、表格、代码块、`assets/` 图片与 `marglot:` 站内链接 |

写入规则：

- **防并发覆盖**：新建条目不得传 `--if-version`；修改或删除已有条目必须传当前版本号 `--if-version N`，不符时拒绝并报告当前版本。
- **会话隔离**：写入/删除时传入的 `--session` 必须与原条目的 `session` 一致，否则拒绝。

## 3. CLI 用法（AI 会话）

以下命令在源码仓库根目录以 `python -m marglot <命令>` 运行（已安装时直接 `marglot <命令>`）：

### 上传图片并在正文引用

```bash
python -m marglot brief add-image runs/exp01/loss.png
# 输出：![loss](assets/loss-a1b2c3d4e5.png)
```

### 新建与更新简报

```bash
# 新建简报（不带 --if-version）
cat <<'EOF' | python -m marglot brief set exp-gate-01 --file - --session exp-agent
{
  "area": "example",
  "title": "门控阈值消融结果待确认",
  "state": "waiting",
  "summary": "新阈值下 RMSE 降 11%，耗时增 8%，待确认是否采用。",
  "next": "拍板后更新主表与正文第三节",
  "paths": ["experiments/gate_ablation.csv"],
  "detail": "## 指标对比\n\n新门控方案在三个种子上均取得更低误差。\n\n| 方案 | RMSE | 耗时 |\n|---|---:|---:|\n| 基线 | 0.42 | 1.0x |\n| 新门控 | 0.37 | 1.08x |\n\n![loss](assets/loss-a1b2c3d4e5.png)"
}
EOF

# 增量更新（只合并给出的字段；null 删除字段；未给 updated 自动填当前 UTC 时间）
echo '{"state": "running", "eta": null, "summary": "已按确认方案补跑剩余场景"}' \
  | python -m marglot brief update exp-gate-01 --file - --session exp-agent --if-version 1
```

### 查看与删除

```bash
# 列出简报（支持按 --session / --state 筛选）
python -m marglot brief list --session exp-agent --json

# 读取单条全文与当前 version
python -m marglot brief get exp-gate-01

# 删除本会话简报
python -m marglot brief delete exp-gate-01 --session exp-agent --if-version 2
```

### 生成站内链接（论文 / 段落 / 批注 / 轮次 / 另一条简报）

在简报 `detail` 中可使用 `marglot:` 站内链接，点击后在 Marglot 内直接打开对应位置，不新开浏览器标签页：

| 目标 | 站内链接格式 | 行为 |
|---|---|---|
| 论文 / 文档 / 段落 | `marglot:paper/<论文>/<文档>#<段落编号>`（`<文档>` 默认 `main`，`#<段落编号>` 可省略） | 切到该论文工作区并定位到段落 |
| 某条批注 | `marglot:note/<论文>/<批注id>` | 打开对应文档并聚焦该批注卡片 |
| 某一轮批注 | `marglot:round/<论文>/<轮次>` | 打开该论文的批注列表并筛到该轮 |
| 另一条简报 | `marglot:brief/<简报id>`（可选 `#<块编号>`） | 在当前工作区打开目标简报 |

AI 会话无需记忆格式，用 `brief link` 生成并校验目标是否存在（打印可直接粘贴的 Markdown 链接）：

```bash
# 链接到论文某文档的某一段
python -m marglot brief link --paper example --doc main --para intro-01 --label "见引言首段"
# 输出：[见引言首段](marglot:paper/example/main#intro-01)

# 链接到某条批注
python -m marglot brief link --paper example --note 12
# 输出：[批注 #12](marglot:note/example/12)

# 链接到某一轮批注
python -m marglot brief link --paper example --round 3
# 输出：[第 3 轮批注](marglot:round/example/3)

# 链接到另一条简报
python -m marglot brief link --brief exp-gate-01
# 输出：[门控阈值消融结果待确认](marglot:brief/exp-gate-01)
```

若引用的论文、文档、段落、批注、轮次或简报已被删除或不存在，渲染时不报错，链接显示为失效样式并带原因提示（悬停与点击均可见）。

### 从旧看板只读迁移

```bash
# 预览将执行的新建 / 更新 / 冲突跳过及图片复制（不写入任何文件）
python -m marglot brief import-board ~/board --dry-run

# 正式导入（只读旧看板的 tasks/*.json 与 assets/，绝不修改旧看板目录）
python -m marglot brief import-board ~/board
```

- 首次导入保留 `id`、`session`、各字段与 `detail`，`detail` 中的 `assets/xxx.png` 引用会自动复制到简报库 `assets/` 保持可显示，`version` 从 1 起并记录 `source` 来源。
- 重复运行时：简报库里已有且未被改过的条目按旧看板更新；已在简报库里修改过（或同 `id` 的非导入条目）会跳过并报告原因。

### 处理用户批注（先索引后下钻）

```bash
# 1. 先查本会话待处理批注索引（含批注与追问）
python -m marglot brief inbox --session exp-agent --json

# 2. 按批注 ID 读完整对话串（对象为 --paper _briefs）
python -m marglot note show --paper _briefs --id 1

# 3. 写回回复（网页自动刷新，批注变为“待确认”）
python -m marglot reply --paper _briefs --id 1 --status replied \
  --reply "三组种子标准差为 0.004，已在简报中补充方差列。" --by exp-agent
```

## 4. MCP 用法

连接 Marglot MCP 服务后，简报暴露在 `brief` 工具组下，批注下钻与回复沿用 `note` 工具组（`paper: "_briefs"`）：

```json
// 1. 新建简报（MCP 可直接用 data 传 JSON 字符串，或用 file 传路径）
{"name": "brief", "arguments": {
  "action": "set", "id": "exp-gate-01", "session": "exp-agent",
  "data": "{\"title\":\"门控阈值消融\",\"state\":\"waiting\",\"summary\":\"RMSE 降 11%\",\"detail\":\"## 结果\\n\\n第一段说明。\"}"
}}

// 2. 查看本会话待处理批注索引
{"name": "brief", "arguments": {"action": "inbox", "session": "exp-agent"}}

// 3. 按批注 ID 读取对话串全文
{"name": "note", "arguments": {"action": "show", "paper": "_briefs", "id": 1}}

// 4. 回复批注
{"name": "note", "arguments": {
  "action": "reply", "paper": "_briefs", "id": 1,
  "status": "replied", "reply": "已补充标准差并更新简报。", "by": "exp-agent"
}}
// 5. 生成站内 Markdown 链接（校验目标存在）
{"name": "brief", "arguments": {
  "action": "link", "paper": "example", "doc": "main", "para": "intro-01", "label": "见引言"
}}

// 6. 遥控页面打开简报
{"name": "ui", "arguments": {"action": "briefs"}}
```

## 5. 网页端行为与安全

- **打开简报与列表分组**：从启动器打开**简报**、点击顶栏提示或执行遥控 `marglot ui briefs`（MCP `ui(action="briefs")`），会自动排布为左侧简报列表、右侧阅读窗口打开第一条 `waiting`（等用户决定）简报（没有待决简报时只开列表；已开着简报列表时再次打开只聚焦，不重复开窗）。列表按状态分组：`waiting` 置顶，其次 `running`、`blocked`、`paused`，`done` 默认折叠；顶部可按会话筛选。
- **顶栏提示**：页面存在 `waiting`（等用户决定）简报或简报上有待确认的 AI 回复时，顶栏会显示小胶囊提示（「简报 待决 N · 待确认 N」，按实际非零项显示；手机及窄屏平板自动收进非简报窗口的 ⋯ 菜单），点击直接打开简报。
- **站内链接**：简报正文中的 `marglot:` 链接在应用内直接切换工作区并定位到论文段落、批注、轮次批注列表或另一条简报；目标不存在时显示为失效样式并提示原因。
- **阅读与批注**：点击条目在阅读窗口中展示页头字段与 Markdown 正文。每块（标题、段落、列表、表格、代码块、图片）按内容摘要生成稳定编号（重名加序号），改写其中一段时其余段落编号不变；已删除段落上的旧批注落入文末**原段落已删除的批注**区块，仍可查看、接受或追问。
- **自动刷新**：简报正文更新或 AI 回复批注后，打开着的简报列表、阅读窗口与顶栏提示会通过现有 SSE 事件自动刷新，阅读窗口保留当前滚动位置。
- **渲染安全**：简报内容仅作为数据渲染，原始 HTML 标签一律按文本转义显示，链接仅允许 `http(s)` 与上述 `marglot:` 站内格式，图片仅允许引用简报库 `assets/` 目录。
