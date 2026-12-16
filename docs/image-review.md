# 图片审阅

`image-review` 是默认关闭的可选插件。启用后在论文工作区的启动器打开「图片审阅」。插件不会扫描任意目录或把图片复制到状态库。请在论文的 `images/` 目录放置原图与 `manifest.json`，例如

```json
{"images":[{"id":"overview","file":"overview.png","title":"方案总览"}]}
```

清单上限 256 KiB、128 项。id 为 1 至 80 位英文字母、数字、下划线或短横线。file 仅接受同一目录内不超过 24 MiB 的普通 PNG/JPEG 文件，检查扩展名与文件头，实际解码由浏览器完成。目录或文件软链接、硬链接、多层路径、远程 URL 和 SVG 均不可用。安全读取需要支持 dir_fd 与 O_NOFOLLOW 的系统。

拖动选择区域，输入意见并保存。点击已有区域或旁边的区域编号可查看对应对话。可以追问、完结、撤回完结。批注按论文、资产编号、内容 SHA-256 隔离。换图后旧记录仍在状态目录的 image-review/notes.sqlite，恢复相同编号与原图内容才能重新查看。旧指纹写入返回 409。

## 公开接口

- GET /api/papers/{pid}/images 列出资产。GET 同路径下的 /{key}/file 和 /{key}/notes 必须携带 fingerprint。
- 框选短链接为 `marglot:image/demo/overview?x=0.1&y=0.2&w=0.4&h=0.3`，左上角为原点，宽高相对整图归一化。可用 fingerprint 固定版本，note 指定批注。窗口「复制链接」会附上所选区域或批注及当前指纹。
- POST /api/papers/{pid}/notes 传 source=image、target={asset,fingerprint}。create 另带 rect={x,y,w,h} 和 text，followup 带 id、text，close 和 reopen 带 id。角色由服务端确定。
- 图片标题登记为 image 检索来源，批注由通用 annotations 来源读取。搜索启用后需显式重建本地索引。当前待回复的图片批注同时进入任务候选，回复不等同手工领取任务的交付或用户验收。
- Agent 通过本地 CLI 查询并回复，使用上次读取的指纹。命令未向 MCP 追加动作。无需启动模型或上传图片。

```sh
marglot image-review list --paper demo
marglot image-review list --paper demo --asset overview
marglot image-review reply --paper demo --asset overview --fingerprint SHA --note ID --text '已检查配色'
```
