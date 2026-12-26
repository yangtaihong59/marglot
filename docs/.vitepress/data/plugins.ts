// 官方插件清单：按“层级（基础 / 扩展）→ 功能分类”组织。
// 官方与否由 marglot/builtin.py 的 BUILTIN 来源决定；第三方插件不在此列。

/** required：服务必需，关闭则拒绝启动；on：基础插件；optional：扩展插件（默认预设开启，最小预设关闭） */
export type PluginDefault = 'required' | 'on' | 'optional'

/** base：官方基础插件（default=True 或 essential=True）；extension：官方扩展插件 */
export type PluginTier = 'base' | 'extension'

export interface PluginCategory {
  id: string
  title: string
  /** 这一类插件主要接入的扩展点 */
  wiring: string
}

export interface PluginInfo {
  name: string
  displayName: string
  tier: PluginTier
  category: string
  /** 一句话说明它做什么 */
  summary: string
  /** 钩子、命令、前端脚本等接入点 */
  hooks: string[]
  default: PluginDefault
  requires?: string[]
}

export const pluginTiers: { id: PluginTier; title: string; desc: string }[] = [
  { id: 'base', title: '官方 · 基础', desc: '提供整套框架的基础能力（default=True 或 essential=True），默认与最小预设均启用；除服务必需项外均可关闭。' },
  { id: 'extension', title: '官方 · 扩展', desc: '按需开启的官方能力（default=False），默认预设启用，最小预设关闭。' },
]

export const pluginCategories: PluginCategory[] = [
  { id: '稿件解析与渲染', title: '稿件解析与渲染', wiring: '文档流水线钩子：`doc.source`、`doc.render`、`doc.assets`、`doc.rows`、`doc.finish`' },
  { id: '阅读与导航', title: '阅读与导航', wiring: '前端应用与文档扩展：`Tiling.app()`、`Tiling.docExt()`、`document.payload`、路由' },
  { id: '批注与协作轮次', title: '批注与协作轮次', wiring: '基准与轮次钩子：`doc.base`、事件 `round.submitted`、路由与离线暂存' },
  { id: '多语言同步', title: '多语言同步', wiring: '同步钩子 `doc.sync`、`round.sync_tag` 与前端同步徽标' },
  { id: '写作质量', title: '写作质量', wiring: '路由、命令行 / MCP 子命令、`mcp.instructions`、`cli.receipt` 与前端应用' },
  { id: '编译与导出', title: '编译与导出', wiring: '钩子 `doc.status`、`doc.compile`，命令行 / MCP 子命令与 `run_tool` 白名单' },
  { id: '存储与访问', title: '存储与访问', wiring: '基座钩子 `http.guard`、`store.open`；服务必需，不可关闭' },
]

