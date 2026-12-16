# 通用站内链接与命令行

短链接和网页地址指向同一对象。写简报或交接给 Agent 时使用 `marglot:`，交给浏览器时使用本站网页地址。CLI 从当前配置及用户开关所启用的插件目录发现目标，不维护另一份类型清单。

## 先发现，再生成和检查

在 Marglot 源码仓库根目录执行；其他目录可用 `python -m marglot … --config /path/config.toml`。所有子命令都接受 `--config`、`--repo`、`--state-dir`。省略 `--state-dir` 时只读取原位置；指定后按该根目录查批注，缺库会报不可用，不会创建库。

```bash
# 已启用插件当前注册的类型，以及某一类型的路径/查询/片段字段
python -m marglot links list --json
python -m marglot links describe ref --json

# 以 JSON 传目录声明的字段；名称以 list 和 describe 的实际结果为准
python -m marglot links make paper --data '{"paper":"example","doc":"main","para":"intro-01"}' \
  --label '见引言' --base http://127.0.0.1:8790/ --json

# 也可逐字段输入，或从 JSON 文件/标准输入读取整个对象（包含 kind）
python -m marglot links make ref --field paper=example --field doc=main --field bib=Li2024 --json
python -m marglot links make --file link.json --json
printf '%s\n' '{"kind":"paper","paper":"example","doc":"main"}' \
  | python -m marglot links make --file -

# 校验已有链接，并输出同一目标的两种规范形式
python -m marglot links check 'marglot:paper/example/main#intro-01' --json
python -m marglot links check 'http://127.0.0.1:8790/?to=paper/example/main#intro-01' \
  --base http://127.0.0.1:8790/ --json
```

`make` 的位置类型名可省略，此时 JSON 必须含 `kind`。`--data` 与 `--file` 二选一；`--field KEY=VALUE` 可重复，但与 JSON 或其他 `--field` 重复的字段会报错。插件声明之外的参数、无权访问的目标、未知类型均由统一目录拒绝。

普通 `make/check` 输出可直接粘贴的 Markdown。`--json`（或 MCP 调用）返回 `ok`、规范对象 `link`、短链接 `short`、网页地址 `web`、`label` 和 `markdown`。没有 `--base` 时 `web` 是 `?to=…`；有基址时生成完整 HTTP(S) 地址。检查完整地址必须给本站基址，不会访问外站来验证链接。`list --json` 返回 `{"types":[…]}`；`describe TYPE --json` 返回该类型声明，省略 TYPE 则与 list 一样返回全部类型。

失败退出码为 2，错误写到标准错误；`--json` 同时输出 `{"ok":false,"reason":"…"}`。输出受 CLI 公共字节上限约束。命令不打开网页、不播放媒体、不标记已读，也不执行提交、构建或批注状态变更。校验通过只表示当前资源可读，不保存历史副本。

## 当前目录与迁移范围

基础目录提供 `paper`（正文/段落）、`label`（公式、图表或章节）、`note`（批注串）、`round`（批注轮次）、`brief`（简报、字段或决策）。启用 `pdf-view` 时提供 `ref`，路径字段为 `paper/doc/bib`，只读定位论文内已登记的文献 PDF。其他插件新增的类型自动进入目录，CLI 不需增加分支。关闭插件后其类型不再出现在目录中，旧链接仍保留原文，检查会给出不可用原因。

本轮统一注册、CLI、简报链接与文献 PDF；没有将设计稿中的全部窗口类型一次性实现。其他入口以插件实际注册和客户端打开器为准，先运行 `links list`，不要把设计稿中的示例当成当前可用类型。

兼容已有四种短链接 `paper/note/round/brief`，并支持旧网页参数 `?paper=P&doc=main`、`supp=1`、`#p-ID` 与 `#L-zh-key` 经同一目录归一。论文目录别名会解析为正式论文 ID。网页基址必须对应当前部署的协议、主机和路径；外站地址不会当作站内目标。

### 可选视频目标示例

启用并注册 `video-review` 的目标后，`links describe video --json` 会列出路径字段 `paper/version` 和可选查询 `t/note`。先用现有资源命令取得正式 ID，再交给通用目录；CLI 不内置视频特判：

```bash
python -m marglot video list --paper example
python -m marglot video list --paper example --version V
python -m marglot links make video --data '{"paper":"example","version":"V","t":"21.5"}' --json
```

把 `V` 换成查询返回的完整 64 位小写十六进制版本 ID；定位批注时另传查询取得的 `note` ID。若时间和批注同时给出，打开器按批注起点定位。整部视频可不带 `t/note`。插件关闭时目录不包含 `video`，生成会失败；按 `links list` 的当前结果判断可用能力。

## 给写简报的 Agent

1. 用 `links list/describe` 读取当前启用插件的真实声明。
2. 用各资源本身的只读查询得到正式对象 ID，再以 JSON 传给 `links make`，不要用显示编号或文件路径猜目标。
3. 将返回的 `markdown` 写进简报现状、下一步或 `detail`。已拿到链接时可用 `links check` 复查。

旧调用保持可用，输出文字及原 JSON 字段 `kind/url/label/markdown` 保留，另补统一目录的 `link/short/web/ok`：

```bash
python -m marglot brief link --paper example --para intro-01 --label '见引言'
python -m marglot brief link --brief exp-gate-01 --json
```

`brief link` 也是统一目录的客户端，不单独实现目标检查和格式化。新插件类型用 `links make`，无需扩展旧命令的固定选择器。

MCP 提供同一组只读动作：`links(action="list")`、`links(action="describe",kind="ref")`、`links(action="make",kind="paper",data="{…}")`、`links(action="check",raw="marglot:…")`。`data` 为 JSON 字符串，插件新增字段无需变更 MCP 参数清单。

插件开发接口见 [PLUGINS.md](https://github.com/yangtaihong59/marglot/blob/main/PLUGINS.md#通用链接目标)。
