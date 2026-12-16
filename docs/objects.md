# 对象目录

GET /api/objects 列出当前可用的链接类型。GET /api/objects/resolve?url=… 解析短链接或同站网页地址。POST /api/objects/resolve 接收下列对象，带 X-Paper-Review 请求头。

```json
{"kind":"pdf","identity":{"paper":"demo","doc":"main"},"version":{"policy":"latest"},"anchor":{"lang":"en","page":"2"}}
```

返回 ok、status、ref、link、short、web、title、preview、capabilities 和 relations。失败时检查 reason 和 status。disabled 表示未知或禁用，invalid 为格式错误，missing 为目标不存在，stale 为版本不可用，ambiguous 为定位歧义，unavailable 为暂时无法读取。解析不注册文件、不创建摘要任务、不执行写入动作。

插件用 ctx.add_link 登记。identity 取路径参数，anchor 取查询字段和片段，version_field 从两者独立出来。版本策略 latest 跟随当前内容，pinned 的 id 为明确指定的版本字段值。可传 describe_object(registry, link) 提供只读标题、预览、能力和关联对象。旧链接继续有效。统一批注项和待办增加 ref，target 仍用于写入。

- doc/P/D 打开文档。paper/P/D#段号、label/P/D/标签、round/P/N、brief/B#dec-ID 保持原意。note/P/N?reply=R 要求子回复属于该对话。
- pdf/P/D?lang=en&page=2 打开稿件。ref/P/D/B 打开文献。均可传 note 定位批注或摘录，可传 fingerprint 固定版本。文献还可传 claim 指定关联主张。未能唯一定位时不跳到旧坐标。
- video/P/V?t=1.5&end=4 打开指定版本的区间。note 指向该版本的视频批注。skeleton/P/D#段号、evidence/P/D/C 分别打开骨架段和证据主张。

## 定位验证与边界

`tests/test_objects.py` 与 `tests/test_links.py` 用独立示例覆盖正文编号、章节、公式、图、表、骨架段、证据主张、简报摘要和决策、轮次与对话、文献与稿件 PDF、视频区间及旧问号地址。正文标签使用语言和 LaTeX label，骨架使用段号。简报支持现有行 ID（含 field-summary 和 dec-ID），无需建立新的决策表。来源没有登记的层级，如骨架任意字符位置，不能作为公开锚点。视频播放链接检查时间顺序和版本，不解码验证媒体总时长。PDF 换版以原件指纹和可唯一定位的摘录为准。没有版本字段的类型只接受 latest。
