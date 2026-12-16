# 阅读窗口与插件协作

点击论文编号时，正文负责识别用户点的是哪一篇文献。窗口管理器复用本工作区的文献窗，PDF 阅读器负责打开原件和确定页坐标。摘要、摘录评价和追问通过阅读扩展显示。证据插件可以提供旧主张中的摘录，不用接管窗口。

## 先选接入点

| 要解决的问题 | 现有入口 | 生命周期与边界 |
| --- | --- | --- |
| 新开一种窗口 | `Tiling.app`、`env.showApp` | 应用声明 `plugin`，宿主按工作区复用窗口。手机端可从来源窗口打开底部面板。 |
| 给正文增加功能 | `Tiling.docExt(owner, spec)` | 启用后为每个正文窗调用 `attach(win)`。通过 `win.part(key)` 取当前窗公开的能力。 |
| 给文献窗增加功能 | `Tiling.readerExt('reference', owner, spec)` | 按文献窗挂载。换文献会重新调用 `open`，关窗调用 `destroy`。 |
| 响应焦点、稿件或工作区变化 | `env.on`、`env.emit` | 通知订阅者状态变化，`on` 返回取消订阅函数。需要返回值时通过具名能力调用。 |
| 允许分享新对象 | 服务端 `ctx.add_link` 和浏览器 `Tiling.registerLink` | 先按目录校验目标，再用 `env.openLink` 导航。见[通用链接](links.md)。 |
| 提供可选的 PDF 或摘录来源 | 后端 `doc.reference_pdf`、`doc.reference_excerpts` | 按论文与文献键提供只读数据。必需的服务另用 `requires` 和 `ctx.service`。见[插件接口](https://github.com/yangtaihong59/marglot/blob/main/PLUGINS.md)。 |

浏览器的 `owner` 是服务端插件名，未启用的插件不登记。正文的 `docExt` 是 `readerExt('document', …)` 的兼容入口。同一阅读面内的扩展名称不能重复。扩展返回的 `provides` 在每个窗口单独汇总，同名能力会报错。插件通过后端 `ctx.add_script` 交付脚本，在壳启动前完成登记。脚本加载顺序不应承担冲突处理。

## 加一个文献阅读扩展

假设已启用名为 `example` 的插件。下面的扩展向同窗其他部件提供一个读取当前选区的函数，同时在页面就绪时更新状态。

```js
const unregister = window.Tiling.readerExt('reference', 'example', {
  name: 'example-selection',
  attach(view) {
    const status = document.createElement('span')
    view.host.tools.append(status)
    return {
      provides: { exampleSelection: () => view.text.selection() },
      open(file) { status.textContent = file.bib },
      pages() { status.title = '可选中 PDF 文字' },
      destroy() { status.remove() }
    }
  }
})
```

`unregister()` 停止给后续窗口挂载。当前实例由窗口持有，关窗时按逆序销毁一次。需要查询其他部件时，在挂载完成后的回调中使用 `view.part('exampleSelection')?.()`。扩展应在 `destroy` 中取消事件订阅、计时器、观察器和延迟绘制。异步请求要核对当前文献及请求序号，旧结果不能改写已切换的窗口。

文献阅读扩展可实现以下回调。

- `beforeOpen(file)` 同步返回 `false` 可阻止切换，例如仍有未发送的输入。`dirty()` 向宿主报告关窗风险。
- `open(file, {restore, ready})` 接收文献键、文档和可用的段落、主张、版本。复用同一个 PDF 时文字层可能已经就绪。恢复历史页码时应尊重用户的阅读位置。
- `pages()`、`textLayer(pageNumber)` 和 `resize()` 通知页面初始化、文字层重建和缩放。通过 `view.goToPage(n)` 跳物理页。
- `view.text.selection()` 返回原文、页码、上下文和逐行矩形。矩形相对每页左上角归一化。`view.text.locate(item)` 优先采用已核对版本的位置，必要时在指定页的文字层匹配唯一原句。只读文字节点，扫描件、重复句和找不到的原文均须保留待定位提示。

## 现有插件如何协作

正文窗口先识别明确的引用，再把其他命中交给扩展。证据高亮可以覆盖整句，徽标放在编号外。打开具体文献时，扩展可选用 `win.part('openReference')`，传入文献键、段落元素和可选的 `{claim, unavailable}`。没有阅读器或没有本地文件时仍可查看原有证据详情。多篇文献共用一个主张时先选文献。数据、图表和内引继续使用各自的证据详情。

PDF 窗的 `pdf-notes` 扩展属于 `pdf-view`。关闭证据来源后，已登记原件、摘要和普通批注仍可使用。关闭证据界面后，现有卡片仍能阅读，整条主张的核实入口会提示相应能力不可用。Agent 的逐句评价与现有主张签名独立维护，详见[文献原件与 Agent 回填](../pdf-evidence.md)。

正文与 PDF 各自测量 DOM，均通过 `static/shell/margin-layout.js` 的 `MarginLayout.arrange` 将焦点卡片对齐原句并双向避让，通过 `MarginLayout.path` 画连线。输入统一使用 `Composer`。PDF 选择和定位在 `apps/pdf-text.js`，原件与缩放在 `apps/pdf.js`，摘要、卡片及提交逻辑在 `apps/pdf-evidence.js`。

## 维护与验证

本次只接入正文与文献两个阅读面。其他窗口仍使用现有应用接口，是否增加阅读扩展点取决于后续复用需求。新增阅读面时可复用 `env.attachReader` 的挂载、能力汇总及销毁流程。先明确哪些操作由宿主统一处理，再为领域功能增加稳定接口。

运行 `tests/test_pdf_reader_ui.py` 检查登记、重复能力、缺席提供者、注销、真实选字、缩放及重试。配合 `tests/test_reference_hits.py` 验证点击优先级，`tests/test_ui_rail.py` 验证正文布局，`tests/test_pdf_evidence.py` 验证原件隔离与 Agent 回填。

### 稿件与文献如何共用 PDF 批注

`Tiling.readerExt('pdf', owner, spec)` 在所有 PDF.js 阅读窗各挂载一次。文献窗还挂载 `reference`，旧扩展继续生效。两个阅读面上的能力在同一窗口合并校验，重名报错。窗口负责文件切换、搜索和 SyncTeX，扩展用 `beforeOpen` 保护草稿，换稿时用 `close` 取消旧请求并清除标记，`destroy` 注销监听。

`pdf-notes` 一次注册，共享选区、标记、卡片、提交与重试。稿件列表声明 `annotations` 时，按论文、文档与语言读取标注，保存时附 PDF 指纹。文献按论文和文献键读取，额外提供摘要和主张关联。两个来源各自定义操作、地址与响应身份校验，无需调用对方的窗口或数据库。稿件 PDF 批注独立于正文段落批注。触屏稿件长按默认反查正文，开启「选字」后长按选择文字。若浏览器只放置光标，松手时选中触点对应的 PDF.js 文字片段。
