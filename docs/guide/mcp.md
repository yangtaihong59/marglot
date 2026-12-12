# 命令行与 MCP

Marglot 的一条设计原则：**网页能做的事，命令行和 MCP 都能做**。读批注、写批注、追问与接受、提交一轮、导出、回复、重建、标已读，以及遥控已打开的页面（开窗、跳到某一句并高亮、切工作区），既可以在网页上点，也可以由合作者在终端里敲，或由 AI 代理经 MCP 调用。

MCP 工具不逐个手写。`python -m marglot mcp` 启动时遍历命令行的命令注册表（核心命令加上已启用插件登记的命令），把每个命令的参数定义转成 MCP 工具的输入格式；调用工具就是运行对应的命令行命令，返回它的标准输出。所以插件只要登记命令行子命令，就同时有了 MCP 工具，不用写任何 MCP 代码。

## 启动

```bash
python -m marglot mcp                         # stdio；用默认 config.toml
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

**Codex CLI**（`~/.codex/config.toml`）：

```toml
[mcp_servers.marglot]
command = "python"
args = ["-m", "marglot", "mcp", "--config", "/path/to/marglot/config.toml"]
env = { PYTHONPATH = "/path/to/marglot" }
```

## 命令与工具

| 命令行 | MCP 工具 | 作用 |
|---|---|---|
| `list [--json]` | `list` | 论文与各自的文档 |
| `note list` | `note_list` | 列出批注（可按文档、轮次、状态、段落筛选），带轮次与各文档计数 |
| `note show --id N` | `note_show` | 一条批注所在的对话串 |
| `note add --para ID --text … [--by NAME]` | `note_add` | 新建批注，`by` 可填 AI 模型名（最多 40 字），省略时记为 `user` |
| `note edit` / `note delete` | `note_edit` / `note_delete` | 修改或删除本轮未提交的批注 |
| `note accept` / `note followup` | `note_accept` / `note_followup` | 接受处理（整串 closed）/ 追问（根批注回到 open） |
| `round list` / `round submit` | `round_list` / `round_submit` | 列出各轮 / 提交当前一轮（与网页“提交”相同：记快照、发出事件） |
| `export` | `export` | 导出批注，默认跳过请作者确认的 AI 批注，`--include-ai-notes` 可一并导出（MCP 中为 `include_ai_notes: true`） |
| `reply` | `reply` | 写回处理状态、回复与署名（单条或批量文件） |
| `rebuild` | `rebuild` | 重新解析（`json: true` 返回统计与同步检查） |
| `dedupe`、`init-docs` | `dedupe`、`init_docs` | 重复批注、生成文档清单 |
| `reads list` / `reads mark` / `reads unmark` | `reads_list` / `reads_mark` / `reads_unmark` | 已读：列出、标为已读（可多个 `--para`，记下段落内容与读时稿件版本，与网页相同）、取消已读 |
| `ui clients` | `ui_clients` | 已连接的页面：编号、最近活跃时间、当前工作区与论文、形态（见下文“遥控页面”） |
| `ui layout` | `ui_layout` | 页面当前的布局：工作区、窗口树、各窗口的应用与论文 / 文档 / 视图、焦点、可开的应用 |
| `ui open --app …` | `ui_open` | 开窗（与启动器相同） |
| `ui goto --paper P --para ID` | `ui_goto` | 跳到段落或其中一句，高亮中英对应句（`pdf: true` 时 PDF 也跳过去） |
| `ui workspace N` | `ui_workspace` | 切工作区，可绑定论文 |
| `ui focus` / `ui close` / `ui view` | `ui_focus` / `ui_close` / `ui_view` | 聚焦、关闭窗口；文档窗口的中 / 双 / 英视图 |
| `ui close-workspace N` | `ui_close_workspace` | 关整个工作区（全部窗口并解除论文绑定；页面上给撤销提示），返回关掉的窗口数 |
| `doctor` | `doctor` | 环境自检，使用 `--json` 输出结构化结果 |
| `plugins` | `plugins` | 插件、启用状态与外部命令声明（同 `GET /api/plugins`） |
| 插件命令（如 `evidence`） | 同名工具 | 插件启用时自动出现 |

`note_list` 和 `note_show` 的根批注带布尔字段 `awaiting_human`。AI 写的根批注处于 `open` 且没有人写的追问时，该字段为 `true`，网页显示“待确认”。导出工具可用 `print_format: "json"` 直接返回 JSON。

转换规则：

- 工具名是命令路径用 `_` 连接（`note add` → `note_add`，`init-docs` → `init_docs`）。
- 参数名取命令行参数的 `dest`：`--state-dir` → `state_dir`，`--print` → `print_format`，`--tag`（可重复）→ `tags` 数组。
- 位置参数与必填选项是必填属性；`choices` 成为 `enum`；开关成为布尔值；默认值照抄。
- 返回命令的标准输出；退出码非零时 `isError` 为真，标准错误附在后面。
- `serve` 与 `mcp` 这类长驻命令不暴露。配置里没启用的插件，它的命令也不暴露。

## 遥控页面 {#ui}

窗口、工作区、跳转与高亮只存在浏览器里。`ui` 命令经运行中的服务把指令推给已打开的页面（服务端到页面用 SSE），页面执行完应答，命令打印结果 JSON。
服务要先在跑（`marglot serve`；`ui` 命令按各论文状态目录里的 `server.json` 找到它，`--state-dir` 要与服务一致），页面要开着。

```bash
python -m marglot ui clients                       # 已连接的页面，最近活跃的在前
python -m marglot ui layout                        # 默认发给最近活跃的页面；--client p3k9x2 指定
python -m marglot ui open --app pdf                # 在焦点窗口旁开 PDF
python -m marglot ui open --app doc --paper my-paper --doc supp --lang en
python -m marglot ui goto --paper my-paper --para intro-03 --quote "本文提出" --pdf
python -m marglot ui goto --paper my-paper --para intro-03 --sentence 2 --lang en
python -m marglot ui workspace 2 --paper other     # 切到工作区 2 并绑定论文（空工作区开左目录、右正文）
python -m marglot ui view --window w1 both         # 中英双栏
python -m marglot ui focus --window w3
python -m marglot ui close --window w3
python -m marglot ui close-workspace 2             # 关掉工作区 2 的全部窗口并解除论文绑定（页面上有撤销提示）
```

`ui goto` 返回两边高亮的文字（`{"highlight": {"zh": "…", "en": "…"}}`，对不上句子的一侧为 `null`，只描整段），代理可以据此确认跳对了地方。
经 MCP 调用时参数名同上（`ui_goto` 的 `paper`、`para`、`quote`、`pdf`……）。

- 不给 `client` 时发给最近活跃（键盘、鼠标、切回标签页）的页面；没有页面连接时报“没有已连接的页面”。
- 默认等页面 5 秒（`--timeout` 可改），超时报错；页面执行失败（没有这个段落、不是文档窗口）时退出码 2，带页面给的原因。
- 指令只有上表这几种，页面只按白名单执行、不执行任意代码；接口与别的写接口一样只接受本机（见[安全与访问](./security)）。

## 安全

MCP 工具与命令行权限相同：以启动它的本机用户运行，写入范围与对应命令一样（批注库、导出目录；`dedupe` 仍要 `apply` 加 `yes` 才合并）。`note delete`、`round submit`、`reply` 会改批注库，建议在客户端里保留这几个工具的调用确认。
