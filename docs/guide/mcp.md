# 命令行与 MCP

用 `evidence(action="xref", paper=P, key="fig:arch")` 查一张图的所有被引位置，或用 `para` 查段落引用的对象。详见[双向引用](./crossrefs)。

`system(action="plugins")` → 加 `id` 查单插件及其权限和外部命令。`paper(action="rebuild",paper=P,json=true)` 每文档一行，从 `cache.stats`、`cache.document`、`cache.report` 分别读取统计、文档、含编译和插件字段的回执。

读批注、写批注、追问与接受、提交一轮、导出、回复、重建、标已读，以及遥控已打开的页面（开窗、跳到某一句并高亮、切工作区），既可以在网页上点，也可以由合作者在终端里敲，或由 AI 代理经 MCP 调用。

插件管理只提供查询。修改开关可能让服务执行新命令或写入源码，请由用户在设置或本机命令行操作。MCP 的工具清单在进程启动时生成，变更第三方命令后需重新连接 MCP 服务。

启动 `python -m marglot mcp` 时，Marglot 读取核心命令和已启用插件的命令，按领域生成工具。每个工具用 `action` 选择命令，用 `help` 查询单个动作的参数。插件可以沿用默认映射，也可以[指定领域、动作与指引](../plugins/authoring)。

## 启动

```bash
python -m marglot mcp                         # stdio，配置查找顺序与命令行一致
python -m marglot mcp --config /path/to/config.toml [--repo …] [--state-dir …]
```

服务走标准输入输出（stdio），不监听任何端口。启动时给的 `--config`、`--repo`、`--state-dir` 是之后每次工具调用的默认值，单次调用也可以自己传。只实现 MCP 的工具部分（`initialize`、`ping`、`tools/list`、`tools/call`），不依赖 MCP SDK。

## 接入客户端

客户端在 Marglot 目录之外启动服务时，用 `PYTHONPATH` 指向 Marglot 目录（即含 `marglot/` 包的那一层）。

**Claude Code**：

```bash
claude mcp add marglot -e PYTHONPATH=/path/to/marglot -- python -m marglot mcp --config /path/to/marglot/config.toml
```

或在项目根目录的 `.mcp.json` 里写（Cursor 等使用 `mcpServers` 格式的客户端相同）：

```json
{
  "mcpServers": {
    "marglot": {
      "command": "python",
      "args": ["-m", "marglot", "mcp", "--config", "/path/to/marglot/config.toml"],
      "env": { "PYTHONPATH": "/path/to/marglot" }
    }
  }
}
```

**Codex CLI**（客户端配置文件）：

```toml
[mcp_servers.marglot]
command = "python"
args = ["-m", "marglot", "mcp", "--config", "/path/to/marglot/config.toml"]
env = { PYTHONPATH = "/path/to/marglot" }
```

## 命令与工具

升级后更新客户端白名单、提示模板、skill 和结果解析器，再重连刷新清单。旧名称没有别名。
`default` 预设有 9 个领域、66 个业务动作，`minimal` 少 evidence 和 style。CLI 仍用原命令。

| 旧 MCP 名 | 领域 | action |
|---|---|---|
| `note_*`、export、reply、dedupe | note | list、show、add、edit、delete、accept、followup、export、reply、dedupe |
| `round_*` | round | list、submit |
| `reads_*` | reads | list、mark、unmark |
| `ui_*` | ui | clients、layout、open、goto、workspace、focus、view、close、close-workspace |
| list、rebuild、init_docs | paper | list、rebuild、init-docs |
| doctor、plugins、init_config | system | doctor、plugins、init-config |
| 新增写作倾向 | style | list、show、sources、add、edit、move、delete、lock、promote |
| evidence、skeleton | 各自同名 | 沿用原业务动作，skeleton 另有 flow、blind-step、budget、budget-apply、locks、lock、unlock |

例如旧 `ui_close_workspace(n=2)` 改用 `ui(action="close-workspace",n=2)`。参数用 argparse 的 dest，
如 `state_dir`、`print_format`、`tags`、`paras`、`reader`，后三个为数组。清单只列合并后的字段，
业务动作只接受自己的参数。每组都有无需 paper 的 help，省略 topic 可看启用动作和提供者。
以下是可直接交给 `tools/call` 的 params。

