# 历史与误操作恢复

GET /api/papers/{pid}/history 返回 events、unavailable，可加 url 只看目标对象。既有来源通过批注索引提供当前可见对话、版本和回复，旧库无法追溯已被覆盖的文字。任务事件记下每次进度、结果和操作人。

POST 同一路径只接受 id 和 action，动作必须在事件 actions 中。undo 撤销，redo 重做，restore 恢复删除。返回新事件的 id、title、ref 和 event。每次操作重新读取列表，旧 ID 不得重复使用。通过 /notes 统一入口完结或重开的正文、视频和 PDF 可撤销。兼容正文旧 PATCH、DELETE、accept 和 reopen。正文编辑只恢复可编辑字段，删除只可恢复仍在未提交轮次、没有编号冲突的普通记录。保留子回复时拒绝删除根记录。已被替换的决策不支持恢复。

每个对象只保留最近一次可逆操作和重做机会。服务端保存快照，比较对象状态、版本和整段历史，执行时来源写锁内再次检查对话，冲突返回 409。旁路事件和原批注分属独立库，不提供跨库崩溃原子性。批注原库始终是事实来源。直接在来源库或旧插件接口更新可使恢复失效，历史操作不可覆盖更新。

扩展使用 ctx.add_history_source(name, scan=scan)。只读 scan(registry,pid) 产生事件字典，包含 id、ref、title、text、action、created（UTC 时间）、author。停用插件后不再调用。可逆操作由批注来源登记 close/reopen，并在数据事务中调用 marglot.activity.guard(history) 比对预期历史。
