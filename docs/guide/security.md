# 安全与访问

Marglot 是单人、本机使用的工具，不是面向公网的多用户服务。它的安全边界很简单：只让本机访问，只读稿件，只写自己的数据目录。这些规则由基座插件 `access-loopback` 执行，它必须启用，关掉时服务拒绝启动。

## 只监听回环地址

`serve` 只接受 `127.0.0.1`、`localhost` 或 `::1` 作为监听地址，写成其他地址会直接拒绝启动。远程使用请走 SSH 端口转发（见[快速开始](./quick-start#remote)），**不要把服务直接暴露到公网**。

## Host 白名单 {#allowed-hosts}

即使只监听回环，恶意网页也可能借 DNS 重绑定把自己的域名解析到 `127.0.0.1` 来访问服务。为此 Marglot 检查每个请求的 `Host` 头，默认只接受回环名。

如果你确实要经私网反向代理（例如内网的 nginx 或其他私网代理）访问，用环境变量显式放行代理使用的主机名（不含端口，逗号分隔）：

```bash
MARGLOT_ALLOWED_HOSTS="myhost,myhost.example.internal" python -m marglot serve --paper my-paper
```

其他主机名仍然拒绝。旧变量名 `PAPER_REVIEW_ALLOWED_HOSTS` 仍然有效。

## 写请求头

所有写操作（新建批注、提交一轮、标记已读等）都必须带请求头 `X-Paper-Review: 1`。浏览器的跨站表单和简单请求带不了自定义头，这样可以挡住跨站请求伪造。页面自己的脚本会自动带上；用脚本调接口时记得加。

## 界面遥控

命令行 `ui …`（及对应的 MCP 工具）经服务把指令推给已打开的页面。遥控接口 `/api/ui/…` 与别的接口一样受 Host 白名单与写请求头约束，
下发的只能是白名单动作（读布局、开窗、跳到段落或句子、切工作区、聚焦、关窗、切视图），参数都是数据，页面只按同一张表执行，不执行任意代码。

## 读写范围

- 论文只来自配置里的显式登记或仓库根目录的自动发现；文档路径限定在论文目录内，图片只按解析时登记的编号提供，静态文件只来自 `static/`。不接受任意路径。
- 稿件源文件、构建产物和 Git 工作区一律**只读**。写入只发生在 `<论文>/paper-session/review/`。
- 例外都要你主动触发：
  - 提交一轮时，在稿件仓库写一个 `refs/paper-review/<论文目录>/round-<轮>` 引用保存稿件快照（不碰 `.git/index`，不随普通 push 推送）；
  - `init-docs --write` 写 `paper-review.toml`；
  - 页面上点未识别标记选择处理方式时，改写该论文 `paper-review.toml` 的 `[render]` 里那一行（见[渲染规则](./render-rules#menu)）；
  - 启用 `builds` 插件并点“编译并解析”（或 `rebuild --compile`）时，按 `paper-review.toml` 声明的命令编译。命令以参数列表执行、不经 shell，可执行文件要在白名单里。**只对自己信任的稿件仓库启用 `builds`**；
  - 启用 `evidence` 插件后，[数据来源](./mcp#data)只读本机根映射内的文件和固定 Git 版本。仅为可信论文配置所需目录。数据节点及命令参数不要写本机绝对路径或凭据。CLI 和 MCP 的 data-put、data-bind 加 write 才写论文的 evidence/data 和 evidence/claims。作者在网页上决定或工具记录检查结果时，追加写入 `<论文>/evidence/attestations.jsonl`。
  - 启用 `block-edit` 插件后，在页面里按块编辑源码并保存时，把这一块写回原 `.tex` 文件（只替换这一块的行区间，临时文件 + 改名原子写入）。只写论文目录内、本文档经 `\input` 实际引用的 `.tex`，带 `X-Paper-Review` 头，磁盘上这一块已被改过时拒绝（见[按块编辑源码](./block-edit)）。不提交 Git。

## 外部命令

所有外部命令（git、pdfinfo、pdftoppm、pdftotext、latexmk、同步脚本，以及 MCP 服务运行命令行命令的子进程）都只经一个入口执行：参数必须是列表、不经 shell、标准输入为空、必须给超时，可执行文件必须由调用它的插件事先声明。未声明的命令会被拒绝。`GET /api/plugins` 列出每个插件声明的命令和最近 30 次调用记录（包括被拒绝的）。

插件作者需要遵守的约定见[插件作者指南](../plugins/authoring#run-tool)。