```json
{"name":"note","arguments":{"action":"help","topic":"reply"}}
```

用 `reads(action="mark", paper="my-paper", all=true)` 或命令行 `marglot reads mark --paper my-paper --all` 将当前文档的未读段落和读后有改动的段落标为已读。两者都按双栏视图统计。只标记指定段落时，用 `paras=["intro-01"]` 替换 `all=true`，命令行用 `--para intro-01` 替换 `--all`。

先查 `note(action="list",paper="my-paper")`，选轮加 `round="1"`，按号用 `action="show",id=2`。
结果内如有 `nextSteps`，数组每项都是可回放的 params。局部读取不能判断全篇缺项。AI 新建批注传
`by`（至多 40 字），省略记为 user。根批注的 `awaiting_human` 表示等待作者确认，导出默认跳过这些串。
看 `isError` 判断业务失败，`content[0].text` 是 stdout，非空 stderr 在第二段。带导航的文本查询返回
`{text,nextSteps}`。超出 32 KiB 时 stdout 为空，写入可能已完成，按路径核对，勿自动重试。
用 `limit`、`offset` 翻页。按编号看详情，例如 `reads(action="list",paper=P,paras=["intro-01"])` 取时间和版本指纹，`skeleton(action="show",paper=P,para="intro-01")` 取句级计划。单条仍超限时，用 CLI 直接重定向到普通文件，例如 `python -m marglot note show --paper P --id 241 > thread.json`。
用 `python scripts/mcp_initial_cost.py --config C` 实测工具数、指引、清单和总 UTF-8 字节。

## 写作倾向 {#style}

`default` 启用 `style-memory`。写法只管表达，事实、作者当前要求和明确规则优先。先读论文层，再读全局层，冲突按论文执行。同文只提醒一次。全局跟随运行账号，跨仓库使用。Marglot 不自动提炼批注。

```bash
python -m marglot mcp --paper P
python -m marglot style show --paper P
python -m marglot style list --paper P --scope paper
python -m marglot style sources --paper P --round latest
python -m marglot style sources --paper P --id 12
python -m marglot ui open --app style --paper P
```

- 每次连接从文件读取，`--paper P` 指定启动稿，不代替业务动作的 `paper`。未指定时只取全局。两层合计最多注入前 8 条，超出提示余数。首次选稿、换稿、作者编辑后或有余项时，用 `style(action="show",paper="P")` 取全部。
- `export --paper P --round latest --status open` 的默认路径回执附完整 `writingStyle`。也可指定已提交轮号。必须是全部文档、排除待确认 AI 批注。回退到当前轮、`--print md/json` 和两个导出文件都不附倾向。重建有倾向就给 `nextSteps` 读取入口。没有条目时没有提醒。
- 论文文件为 `<论文>/writing-style.yaml`，全局为 `$XDG_CONFIG_HOME/marglot/writing-style.yaml`，默认 `~/.config/marglot/writing-style.yaml`。使用 `--state-dir D` 时只读写 `D/P/writing-style.yaml` 与 `D/global-writing-style.yaml`。直接编辑文件须相应增加 `rev`，建议在窗口操作。

先用 `style(action="help",topic="add")` 查参数。按 `list` 查版本和重复项，按 `sources` 核对作者原文、回复及是否还有追问。向作者提议并获得明确授权后才写。例如下面的命令与 MCP 参数等价。

```bash
python -m marglot style add --paper P --scope paper --rev 0 --text "比较时先写基线和差值。" --source 12 --source 23 --by M
```

```json
{"name":"style","arguments":{"action":"add","paper":"P","scope":"paper","rev":0,"text":"比较时先写基线和差值。","sources":[12,23],"by":"M"}}
```

每条要有 1–3 个不同的已提交、已有回复的作者批注号。增改需署名，修改可整组替换来源。网页保存自动锁定，解锁只在窗口操作。锁定项不能由 Agent 修改、删除、移动、跨越重排或提升。`promote` 传论文层的 `id` 和 `rev`，须单独确认跨仓库生效。它复制条目，保留本篇原条，两层可独立修改。版本冲突要重读核对。锁限制工具操作，无法隔离同一运行账号。