export const plugins: PluginInfo[] = [
  // 稿件解析与渲染
  {
    name: 'source-latex', displayName: '源码解析', tier: 'base', category: '稿件解析与渲染', default: 'on',
    summary: 'LaTeX 文档源：沿 `\\input` 遍历、按 `%%¶` 编号分块、读取导言区宏与共享表体。',
    hooks: ['doc.source'],
  },
  {
    name: 'render-latex', displayName: '文档渲染', tier: 'base', category: '稿件解析与渲染', default: 'on', requires: ['source-latex'],
    summary: 'LaTeX 渲染：数学、引用与编号（取自 `.aux/.bbl`）、表格、未知宏标注。',
    hooks: ['doc.render'],
  },
  {
    name: 'katex', displayName: '公式排版', tier: 'base', category: '稿件解析与渲染', default: 'on', requires: ['source-latex'],
    summary: '本地 KaTeX 排版公式与稿件宏表；关闭后公式显示为 TeX 源码。',
    hooks: ['doc.finish', '前端'],
  },
  {
    name: 'figures', displayName: '文档图片', tier: 'base', category: '稿件解析与渲染', default: 'on', requires: ['source-latex'],
    summary: '图片登记与预览：PDF 图由浏览器 pdf.js 按显示宽度矢量渲染，PNG / JPG 原样显示。',
    hooks: ['doc.assets', 'doc.signature', 'doc.rebuilt', '路由'],
  },
  {
    name: 'floats', displayName: '图表位置', tier: 'base', category: '稿件解析与渲染', default: 'on', requires: ['source-latex'],
    summary: '图表浮动体按段落逻辑位置显示；可在设置中切回 LaTeX 源码位置。',
    hooks: ['doc.rows', '前端'],
  },
  // 阅读与导航
  {
    name: 'toc', displayName: '目录', tier: 'base', category: '阅读与导航', default: 'on',
    summary: '应用“目录”：跟随焦点阅读窗口，显示节号、各节未读数与“改 n / 注 n”、当前节高亮。',
    hooks: ['前端'],
  },
  {
    name: 'rail', displayName: '批注列表', tier: 'base', category: '阅读与导航', default: 'on',
    summary: '应用“批注列表”：本论文全部批注按文档分组，点一条跳到该段。',
    hooks: ['前端'],
  },
  {
    name: 'reading-progress', displayName: '阅读进度', tier: 'base', category: '阅读与导航', default: 'on',
    summary: '逐段已读、顶栏阅读进度环、未读跳转 `u`/`p`、`r` 标已读与读后改动汇总。',
    hooks: ['前端'],
  },
  {
    name: 'word-count', displayName: '字数统计', tier: 'base', category: '阅读与导航', default: 'on',
    summary: '正文词数 / 字数与字符数统计、选区实时统计与显示开关。',
    hooks: ['前端'],
  },
  {
    name: 'pages', displayName: '页数统计', tier: 'base', category: '阅读与导航', default: 'on',
    summary: '顶栏页数胶囊、页数上限余量与较上一轮页数差；调用 `pdfinfo`。',
    hooks: ['document.payload', 'round.submitted', '前端'],
  },
  {
    name: 'pdf-view', displayName: 'PDF 阅读器', tier: 'base', category: '阅读与导航', default: 'on', requires: ['pages'],
    summary: '本地 pdf.js 阅读器（选中、搜索、缩放、目录与链接），支持 SyncTeX 同步滚动与按句互查。',
    hooks: ['路由', '前端'],
  },
  // 批注与协作轮次
  {
    name: 'diff-rounds', displayName: '轮次对比', tier: 'base', category: '批注与协作轮次', default: 'on', requires: ['source-latex', 'render-latex'],
    summary: '对比基准与本轮修改：逐段增删改标记、行内 diff、`/refs` 与 `/para-diff` 接口。',
    hooks: ['doc.base', 'doc.signature', '路由'],
  },
  {
    name: 'diff-view', displayName: '对比界面', tier: 'base', category: '批注与协作轮次', default: 'on', requires: ['diff-rounds'],
    summary: '本轮修改徽标、段落“对比”、窗口对比基准、“本轮修改”筛选与批注改前改后。',
    hooks: ['前端'],
  },
  {
    name: 'drafts', displayName: '离线草稿', tier: 'base', category: '批注与协作轮次', default: 'on',
    summary: '网络失败时暂存新批注到浏览器存储，恢复后用原请求 ID 补发。',
    hooks: ['前端', 'offline'],
  },
  {
    name: 'round-events', displayName: '轮次事件', tier: 'extension', category: '批注与协作轮次', default: 'optional',
    summary: '提交一轮后写 `events/round-<轮>-<UTC>.json`，供外部脚本守望。',
    hooks: ['round.submitted'],
  },
  {
    name: 'block-edit', displayName: '按块编辑', tier: 'extension', category: '批注与协作轮次', default: 'optional', requires: ['source-latex', 'render-latex'],
    summary: '正文块、导言块与共享文件在页面原位编辑，段落原位置即时预览，点正文定位到源码，乐观锁写回 `.tex`（不提交 Git）。',
    hooks: ['路由 /api/papers/{pid}/blocks…', '前端'],
  },
  // 多语言同步
  {
    name: 'crossrefs', displayName: '双向引用', tier: 'extension', category: '阅读与导航', default: 'optional', requires: ['source-latex'],
    summary: '按标签、标题或编号查被引位置，按段落查引用目标。',
    hooks: ['命令 xref', 'MCP evidence', '路由 /api/papers/{pid}/crossrefs', '搜索', '前端'],
  },
  {
    name: 'lang-sync', displayName: '多语言同步', tier: 'extension', category: '多语言同步', default: 'optional', requires: ['source-latex'],
    summary: '按语言显示段落状态，记录对齐和同步点。',
    hooks: ['doc.sync', 'round.sync_tag'],
  },
  {
    name: 'sync-badges', displayName: '同步徽标', tier: 'extension', category: '多语言同步', default: 'optional', requires: [],
    summary: '逐段同步徽标、缺段折叠条状态、“已同步”标记开关与文档管理同步点。',
    hooks: ['前端'],
  },
  // 写作质量
  {
    name: 'skeleton', displayName: '论证骨架', tier: 'extension', category: '写作质量', default: 'optional',
    summary: '全文 → 节 → 段 → 句的主张与关系、主旨 `story.md`、盲读对照、篇幅预算、定稿锁与应用“骨架”。',
    hooks: ['命令 skeleton', '路由 /api/papers/{pid}/skeleton…', '前端'],
  },
  {
    name: 'style-memory', displayName: '写作倾向', tier: 'extension', category: '写作质量', default: 'optional',
    summary: '从已回复批注整理论文和全局写法，支持分层编辑、锁定与提升。',
    hooks: ['命令 style', 'mcp.instructions', 'cli.receipt', '路由 /api/papers/{pid}/style', '前端'],
  },
  {
    name: 'evidence', displayName: '证据', tier: 'extension', category: '写作质量', default: 'optional', requires: ['source-latex'],
    summary: '证据与双重核实：主张库、数据溯源、内部引用核查、接口与命令行。',
    hooks: ['路由', '命令行'],
  },
  {
    name: 'evidence-ui', displayName: '证据界面', tier: 'extension', category: '写作质量', default: 'optional', requires: ['evidence'],
    summary: '应用“证据”（总览与单条主张、作者确认）与正文证据徽标、筛选、`e`/`Shift+E` 跳转。',
    hooks: ['前端'],
  },
  // 编译与导出
  {
    name: 'export-md', displayName: '批注导出', tier: 'base', category: '编译与导出', default: 'on',
    summary: '命令行导出批注（JSON + Markdown）、批量回复 `reply` 与重复批注合并 `dedupe`。',
    hooks: ['命令行'],
  },
  {
    name: 'init-docs', displayName: '文档清单', tier: 'base', category: '编译与导出', default: 'on',
    summary: '命令 `init-docs`、声明文件接口与文档管理里的“生成/查看 paper-review.toml”。',
    hooks: ['命令行', '路由', '前端'],
  },
  {
    name: 'builds', displayName: '编译', tier: 'extension', category: '编译与导出', default: 'optional',
    summary: '按 `paper-review.toml` 的 `build` 命令编译文档，“文档管理”构建状态与 `rebuild --compile`。',
    hooks: ['doc.status', 'doc.compile', '前端'],
  },
  // 存储与访问
  {
    name: 'access-loopback', displayName: '访问控制', tier: 'base', category: '存储与访问', default: 'required',
    summary: 'Host 白名单与写请求头校验。别的守卫只能追加在它之后。',
    hooks: ['http.guard'],
  },
  {
    name: 'store-sqlite', displayName: '批注存储', tier: 'base', category: '存储与访问', default: 'required',
    summary: 'SQLite 批注库，实现存储协议 `store.AnnotationStore`。必须有一个存储插件。',
    hooks: ['store.open'],
  },
]
