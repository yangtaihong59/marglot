# 本地搜索（M4）

搜索插件 `search` 在默认预设开启，可显式禁用；只在用户明确构建索引后提供工作区内的中文/英文 SQLite FTS5 搜索。索引位于该工作区 `<state>/search/index.sqlite`，为可重建的派生数据，不替代原始存储。搜索结果均为对象 `ref`，由当前对象目录再检查目标与插件可见性。

## HTTP 与刷新

`GET /api/papers/{pid}/search?q=检索词&type=&source=&status=&assignee=&limit=30` 返回 `items,total,has_more,sources,filters,index`。每项包含 `source,type,title,snippet,ref,status,assignee`；filters 各值是字符串列表。index.status 为 missing、ready、stale，后台构建期间为 building。无索引的 GET 不创建目录或数据库；空查询返回首屏及筛选项。limit 为 1–100，最多查询 1001 个候选，has_more 提示继续收窄查询。

`POST /api/papers/{pid}/search/rebuild` 需原有 `X-Paper-Review:1` 写入保护，只更新派生索引。返回 `{status,count,unavailable}`。来源异常单独隔离，清除该来源陈旧索引且只公开来源名，不公开内部异常或路径。查询不会自动打开 PDF 阅读器、抽取文件、执行模型或派发任务。

中文按汉字与双字分词，英文使用 unicode61；查询是文字而非任意 FTS 表达式。筛选使用精确匹配。每工作区独立索引，不将简报或其他论文内容复制进当前论文。

## 已接入来源与边界

- 中英正文：宿主渲染段落的可见文本；正文链接定位段号。
- 参考文献：已构建文档的登记元数据。没有 PDF 也可搜索，导航到所属文档。
- 批注及回复：公共 notes 索引中可见来源，包含正文、PDF、视频；版本和开关由对象目录验证。
- PDF：显式建索引时按物理页读取可提取的本地稿件和文献文字层，也覆盖已持久化摘录和摘要。无 OCR、网络或阅读任务，受版本与插件开关约束；GET 查询仅消费已建索引，不触发提取。
- 骨架：论文内登记文件；简报及决策：只在简报工作区；任务和历史：公共 tasks/activity 接口。
- 视频字幕：没有假定隐式 ASR。可在论文设置 `search_subtitles` 显式登记论文内 `.json` 清单，内容为 `[{"version":"视频SHA","start":1.5,"text":"字幕"}]`；对象目录再次验证版本。视频批注来自公共 notes。

`round.submitted` 和宿主支持时的 `activity.changed(pid, change)` 将内存索引标为 stale；其他私有 CLI/外部文件变更目前需显式重建。正文使用只读构建签名检查变化，隐藏旧命中并提示重建。其他未声明签名的来源在重启后不能推断外部变化，因此调用方应在外部修改后重建。没有后台扫描和静默任务。用户显式构建可在后台执行，不派发 Agent 任务。

## 插件注册

沿用唯一 PluginHost 注册框架；插件关闭即隐藏其来源，查询旧索引也不会恢复它。

```python
def setup(ctx):
    def scan(registry, pid):
        # 只读本插件已拥有的记录，不发模型请求、不创建待办。
        yield {"key":"stable-id", "type":"specimen", "title":"标题",
               "text":"待检索文字", "status":"open", "assignee":"agent1",
               "ref":{"kind":"doc", "identity":{"paper":pid,"doc":"main"},
                      "version":{"policy":"latest"}, "anchor":{}}}
    ctx.add_search_source('specimens', scan=scan)
```

可选 `scan.stamp(registry,pid)` 返回只读 JSON 稳定签名；变化时隐藏该源旧命中并提示重建。已收到变更事件的索引在重建前隐藏全部旧命中。

来源最多 50000 条、单条文字最多 100 万字符。key 在来源内稳定且唯一。新类型不需要修改核心列表。变更提交后可以通过公开宿主事件标记失效；尚未接入事件的写入方负责提醒重建。接口不接收任意文件路径或 shell 命令。

验收：`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q tests/test_search.py`，使用合成稿件、真实 SQLite FTS5、实际插件注册/对象目录、隔离状态和 HTTP，不访问真实论文。

## 性能与后台构建

首屏可用 `GET /api/papers/{pid}/search?metadata=true` 读取索引状态及已启用来源的完整索引筛选项，不解析结果对象、不提取 PDF、不写文件；返回 `items:[]`。普通空查询仍返回原有首屏结果。元信息筛选是已建索引的目录，实际查询仍逐项验证对象版本和可见性。

`POST /api/papers/{pid}/search/rebuild?background=true` 显式启动进程内后台构建，返回 `status,completed,total,source?`；`GET /api/papers/{pid}/search/status` 只读轮询进度，完成后含 `count,unavailable,changed,removed,reused_sources`，失败返回安全原因并可重试。同工作区合并重复后台请求，跨工作区后台提取串行执行。原同步 POST 保持兼容。后台工作只更新派生索引，不创建批注、阅读待办或任务；进程退出可中断，旧索引保留，重新启动后需重新显式构建。

重建比较旧索引记录，只更新变化的 FTS 行。PDF 页文本随派生索引持久化：无变更直接复用，单文件变化只抽取该文件；文件版本 stat 含 mtime、size、ctime、inode，再以指纹验证内容，未登记、已换版、禁用来源不会复活。最多四个本地 PDF 提取线程，结果顺序稳定；页面元数据采用有界缓存，与重型阅读器缓存分离。没有 OCR、网络或模型调用。

可选 `scan.incremental(registry,pid,previous_rows)` 接收本来源上次的结构化记录，字段包含 `type,status,assignee,title,text,ref,revision`；插件仍须验证当前登记目录、版本和可见性，只返回现在有效的记录。普通 `scan(registry,pid)` 不变。可选 JSON `revision` 用于来源自己的复用判定，不进入对象身份。`scan.stamp` 未改变且上次来源成功时可整体复用；正文签名只读源文件和构建元数据，不遍历 Git 历史，覆盖嵌套源文件且重启后稳定。查询的目录缓存仅活在单次请求内，跨请求仍重新验证目标。
