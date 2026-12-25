# 双向引用

改一张图前，先查正文和补充材料里哪些段落解释了它。改一段文字时，也可以从段落反查它引用的图、表、章节和公式。官方插件 `crossrefs` 只读稿件，不执行 LaTeX，也不改写标签。

## 在阅读窗口中查询

网页默认隐藏双向引用。需要时，在「设置 → 文档显示」勾选「显示双向引用」。它控制段落按钮、窗口菜单和全局搜索中的双向引用结果，只影响本浏览器。AI 通过 MCP 和命令行查询无需打开此开关。

- 点击段落或标题旁的「引用」，查看这一段定义了哪些对象、引用了哪些对象。点「打开定义」跳到目标。
- 从窗口菜单进入「双向引用」，输入 `fig:arch`、图题中的词或 `图 3`。点「被引」列出来源，再点「打开引用段」回到正文。
- 同一段引用两次会记为两次、一段。每条记录附文档、语言、源文件、行列和上下文。没有段号时可以按文件位置查找。

服务端默认预设已开启此插件。如果配置中显式设置了 `[plugins].enable`，请把 `"crossrefs"` 加入原列表，并确认没有在 `disable` 中禁用。重启网页服务并重新连接 MCP。使用全局搜索时，先重建搜索索引。双向引用窗口和下列命令每次都直接查当前源文件。

## 让 AI 核对引用

假设论文 ID 是 `demo`。先按标题找标签，再用文档和语言限定目标，最后回看某一段的全部引用。

```text
evidence(action="xref", paper="demo", key="architecture")
evidence(action="xref", paper="demo", doc="main", lang="en", key="fig:arch")
evidence(action="xref", paper="demo", doc="main", lang="en", para="intro-01")
```

命令行返回相同的 JSON。

```bash
marglot xref --paper demo --doc main --lang en --key fig:arch
marglot xref --paper demo --doc main --lang en --para intro-01
marglot xref --paper demo --status unresolved
marglot xref --paper demo --status ambiguous
marglot xref --paper demo --status unused
```

如果定义已删除，按旧标签可以找到仍在引用它的位置。精确匹配到定义时，`items` 先列定义，再列被引位置。`total` 包含定义，引用次数看定义的 `count`，不同段落数看 `paragraphs`。按段查时，每条已解析引用的 `target` 给出定义。用 `link` 打开对应位置。只要 `next_offset` 有值，就可用它作为下一次查询的 `offset`。每页默认 10 条，最多 30 条。

同名标签按文档和语言区分。按标签查询时，`doc` 和 `lang` 限定定义，结果仍包含经 `\externaldocument` 导入该定义的其他稿件中的引用。按段查询时，两者限定来源。

## 如何判断结果

| 状态 | 含义 |
| --- | --- |
| `unused` / `used` | 在扫描范围内没有找到引用 / 找到明确引用 |
| `unresolved` | 找不到对应定义，需核对拼写和外部文档声明 |
| `ambiguous` | 同一作用域有多个候选定义，无法唯一定位 |
| `resolved` | 引用有唯一目标 |

查询覆盖 Marglot 遍历的正文源文件，识别 `\label`、`\ref`、`\eqref`、`\autoref`、`\cref{a,b}` 等静态命令。忽略注释和常见逐字环境。手写的“图 3”、动态宏展开、条件分支和块内嵌入的共享片段可能漏报或误报。遇到 `warnings` 时，扫描不完整。删除对象前请复核原稿。

按标签查无需编译。按编号查依赖当前文档主 `.aux` 中的编号。若源文件更新，界面会显示「旧编号」，JSON 中的 `number_status` 为 `stale`。重新编译后再按编号核对。
