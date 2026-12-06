// 内置插件清单（25 个）：首页“万物皆插件”与“插件总览”页共用这一份数据。
// 插件增删或默认值变化时只改这里（按 marglot/builtin.py 的 BUILTIN 顺序排列）。

/** required：必须启用，关闭则拒绝启动；on：默认启用；public-off：公开版默认关闭，需要在 [plugins] enable 里点名 */
export type PluginDefault = 'required' | 'on' | 'public-off'

export interface PluginGroup {
  id: string
  title: string
  /** 这一类插件接入核心的方式（首页分类表的第三列） */
  wiring: string
}

export interface PluginInfo {
  name: string
  group: string
  /** 一句话说明它做什么 */
  summary: string
  /** 钩子、命令、前端脚本等接入点 */
  hooks: string[]
  default: PluginDefault
  requires?: string[]
}

export const pluginGroups: PluginGroup[] = [
  { id: 'base', title: '基座', wiring: '钩子 `http.guard`、`store.open`；必须启用（essential），关掉则拒绝启动' },
  { id: 'doc', title: '文档', wiring: '文档流水线钩子：源 → 资源 → 渲染 → 同步 → 基准 → 组装 → 收尾' },
  { id: 'rounds', title: '对照与轮次', wiring: '后端 `doc.sync`、`doc.base`，界面由对应的前端插件提供；同步脚本随包分发，路径可配' },
  { id: 'assist', title: '审阅辅助', wiring: '路由、命令行子命令、事件 `round.submitted`；外部命令只经 `run_tool` 白名单' },
  { id: 'ui', title: '界面', wiring: '前端 `Marglot.plugin()` 注册，界面插进 `<template data-slot>` 插槽' },
]

