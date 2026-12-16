# 任务与人工验收

日常在对话中交代工作，Agent 用一份简报更新进度和结果。需要选择时加决策卡，用户无需新建或领取任务。既有正式任务保留原来的交付和验收流程。

简报看板可通过 GET /api/papers/{pid}/tasks?formal=true 只读当前论文的正式任务，包括明确建立的记录和已经领取或操作过的批注待办。未进入任务流程的普通批注不会出现在这里。关联简报的任务使用 ref.kind=brief 和 ref.identity.brief，字段、决策等锚点仍在 ref.anchor 中。简报是全局的，任务只查询当前论文。按编号精确关联，不用同名标题猜测，不在浏览时复制记录。查询失败时应显示错误，不能推断为没有任务。

GET /api/papers/{pid}/tasks 汇合批注待办与已登记的独立任务。仅浏览不会写入记录。POST 同路径提交 action。创建用 create 加 title，可传 ref 或 url、type、priority（1 到 3，3 最高）、assignee。route 用 type 和 assignee 设置自动分配，空值取消。默认手动领取，自动分配仅填写负责人，不启动进程或发送消息。

除 create 和 route 外，操作须传 id 和当前 revision。已有人领取或版本落后返回 409。claim 要求 assignee，默认 1800 秒租期，可传 lease_seconds，progress 更新进度并续期。超时可重新领取。block 标记受阻，pause 暂停，resume 回到待领取，cancel 取消。submit 须有 text 或 artifacts 对象引用数组，等待用户 confirm 或 revise。确认后可 reopen。批注完结不等于任务验收。来源待办首次操作后独立持久化。

本地 Agent 通过 CLI 或 MCP 领取和提交，不能代替用户确认。先查看最新版本号。

```sh
marglot tasks list --paper demo
marglot tasks show --paper demo --id ID
marglot tasks claim --paper demo --id ID --revision 1 --assignee alice
marglot tasks progress --paper demo --id ID --revision 2 --assignee alice --progress 50
marglot tasks complete --paper demo --id ID --revision 3 --assignee alice --text 已核对
```

MCP 使用 system 的 tasks 动作，传 paper 和可选的 data 字符串。省略 data 列表查询。data 示例为 `{"action":"claim","id":"ID","revision":1,"assignee":"alice"}`。任务与历史在论文状态目录 workspace/activity.sqlite 中，旧批注库原样保留。
