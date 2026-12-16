# 共用批注接口

使用论文白名单中的编号替换 `{pid}`。旧版正文、视频、稿件 PDF 和文献 PDF 路由都保留，继续使用原存储、权限及版本规则。

## 只读查询

`GET /api/papers/{pid}/notes` 一次查询全部启用来源。可选参数 `source=doc`、`source=pdf` 或 `source=video` 只查一类。可叠加布尔参数 `pending` 和 `closed`，例如 `?pending=true` 查看全部待处理记录。指定未启用的来源返回 404。

- `sources` 列出参与查询的来源，`capabilities` 按来源列出网页允许调用的动作。若某来源无法读取，`unavailable` 记录名称。
- `items` 每条有 `source、id、target、location、text、history、closed、pending、tasks、actions`。使用来源、目标和编号共同标识记录。按当前记录的 actions 展示可用操作。history 保留来源本身的对话结构。
- 顶层 `tasks` 汇总当前可处理的任务，含 source、target、item、kind、text、status。文献摘要任务的 item 为空。正文和视频依据状态生成待办，PDF 任务另有独立任务编号。单条记录内的 tasks 保留任务历史。
- 正文按根批注列出，history 含根批注和追问。已提交、仍开放且无需先由人确认的对话进入待办。视频按版本保留历史批注，open 进入待办。PDF 仅查询已有旁注库中仍对应当前文件的记录，未打开过的文献不会因此生成摘要任务。稿件换版后使用原句重新定位，无法消歧时不复用旧坐标。

## 调用动作

向同一路径发送 POST，带 `Content-Type: application/json` 和 `X-Paper-Review: 1`。使用 GET 返回的 target，动作参数和原接口一致，直接放在请求顶层。创建时省略 id。成功响应沿用原动作的返回体。

```json
{"source":"doc","target":{"doc":"main"},"action":"create","para_id":"intro-01","text":"请核对这里的数据。"}
```

| 来源 | target | 网页动作 |
| --- | --- | --- |
| doc | doc，默认 main | create、edit、followup、close、reopen |
| video | version | create、reply、revise、close、reopen |
| pdf | 稿件用 lang、doc、fingerprint。文献用 bib、fingerprint，可带 doc、para、claim | create、request、question、agree、locate、close、reopen、edit、delete |

正文和视频的 close 调用原 accept。视频的网页 reply 是用户发言。Agent 身份仍由原本机命令提供，网页不能指定 Agent 作者或代填评价。正文已提交轮次禁止编辑，旧决策被新决策代替后无法重开。PDF 的 fingerprint 取对应阅读器返回的当前 SHA-256，写入旧版本会收到 409。

PDF 的 agree 记录认可。close 完结单条讨论，历史、评价、原文和未完成任务都保留，停止派发相关任务并拒绝新追问及 Agent 回复。reopen 恢复未完成的任务。重复执行相同转换不会重复添加历史。文献摘要、整条主张的签名和其他摘录各自独立。旧数据缺少 closed 时按未完结显示。

## 注册新来源

在插件 setup 中调用 `ctx.add_note_source("example", actions=("create", "close"), scan=scan, dispatch=dispatch)`。名称在当前宿主内唯一。禁用插件即撤下对应来源。无须导入其他插件。

- `scan(registry, pid)` 只读遍历上述 items 字典，source 由宿主填写。不得初始化存储、转换旧数据、创建轮次或派发新任务。独立文档任务可返回 id 为 None 的记录，携带 target、pending、closed、tasks。
- `dispatch(registry, pid, action, key, target, data)` 使用原有业务方法写入并返回结果。key 是批注编号，创建时为 None。data 是移除 source 和 target 后的请求体。宿主检查来源和动作名称，提供者仍须验证目标归属、状态和权限。

### 删除和恢复 PDF 批注

仅在单条批注的 `actions` 包含 `delete` 时提供删除。用户创建的稿件和文献批注可连同回复一起删除，已完结的也可以。Agent 创建的卡片、从证据库投影的引文和无法确认创建者的旧记录不提供删除。

向公共批注接口发送 `{"source":"pdf","action":"delete","id":"批注编号","target":{"doc":"main","lang":"en","fingerprint":"当前文件指纹"},"revision":"这条批注的当前 revision"}`。文献使用对应的 target。批注有新回复或文件换版时返回 409，请刷新后核对。删除后批注及关联任务隐藏，已发布的历史记录保留。通过 `POST /api/papers/{pid}/history` 提交 `{"id":"删除响应中 history_event.id 的值","action":"restore"}` 恢复原对话、定位及任务。撤回后请重新读取 revision。搜索仍沿用显式更新索引机制。

### 编辑 PDF 个人批注

未完结且由用户创建的普通批注在 `actions` 中提供 `edit`。向公共 `/notes` 接口提交 `source: "pdf"`、`action: "edit"`、`id`、`target`、当前 `revision` 和非空 `text`。只更新首条用户留言 `history[0].text`，保留原句、位置、回复和任务。其他人或窗口回复、修改或更换 PDF 后须先刷新再操作。历史记录支持撤销与重做。