强烈建议每层不超过 8 条、每条 60 字。条目越多模型越难照做，先提合并或删减方案。超出时网页须再次确认并标黄。仅在作者明确坚持时传 `--over-limit` 或 `over_limit=true`，写后检查 `warning`。硬上限为每层 30 条、每条 200 字，超限整次拒绝。回执仍计入 32 KiB，超限按错误提示核对文件或条目，勿重试写入。

## 证据核验

从 `evidence(action="list",paper=P,doc="main",blind=true,unsigned_by=M,json=true)` 的 paras 选段，传 para 后从 claims 选编号。回放 nextSteps，用相同的 doc 和 blind 按 claim 读原件。按原 PDF 核验并复查完整哈希再签。附录显式传 doc="supp"。来源预览不带 write 或 pdf_search。笔记按键只读取 `action="refnote",op="list",key=K`，默认 show 在缺篇时会写模板。

- **带 `id` 即更新**：`evidence add --file claim.json --hash <当前哈希> --by S` 或在 `evidence import` 批量条目里同时写 `"id"` 与 `"hash"` 即为更新（不另设 `reanchor` 命令，更新锚点同样用带 `id` 的 `import`）。哈希不符或缺失则整批拒绝；已签名主张若改动进哈希字段，旧签名沿用现有规则自动失效（`stale`）。
- **段落归属与引文比对**：主张省略 `doc` 时仍默认 `main`；`import` 与 `check` 按条目自己的 `doc` 校验，锚点段落不在该文档时明确报“段落 P 不在文档 X 中”（`import` 整批拒绝）。引文比对前先规范化常见 TeX 写法（`\%`、`\,`、`~`、`--`、`---`、`\textsuperscript`/`\emph`/`\textbf` 取内容，`\ref`/`\eqref`/`\cite*` 作短串通配）；仍未命中且含反斜杠时提示按 `evidence para` 显示的文字写。`import` 的引文预检警告按条目自己的 `doc` 判定，不阻止写入，并在最终输出中汇总列出。
- **撤回主张**：`marglot evidence retract --paper P --claim C --hash H --reason R --by S`（MCP：`evidence(action="retract", paper=P, claim=C, hash=H, reason=R, by=S)`）作软删除，保留主张文件与核实历史，在主张上记录 `retracted`（`at`、`reason`、`by`）。`list`、`check` 与网页默认隐藏已撤回主张，用 `list --status retracted` 查看；`xref-orphans` 不计已撤回主张。

### 正文与表格的数据来源 {#data}

启用 `evidence` 和 `evidence-ui` 后，用 `python -m marglot evidence 动作 --paper demo` 或 `evidence(action="动作",paper="demo")`。论文内的 `evidence/data/ID.json` 保存节点，`claims/` 保存用法。无需改 TeX。数据文件和代码仓库在外部，本机 `$XDG_CONFIG_HOME/marglot/roots.toml`（默认 `~/.config/marglot/roots.toml`）按论文 ID 配置，例如

```toml
[demo]
exp = "/path/to/results"
code = "/path/to/code"
```

| 动作 | 用法 |
|---|---|
| `data-list` | 默认中文 main 的段目录。按 `--doc supp --lang zh --para 段号` 查看位置 ID、引文、列和分量。`--status` 可选 `unbound`、`bound`、`preview`、`stale`。`blocking` 统计筛选范围内未登记、预览或失效的位置。 |
| `data-show` | `--id ID` 读单项、完整 rev 和一层输入。`--used-by` 反查直接、间接引用它的主张。 |
| `data-put` | `--file node.json` 预检一项，先登记上游。加 `--write` 写入，更新另传 `--hash 旧rev`。省略 id 时自动分配。 |
| `data-bind` | `--file bind.json` 预检一个数或一格。加 `--write` 生成主张。重绑传 `--claim C --hash 旧主张哈希`。 |
| `data-check` | `--id ID` 只查数据项。`--claim C` 再核对稿件，追加工具记录须同时传 `--write`。复核失败返回非零。 |

