import { defineConfig } from 'vitepress'

const sidebar = [
  {
    text: '使用',
    items: [
      { text: '快速开始', link: '/guide/quick-start' },
      { text: '旧稿升级', link: '/guide/migration' },
      { text: '稿件组织', link: '/guide/manuscript' },
      { text: '渲染规则', link: '/guide/render-rules' },
      { text: '一轮审阅', link: '/guide/workflow' },
      { text: '简报', link: '/guide/briefs' },
      { text: '按块编辑源码', link: '/guide/block-edit' },
      { text: '论证骨架', link: '/skeleton' },
      { text: '双向引用', link: '/guide/crossrefs' },
      { text: '命令行与 MCP', link: '/guide/mcp' },
      { text: '配置', link: '/guide/configuration' },
      { text: '安全与访问', link: '/guide/security' },
    ],
  },
  {
    text: '插件',
    items: [
      { text: '插件总览', link: '/plugins/' },
      { text: '插件作者指南', link: '/plugins/authoring' },
    ],
  },
  {
    text: '其他',
    items: [
      { text: '从 paper-review 升级', link: '/guide/upgrade' },
      { text: '更新日志', link: '/changelog' },
    ],
  },
]

export default defineConfig({
  lang: 'zh-CN',
  title: 'Marglot · 朱批',
  description: '人与 AI 共同写作 LaTeX 论文的本地工作台：作者读稿、批注、定方向，AI 经命令行与 MCP 改稿、编译、回复。',
  base: '/marglot/',
  cleanUrls: true,
  lastUpdated: false,
  head: [
    ['link', { rel: 'icon', type: 'image/svg+xml', href: '/marglot/favicon.svg' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.googleapis.com' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.gstatic.com', crossorigin: '' }],
    [
      'link',
      {
        rel: 'stylesheet',
        href: 'https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@600;900&family=Noto+Sans+SC:wght@400;500;700&family=IBM+Plex+Mono:wght@400;500&display=swap',
      },
    ],
  ],
  themeConfig: {
    logo: '/seal.svg',
    siteTitle: 'Marglot',
    nav: [
      { text: '指南', link: '/guide/quick-start', activeMatch: '/guide/' },
      { text: '插件', link: '/plugins/', activeMatch: '/plugins/' },
      { text: '更新日志', link: '/changelog' },
    ],
    sidebar: {
      '/guide/': sidebar,
      '/plugins/': sidebar,
      '/changelog': sidebar,
    },
    socialLinks: [{ icon: 'github', link: 'https://github.com/yangtaihong59/marglot' }],
    search: {
      provider: 'local',
      options: {
        translations: {
          button: { buttonText: '搜索', buttonAriaLabel: '搜索文档' },
          modal: {
            noResultsText: '没有找到',
            resetButtonTitle: '清除',
            footer: { selectText: '选择', navigateText: '切换', closeText: '关闭' },
          },
        },
      },
    },
    outline: { level: [2, 3], label: '本页' },
    docFooter: { prev: '上一页', next: '下一页' },
    darkModeSwitchLabel: '外观',
    lightModeSwitchTitle: '切换到浅色',
    darkModeSwitchTitle: '切换到深色',
    sidebarMenuLabel: '目录',
    returnToTopLabel: '回到顶部',
    footer: {
      message: 'Marglot · 朱批，原名 paper-review。KaTeX 随包分发（MIT 许可）。',
    },
  },
})
