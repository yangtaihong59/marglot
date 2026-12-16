# Marglot 公共能力与插件边界

本文记录正文（含简报普通批注）、普通与文献 PDF、视频接入共用批注框架后的公共能力。原基线为 `04f4fe4c09d7c5383262934b3f6a166e398a564d`，本轮后端实现为 `155245b4f80e27f99b3759ee04d2c68a1872ef43`，前端实现为 `8a3a63b9f14d1a039b8993cb7583e416ec3f5058`。下文分别注明基线能力、本轮新增与未来建议；建议不代表已经实现。独立集成验收和正式上线分别留证，本文不表示已经获准发布。

公共能力用于让插件共享基础机制，同时保留各领域的定位、数据和操作语义。公共不是“所有功能放进核心”，也不是“两个插件不能共享模块”。

## 基线已有的公共能力

| 层级 | 能力与源码 | 已有实际使用者及边界 |
| --- | --- | --- |
| 正式后端扩展 | `marglot/plugins.py`：`Plugin`、`PluginContext`、`PluginHost`，启用清单、依赖排序、同名校验 | 内置插件与通过发行包 entry point 显式启用的第三方插件；不是任意目录扫描或任意配置字符串导入 |
| 正式后端扩展 | `add_routes`、`add_command`、`add_serve_args` | evidence、style-memory、skeleton 注册路由和 CLI；CLI 定义可生成 MCP，显式 `mcp=False` 的命令不出现在工具清单 |
| 正式后端扩展 | `requires`、`provide/service` | pages 提供 `pdf_text/pdf_locate/pdf_pages`，pdf-view 声明依赖后消费；source-latex 提供 `parse_bib_entries`，evidence 消费 |
| 正式后端扩展 | `add_hook/providers`，已声明的 one/many 钩子 | 文档源、渲染、行变换、资源和签名等管线；evidence 提供 `doc.reference_pdf/doc.reference_excerpts`，pdf-view 可选消费 |
| 正式后端扩展 | `ctx.on` 与宿主事件 | `round.submitted` 和已启用插件命名空间事件；用于通知，不替代需要结果或失败传播的直接服务调用 |
| 正式后端扩展 | `ctx.add_link`、`marglot/links.py` 的 `LinkCatalog` | paper/brief/note/round 等目标，pdf-view 注册 ref，video-review 注册 video；CLI 从真实目录发现，不维护第二份类型列表 |
| 正式后端扩展 | 资源登记、`run_tool` 与声明的能力 | 资源只允许规定的 static 路径；外部命令经白名单及超时控制，声明能力不等于用户授权执行任意动作 |
| 正式前端扩展 | `static/shell/shell.js` 的 `Tiling.app/docExt/readerExt` | 文档扩展按阅读窗挂载，PDF 批注通过 pdf 阅读面挂载；文献兼容 reference 阅读面 |
| 正式前端扩展 | `env`：API、事件、窗口导航、工作区、`part` 能力 | 应用通过公开环境协作；`registerLink/openLink/copyLink` 负责目标导航与复制，不自行拼接另一套链接协议 |
| 前端共享工具 | `static/shell/composer.js` | doc-notes 与 pdf-evidence 已使用同一输入组件；组件只管输入和按键，保存、草稿与失败重试由调用者负责 |
| 前端共享工具 | `static/shell/margin-layout.js` | doc-rail 与 pdf-evidence 共用卡片避让及连线路径，DOM 测量仍属于各阅读面 |
| 其他复用代码 | `marglot/sidecar.py` 的 `VersionedRecords` | 目前 PDF 状态使用；提供按对象/版本编辑与只读列表，不是所有插件的统一业务库 |