五个动作始终限制 32 KiB，列表默认 20 项，`--limit` 最多 50，用 `--offset` 翻页。MCP 参数名用下划线，如 `used_by=true`。先看目录，再按 `nextSteps` 读取。下面三行分别是两个节点和一个绑定的独立文件，替换 SHA 和位置 ID 后使用。

```jsonl
{"kind":"file","id":"scores","root":"exp","rel":"scores.csv","sha256":"完整64位小写十六进制","format":"csv","access":"private"}
{"kind":"value","id":"rate","metric":"成功率","scope":{"stage":"formal","model":"A"},"unit":"1","value":"0.731","op":"select","inputs":[{"ref":"scores","where":{"model":"A"},"column":"rate","rows":1}]}
{"statement":"模型 A 的成功率为 73.1%","bindings":[{"position":"位置ID","ref":"rate"}]}
```

- CSV 的 `where` 为列名与精确值，`column` 取唯一行中的数，JSON 用 `pointer` 取数。也可引用 value 做 `sum`、`mean`、`min`、`max`。`count_eq` 在各输入内用 `rows` 指定预期行数，在 `params` 中用 `uniqueBy` 跨文件去重检查、`require` 检查口径、`column` 与 `equals` 计数。`count_below_median` 按 `group` 分组和 `key` 标识成员，对 `column` 比较 `mean` 与 `median` 两组的均值和中位数，组内用 `prefix`、`size` 和可选的 `where` 选样。
- 文件可用 `producer` 指向 `kind=run` 的节点。登记 `root`、`dir`、上游 `inputs` 和 `steps`。每步写 `repo` 别名、完整 `commit`、相对 `script`、`sha256` 与 `argv`。可用 `manifest` 的 `rel`（相对于数据根）与 `sha256` 固定运行清单。核对目录、清单、指定提交和脚本字节，不执行命令。换盘只改本机映射，随后重验。
- 默认精确比较。浮点可预先声明 `atol` 和 `rtol`，绝对差上限为 `atol + rtol × abs(登记值)`。计数须精确。按稿件精度四舍五入，绑定可指定正数 `scale`，百分号默认乘 100（单位已是 % 时乘 1）。
- 点文中数字或复合格看来源，展开查看选择器、口径和哈希。作者按用途确认、存疑或撤销。登记变化、文件不符、离线或定位冲突会阻止旧确认生效。重读并人工核对后再更新。工具通过只说明所列层级一致，预览值（`scope.stage=preview`）、未登记和断链须在发布前处理。

### 内部引用 {#xref}

正文精简“见第 X 节”“见补充材料表 SY”等跳转文字后，可用 `kind: "xref"` 证据把原句绑定到同一论文另一文档（如 `supp`）或本文档的 `\label`（节、表、图、公式等）或段落编号。主张 `type` 沿用现有的 `"other"`（或按主张性质选现有类型）。

| 字段 | 要求 | 说明 |
|---|---|---|
| `kind` | 必填 | 固定为 `"xref"` |
| `doc` | 必填 | 同一论文的文档 ID，如 `"main"`、`"supp"` |
| `label` / `para` | 二选一（`label` 优先） | 目标 `\label` 名称（如 `"supp:tab-ood"`）或段落 ID |
| `note` | 可选 | 补充说明 |

可直接用 `marglot evidence import --paper P --file xrefs.json --by S` 批量导入 JSON 数组，例如 `xrefs.json`：

```json
[
  {
    "type": "other",
    "doc": "main",
    "anchor": {
      "para": "exp-05",
      "quote": {
        "zh": "在分布外故障工况下，该方法仍保持最低位置误差。"
      }
    },
    "statement": "分布外故障工况的完整对比结果见补充材料表",
    "evidence": [
      {
        "kind": "xref",
        "doc": "supp",
        "label": "supp:tab-ood"
      }
    ]
  }
]
```

