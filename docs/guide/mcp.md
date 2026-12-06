# 命令行与 MCP

Marglot 的一条设计原则：**网页能做的事，命令行和 MCP 都能做**。读批注、写批注、追问与接受、提交一轮、导出、回复、重建，既可以在网页上点，也可以由合作者在终端里敲，或由 AI 代理经 MCP 调用。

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
| `note add --para ID --text …` | `note_add` | 新建批注（可带引文、类别、标签、跨段） |
| `note edit` / `note delete` | `note_edit` / `note_delete` | 修改或删除本轮未提交的批注 |
| `note accept` / `note followup` | `note_accept` / `note_followup` | 接受处理（整串 closed）/ 追问（根批注回到 open） |
| `round list` / `round submit` | `round_list` / `round_submit` | 列出各轮 / 提交当前一轮（与网页“提交”相同：记快照、发出事件） |
| `export` | `export` | 导出批注（加 `print_format: "json"` 直接返回 JSON） |
| `reply` | `reply` | 写回处理状态、回复与署名（单条或批量文件） |
| `rebuild` | `rebuild` | 重新解析（`json: true` 返回统计与同步检查） |
| `dedupe`、`init-docs` | `dedupe`、`init_docs` | 重复批注、生成文档清单 |
| `plugins` | `plugins` | 插件、启用状态与外部命令声明（同 `GET /api/plugins`） |
| 插件命令（如 `evidence`） | 同名工具 | 插件启用时自动出现 |

转换规则：

- 工具名是命令路径用 `_` 连接（`note add` → `note_add`，`init-docs` → `init_docs`）。
- 参数名取命令行参数的 `dest`：`--state-dir` → `state_dir`，`--print` → `print_format`，`--tag`（可重复）→ `tags` 数组。
- 位置参数与必填选项是必填属性；`choices` 成为 `enum`；开关成为布尔值；默认值照抄。
- 返回命令的标准输出；退出码非零时 `isError` 为真，标准错误附在后面。
- `serve` 与 `mcp` 这类长驻命令不暴露。配置里没启用的插件，它的命令也不暴露。

## 安全

MCP 工具与命令行权限相同：以启动它的本机用户运行，写入范围与对应命令一样（批注库、导出目录；`dedupe` 仍要 `apply` 加 `yes` 才合并）。`note delete`、`round submit`、`reply` 会改批注库，建议在客户端里保留这几个工具的调用确认。