完整扩展签名以 [PLUGINS.md](https://github.com/yangtaihong59/marglot/blob/main/PLUGINS.md)、[阅读窗口与插件协作](plugin-architecture.md) 和 `static/DESIGN.md` 为准。表中“共享工具”不是自动获得所有宿主保证的插件扩展点，新增使用者仍应明确依赖和清理责任。

## 仍属于领域的能力

- 正文的段落、引文、轮次、接受/回复状态在正文插件和批注库内；简报普通批注复用正文批注路径，不等于简报文档版本控制也成为公共批注。
- PDF 的文字层、页码与矩形在 `apps/pdf-text.js`，文件、缩放和 SyncTeX 在 `apps/pdf.js`；原文抽取、摘要、原件指纹和阅读待办由 pdf-view/pages 负责。
- 视频的时间区间、画笔、截图、版本与播放由 video-review 负责；公共卡片不应重写这些定位机制。
- `Review`、`Quote`、`Sentence` 等已有工具有各自的正文或阅读领域假设。不能因为挂在 window 上，就宣称它们是来源无关的平台服务。
- 没有通用 Agent 发现或自动任务调度器。CLI/MCP 暴露工具，待办由 Agent 主动发现和处理；浏览器遥控不是 Agent 注册。模型请求、后台调度和付费调用另需明确配置与授权。

## 本轮新增：共享批注交互与目录

原基线已有共享输入、正文/PDF 共用布局。本轮在现有 `PluginContext` 与前端环境上新增来源注册、统一卡片和跨来源 notes 目录，没有另造插件宿主或事件系统。

后端由 `ctx.add_note_source(name, *, actions, scan, dispatch)` 登记来源。`scan(registry, pid)` 只读返回该来源条目；`dispatch(registry, pid, action, id, target, data)` 校验并调用来源自己的操作。入口位于 `marglot/plugins.py`，公共分发位于 `marglot/notes.py`；旧版本未提供此 API。正文由 Store.scan_notes 提供，只读兼容旧字段；PDF 与视频各自登记适配器。

公共 `GET /api/papers/{pid}/notes` 汇总已启用来源，支持 source 和 pending 筛选，返回 sources、capabilities、items、tasks。公共 `POST /notes` 接收 source、action、id、target 和操作字段，将动作交给已登记来源。调用者应从 capabilities 发现动作，不手写固定三种来源的分支表。

目标身份保留来源差异：正文带 doc，普通 PDF 带 doc/lang/fingerprint，文献 PDF 带 bib/fingerprint，视频带 version。客户端不能只靠一个数字 id 认定是同一条批注。通用条目提供正文、历史、可执行动作、定位信息、closed 与 pending；它是聚合视图，不替代来源记录。

前端通过 `static/shell/note-cards.js` 的 `NoteCards.register` 共享 `.review-card[data-source][data-mode]` 外框与模式，统一新建、编辑、回复、追问、关闭及重开动作分发。旧选择器和旧调用继续兼容。输入统一使用 Composer；共享组件接受来源内容与操作，不能复制三个略有区别的输入/历史/按钮实现。`frame/history/compose/button/bind/transition` 由公共组件提供，正文、PDF、视频登记来源并调用；`unregister` 注销来源并停用旧处理函数，禁用owner不登记，重复来源报错。

PDF 的认同/质疑是评价，不是完结。完结与撤回独立于评价和任务历史；本轮约定关闭暂停待办派发并保留记录，重开后恢复可见待办。正文和视频的 close 在适配器内映射既有接受操作，公共层不强行统一旧库字段或迁移原始数据。

## 依赖方向与数据归属

依赖方向为：宿主定义接口，公共交互与聚合器消费接口，来源插件登记实现，窗口调用公开接口。必需能力通过 `requires/service`，可选能力通过既有 many providers；不让宿主反向导入某个可选插件的私有实现。

聚合器处理注册、筛选、公共错误和动作分发。来源处理权限、目标存在性、版本、持久化、状态迁移和定位。卡片处理展示与输入。页面层保留正文排版、PDF 坐标和视频画笔。

保留旧 annotations、PDF reader.sqlite、视频状态的归属，不为“统一”复制到新总库。新公共 id 应携带 source/target，不能以拼字符串、猜路径或跨库模糊搜索代替身份。插件关闭只让来源不再注册，不删除其旧数据或链接文本。

普通与文献 PDF 的来源互不调用，但共享 pdf-view 插件、实现和 reader.sqlite：共享机制与隔离对象是两个维度。稿件保留讨论串、坐标绑定生成时指纹并跨构建重新定位；文献按原件指纹隔离。公共目录不得绕开这两种策略。

## 生命周期与多个工作区

插件 setup 完成服务与接口登记，宿主按依赖顺序启用。窗口 create/attach 每窗建立自己的草稿、活动卡片、请求序号和订阅。换目标前先调用 beforeOpen，未提交内容可阻止切换；close 清理旧目标、轮询、标记及过期响应；destroy 释放监听器、计时器、观察器与 DOM。

发起异步请求时固定 paper、doc、语言/版本、来源及请求序号。响应回来须逐项核对；仅核对“当前全局论文”不足以保护另一工作区的窗口。长请求返回后不能复活已关闭窗口、覆盖另一条草稿或跨版本套用坐标。

可持久化阅读偏好使用现有 prefs 和插件命名空间；草稿身份至少区分工作区/窗口及来源目标。跨窗口更新通过公开通知和重新查询，不共享一个可变的“当前批注”全局变量。窗口序列化只保存恢复所需身份和位置，不塞入用户全文、凭据或大图片。

## 错误与降级

缺少可选来源时显示可用能力或保留原有详情入口；不能关闭另一个不相关插件来规避失败。必需依赖缺失、重复注册或能力重名应明确报错，不能静默覆盖。

来源读取失败应标出来源、保留其他成功项，并明确聚合结果不完整；本轮 `unavailable` 明确列出读取失败来源，其余来源仍返回成功项，调用者不能把此响应解释为全量空结果。写操作失败保留输入并给出重试入口。超时可能已经写入，不自动重放非幂等动作；先用来源的只读查询核对。写入必须再次校验目标版本，版本冲突不回退到其他原件。

只读是实际行为，不由 HTTP 动词命名保证。现有 PDF 阅读器 GET 可初始化状态和摘要待办；公共跨查与 tasks 列表须走真正只读路径，不能内部打开阅读器。缺库查询不创建目录、数据库、WAL 或缓存；需用文件内容、mtime 和目录清单快照验收。

## 插件接入示例

以下是基线已支持的最小可选领域能力接入。文档示例不执行 shell、不访问真实用户数据：

```python
from marglot.plugins import Plugin


def setup(ctx):
    def resolve(registry, link):
        # 在这里验证权限、对象与规范ID；失败raise ValueError。
        return {"kind": "sample", "token": link["token"]}

    ctx.add_link("sample", title="标本", path=("token",), resolve=resolve)
    ctx.add_script("static/sample.js")


SAMPLE = Plugin(name="sample", version="1", summary="标本阅读", setup=setup, default=False)
```

前端通过 `Tiling.app` 登记标本窗口，并用 `Tiling.registerLink('sample', ({env, link, from}) => env.showApp(...))` 打开。给现有阅读面增加功能时选 `readerExt`，不要改窗口管理器的私有状态。若来源需要参与公共批注，在本轮接口可用后再登记 note source，scan 和 dispatch 只调用来源自己的存储与定位能力；无须新增另一套 MCP 类型发现表。

## 验收与发布准则

1. 登记：启用才可发现；依赖、重复来源/链接类型和部件能力冲突有明确错误；不允许静默覆盖或假目录替身。
2. 共享交互：正文含简报普通批注、普通/文献 PDF、视频都验证新建、已有编辑、回复追问、完结撤回、历史显示。实际复用同一实现，而不只是同一 CSS 类。
3. 领域保留：PDF 评价/完结/待办独立；视频时间、画笔和截图不丢；正文引文、轮次和多张卡片不裁剪。旧接口及旧库行为保持兼容。
4. 生命周期：长输入、输入法、窄屏、触屏、多窗口/工作区、切换和关闭中异步返回均测试。浏览器收集未处理异常，不能只看截图。
5. 数据：所有写动作只用虚构样例与临时 state；版本冲突、同 id 不同来源、普通/文献 PDF 与视频跨版本隔离测试；只读跨查前后文件快照不变。
6. Agent：真实 CLI/MCP 发现与旧调用回放，原握手字节预算不放宽。提供可查待办和回填接口，不宣称自动唤醒 Agent。
7. 发布：独立冻结 SHA 和集成 QA 通过后仍需明确放行。上线前私密备份所有受影响现有状态库、quick_check；保留用户修改和插件设置，只合指定提交。静态/后端按实际变化核对加载版本，不能用真实批注做验证数据。

## 后续建议

维护本轮卡片与来源目录的合同测试和真实使用者清单。对新的领域内工具，达到第二个实际使用场景后再抽象。下一步可补统一异步取消句柄、结构化来源错误码、带目标身份的通知和类型化能力声明；这些仍属于建议。现有注销和unavailable部分成功语义应继续保留。

不要为追求“万物皆插件”把每个小函数都注册成服务。稳定机制进入公共层，领域公式、对象存储、定位和权限留在插件；通过少量已有扩展点接入，并用多个真实来源证明接口足够。