- **动态编号与机械检查**：显示编号（如“补充材料表 S3”“第 IV-B 节”）每次按目标文档的当前解析结果动态生成，不写死在主张文件里，增删图表或章节后随构建自动更新。`evidence check` 与网页状态都会检查目标文档与 `label` / `para` 是否存在，缺失时标为“引用目标不存在”。
- **网页跳转**：证据卡片将内部引用显示为 `→ 补充材料表 S3` 等可点项，点击后在 Marglot 内打开或聚焦目标文档并跳到对应段落。
- **孤立标签反查**：用 `marglot evidence xref-orphans --paper P --doc supp [--from main] [--json]`（MCP：`evidence(action="xref-orphans", paper=P, doc="supp", from_doc="main", json=true)`）检查目标文档里带 `\label` 的节、表、图（不计已撤回主张）。结果按三类分开列出（文本输出与 `--json` 均分列，`orphan_count` 只数真正孤立）：
  - `orphans`：真正孤立；
  - `covered_by_parent`：祖先节已被 `\ref` 或 `xref` 指向（节内的表、图按所在节处理，所在节被指向即归入此类）；
  - `covered_by_children`：全部子节均已被指向。

```json
{
  "doc": "supp", "from": "main", "total": 10,
  "referenced": {"ref": 2, "xref": 1, "both": 0},
  "orphan_count": 2,
  "orphans": [{"label": "supp:sec-alone", "kind": "section", "display": "第 S3 节", "para": "s-o-head"}],
  "covered_by_parent": [{"label": "supp:tab-in-parent", "kind": "table", "display": "表 S1", "para": "s-p-tab", "by": "supp:sec-parent"}],
  "covered_by_children": [{"label": "supp:sec-children", "kind": "section", "display": "第 S2 节", "para": "s-c-head"}]
}
```

## 遥控页面 {#ui}

窗口、工作区、跳转与高亮只存在浏览器里。`ui` 命令经运行中的服务把指令推给已打开的页面（服务端到页面用 SSE），页面执行完应答，命令打印结果 JSON。
服务要先在跑（`marglot serve`；`ui` 命令按各论文状态目录里的 `server.json` 找到它，`--state-dir` 要与服务一致），页面要开着。

`ui open --app` 和 MCP 的 `app` 都填 `ui layout` 返回的 `apps` 中的 ID。`doc`（阅读）、`notes`（批注列表）、`help`（帮助）等 ID 保持不变，中文名只用于显示。例如 `ui(action="open", app="notes")` 打开“批注列表”。

```bash
python -m marglot ui clients                       # 已连接的页面，最近活跃的在前
python -m marglot ui layout                        # 默认发给最近活跃的页面；--client p3k9x2 指定
python -m marglot ui open --app pdf                # 在焦点窗口旁开 PDF
python -m marglot ui open --app doc --paper my-paper --doc supp --lang en  # 阅读 · 补充材料
python -m marglot ui open --app help               # 帮助
python -m marglot ui goto --paper my-paper --para intro-03 --quote "本文提出" --pdf
python -m marglot ui goto --paper my-paper --para intro-03 --sentence 2 --lang en
python -m marglot ui workspace 2 --paper other       # 切到工作区 2 并绑定论文（空工作区开左目录、右阅读）
python -m marglot ui view --window w1 both         # 中英双栏
python -m marglot ui focus --window w3
python -m marglot ui close --window w3
python -m marglot ui close-workspace 2             # 关掉工作区 2 的全部窗口并解除论文绑定（页面上有撤销提示）
```

`ui goto` 返回两边高亮的文字（`{"highlight": {"zh": "…", "en": "…"}}`，对不上句子的一侧为 `null`，只描整段），代理可以据此确认跳对了地方。
经 MCP 调用时参数名同上（`ui(action="goto")` 的 `paper`、`para`、`quote`、`pdf`……）。

- 不给 `client` 时发给最近活跃（键盘、鼠标、切回标签页）的页面；没有页面连接时报“没有已连接的页面”。
- 默认等页面 5 秒（`--timeout` 可改），超时报错；页面执行失败（没有这个段落、不是阅读窗口）时退出码 2，带页面给的原因。
- 指令只有上表这几种，页面只按白名单执行、不执行任意代码；接口与别的写接口一样只接受本机（见[安全与访问](./security)）。

## 安全

MCP 使用启动服务的本机用户权限。`*` 标写入或界面变更，标记不授予权限。按动作和参数授权。
`note.delete`、`round.submit` 和 `note.dedupe(apply=true,yes=true)` 需用户明确确认，正常回复按已授权流程执行。
只能按工具名授权时整组保留确认，勿把旧 note_list 的自动许可迁给 note。