export const plugins: PluginInfo[] = [
  {
    name: 'access-loopback', group: 'base', default: 'required',
    summary: '访问控制：Host 白名单与写请求头校验。别的守卫只能追加在它之后。',
    hooks: ['http.guard'],
  },
  {
    name: 'store-sqlite', group: 'base', default: 'required',
    summary: 'SQLite 批注库，实现存储协议 `store.AnnotationStore`。必须有一个存储插件。',
    hooks: ['store.open'],
  },
  {
    name: 'source-latex', group: 'doc', default: 'on',
    summary: 'LaTeX 文档源：沿 `\\input` 遍历、按 `%%¶` 编号分块、读取导言区宏。',
    hooks: ['doc.source'],
  },
  {
    name: 'render-latex', group: 'doc', default: 'on', requires: ['source-latex'],
    summary: 'LaTeX 渲染：数学、引用、表格、未知宏。与 source-latex 都关闭时页面提示“没有启用文档源”。',
    hooks: ['doc.render'],
  },
  {
    name: 'katex', group: 'doc', default: 'on', requires: ['source-latex'],
    summary: '本地 KaTeX 排版公式与宏表；关闭后公式显示 TeX 源码。',
    hooks: ['doc.finish', '前端'],
  },
  {
    name: 'figures', group: 'doc', default: 'on', requires: ['source-latex'],
    summary: '图片登记、PDF 图预览与 `/figures/{fid}.png`，调用 `pdftoppm`；关闭后图片位置显示占位。',
    hooks: ['doc.assets', 'doc.signature', 'doc.rebuilt', '路由'],
  },
  {
    name: 'floats', group: 'doc', default: 'on', requires: ['source-latex'],
    summary: '图表浮动体按段落的逻辑位置显示，而不是 LaTeX 源码里的位置；设置 → 视图里可切回源码位置。',
    hooks: ['doc.rows', '前端'],
  },
  {
    name: 'zh-en-sync', group: 'rounds', default: 'public-off', requires: ['source-latex'],
    summary: '中英同步检查：逐段同步状态、同步点与告警；运行随包的 `zh_en_sync.py check --json`。',
    hooks: ['doc.sync', 'round.sync_tag'],
  },
  {
    name: 'diff-rounds', group: 'rounds', default: 'on', requires: ['source-latex', 'render-latex'],
    summary: '对比基准与本轮修改：逐段新增 / 修改 / 删除标记、行内 diff、`/refs` 与 `/para-diff` 接口。',
    hooks: ['doc.base', 'doc.signature', '路由'],
  },
  {
    name: 'builds', group: 'assist', default: 'public-off',
    summary: '文档面板的构建状态与“编译并解析”、`rebuild --compile`；会执行 `paper-review.toml` 声明的 build 命令。',
    hooks: ['doc.status', 'doc.compile', '前端'],
  },
  {
    name: 'pages', group: 'assist', default: 'on',
    summary: '顶栏页数胶囊、信息栏页数，提交时记录页数；调用 `pdfinfo`。',
    hooks: ['document.payload', 'round.submitted', '前端'],
  },
  {
    name: 'pdf-view', group: 'assist', default: 'on', requires: ['pages'],
    summary: 'PDF 阅读器（本地 pdf.js：选中、搜索、缩放、目录与链接），SyncTeX 同步滚动与按句互相定位。',
    hooks: ['路由', '前端'],
  },
  {
    name: 'export-md', group: 'assist', default: 'on',
    summary: '命令 `export`、`reply`、`dedupe`。',
    hooks: ['命令行'],
  },
  {
    name: 'init-docs', group: 'assist', default: 'on',
    summary: '命令 `init-docs`、声明文件接口与“生成/查看 paper-review.toml”对话框。',
    hooks: ['命令行', '路由', '前端'],
  },
  {
    name: 'evidence', group: 'assist', default: 'public-off', requires: ['source-latex'],
    summary: '证据接口 `/api/papers/{pid}/evidence…`、命令 `evidence`、`serve --evidence-repo`。',
    hooks: ['路由', '命令行'],
  },
  {
    name: 'evidence-ui', group: 'assist', default: 'public-off', requires: ['evidence'],
    summary: '证据徽标、抽屉、总览、筛选与 `e`/`E` 跳转。',
    hooks: ['前端'],
  },
  {
    name: 'round-events', group: 'assist', default: 'public-off',
    summary: '提交一轮后写 `events/round-<轮>-<UTC>.json`，供外部脚本守望。',
    hooks: ['round.submitted'],
  },
  {
    name: 'diff-view', group: 'rounds', default: 'on', requires: ['diff-rounds'],
    summary: '改动对比界面：本轮修改徽标、段落“对比”、对比基准下拉、“只看本轮改过的段落”筛选、批注“改前 / 改后”。',
    hooks: ['前端', 'para-head', 'pbar'],
  },
  {
    name: 'sync-badges', group: 'rounds', default: 'public-off', requires: ['zh-en-sync'],
    summary: '同步徽标：逐段同步状态、缺段折叠条的状态、“已同步”标记开关与信息栏的同步点。',
    hooks: ['前端', 'para-head'],
  },
  {
    name: 'reading-progress', group: 'ui', default: 'on',
    summary: '逐段已读、阅读进度环、未读跳转 `u`/`p`、“标为已读”。',
    hooks: ['前端'],
  },
  {
    name: 'toc', group: 'ui', default: 'on',
    summary: '目录、节号、各节计数与当前节高亮；关闭后目录栏收起。',
    hooks: ['前端'],
  },
  {
    name: 'rail', group: 'ui', default: 'on',
    summary: '批注侧栏：卡片贴着引文排布；关闭后批注总在段落下方。',
    hooks: ['前端'],
  },
  {
    name: 'drafts', group: 'ui', default: 'on',
    summary: '离线草稿与“待发送”，恢复网络后用原请求 ID 补发。',
    hooks: ['前端', 'offline'],
  },
  {
    name: 'mobile-dock', group: 'ui', default: 'on',
    summary: '手机底部工具栏。',
    hooks: ['前端'],
  },
  {
    name: 'shortcuts-help', group: 'ui', default: 'on',
    summary: '快捷键说明：设置里的“快捷键”一节与 `?` 键，条目由核心与各插件声明；关闭后快捷键照常可用。',
    hooks: ['前端', 'settings-section', 'settings-head'],
  },
]

export const publicOff = plugins.filter((p) => p.default === 'public-off').map((p) => p.name)
