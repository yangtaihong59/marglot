<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useData, withBase } from 'vitepress'

const { isDark } = useData()

interface ShowcaseItem {
  id: string
  num: string
  label: string
  title: string
  summary: string
  points: string[]
  link: string
  linkText: string
  light: string
  dark: string
  alt: string
  accent?: 'zhu'
}

const pillars = [
  {
    num: '01',
    title: '指哪改哪，不再说不清哪一句',
    body: '聊天框里反复复制段落、描述位置，AI 还是改错地方。在正文直接划句写批注，按稳定段落编号定位，双方始终指着同一句说话。',
    accent: 'zhu' as const,
  },
  {
    num: '02',
    title: '逐字看清改动，不怕顺手乱改',
    body: 'AI 改完一整节，很难确认它有没有动没让改的句子。每轮提交自动留快照，下一轮逐字标出增删，改了哪里一眼看清。',
  },
  {
    num: '03',
    title: '沉淀写作倾向，越用越对齐',
    body: '同样的要求不用每轮重复叮嘱。从你采纳过的批注里沉淀出写作倾向，按论文和全局分层保存，下一轮 AI 先读规则再动笔。',
  },
]

const showcase: ShowcaseItem[] = [
  {
    id: 'annotations',
    num: '01',
    label: '批注即任务',
    title: '页边划句批注，一轮一轮交付给 AI',
    summary: '选中稿件里的任何一句话就能写批注，卡片挂在正文右侧页边并用细线连回原句。攒齐一轮点“提交批注”，AI 经命令行或 MCP 导出、改稿并逐条回复。',
    points: ['支持中英双栏与单语对照，批注精准落回段落编号', '回复后可一键“接受”或继续“再改”追问，整串往复完整留痕'],
    link: '/guide/workflow',
    linkText: '了解一轮协作',
    light: '/home/annotations-light.webp',
    dark: '/home/annotations-dark.webp',
    alt: 'Marglot 页边批注界面：正文高亮引文通过细线连接到右侧页边批注卡片，顶栏显示本轮待提交批注数',
    accent: 'zhu',
  },
  {
    id: 'diff',
    num: '02',
    label: '看清改动',
    title: '对照轮次快照，逐字看清改动',
    summary: '每次提交自动给稿件拍下 Git 快照。AI 改完后，中英两侧逐字标出删去与新增，也能只筛出本轮改过的段落——顺手改坏的句子一眼拦下。',
    points: ['中文逐字、英文逐词对比，直接替换在原段落位置', '随时切换任意历史轮次或提交作为对比基准'],
    link: '/guide/workflow#对比基准',
    linkText: '查看对比基准',
    light: '/home/diff-light.webp',
    dark: '/home/diff-dark.webp',
    alt: 'Marglot 本轮对比界面：中英文双栏段落内以红色删除线与蓝色高亮逐字标出本轮改动',
  },
  {
    id: 'style',
    num: '03',
    label: '写作倾向',
    title: '把改稿习惯存成规则，越用越对齐',
    summary: '你在批注里纠正过的术语、数字写法和表达偏好，可以沉淀到本论文或全局的“写作倾向”。每条规则挂着原始批注来源，随时回溯依据，也可锁定防误改。',
    points: ['区分本论文与全局两层规则，跨稿复用常见要求', 'AI 导出批注前先读规则，避免同类问题反复返工'],
    link: '/guide/mcp#style',
    linkText: '查看写作倾向',
    light: '/home/style-light.webp',
    dark: '/home/style-dark.webp',
    alt: 'Marglot 写作倾向界面：左侧正文阅读，右侧列出本论文与全局写作规则及可点击的来源批注编号',
  },
  {
    id: 'skeleton',
    num: '04',
    label: '论证骨架',
    title: '先核对论证主线，再逐段打磨文字',
    summary: '从作者手写的主旨出发，抽出“全文 → 节 → 段 → 句”的论证骨架，把每段作用与支撑关系摆在正文旁。配合盲读对照，提前发现读者读偏或逻辑断裂的地方。',
    points: ['主旨、文本与导图三种视图，点击段落直跳正文位置', '自动检查支撑缺失、要点过多与读着散的段落'],
    link: '/skeleton',
    linkText: '了解论证骨架',
    light: '/home/skeleton-light.webp',
    dark: '/home/skeleton-dark.webp',
    alt: 'Marglot 论证骨架界面：左侧正文阅读，右侧展示全文主旨、核心问题与各节段落主张和作用标签',
  },
  {
    id: 'briefs',
    num: '05',
    label: '简报',
    title: '多个 AI 会话的进展与待决，一眼可见',
    summary: '跑实验、核数据、重绘插图的不同 AI 会话，把结果与待拍板问题写成简报。你在同一视图按“待决 / 运行中 / 已完成”扫一遍，点开正文像批注论文一样直接划句拍板。',
    points: ['支持表格、图表与站内段落跳转链接，直接核对上下文', '在简报正文划句批注，对应 AI 会话拉取并逐条回复'],
    link: '/guide/briefs',
    linkText: '了解简报用法',
    light: '/home/briefs-light.webp',
    dark: '/home/briefs-dark.webp',
    alt: 'Marglot 简报界面：左侧按等用户决定、运行中、已完成分组展示多个 AI 会话简报，右侧展示实验消融表格与待确认项',
  },
]

const flowSteps = [
  { n: 1, role: 'author', title: '对照阅读', desc: '中英逐段并排，同步状态清晰' },
  { n: 2, role: 'author', title: '页边批注', desc: '划句写意见，挂在正文一侧', zhu: true },
  { n: 3, role: 'author', title: '提交一轮', desc: '自动记下本轮稿件快照' },
  { n: 4, role: 'ai', title: '导出与改稿', desc: '用 export 取出批注与写作倾向', code: 'export' },
  { n: 5, role: 'ai', title: '逐条回复', desc: '用 reply 写回处理说明，作者看改动', code: 'reply' },
]

interface LightboxState {
  light: string
  dark: string
  alt: string
  caption: string
}

const lightbox = ref<LightboxState | null>(null)

function openLightbox(light: string, dark: string, alt: string, caption: string) {
  lightbox.value = { light, dark, alt, caption }
}

function closeLightbox() {
  lightbox.value = null
}

function onKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && lightbox.value) closeLightbox()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="mgh">
    <!-- 1. 首屏：品牌眉标 + 一句话标题 + 一句副标题 + 双按钮 + 大幅真实截图 -->
    <section class="mgh-hero">
      <div class="mgh-wrap mgh-hero-head">
        <div class="mgh-eyebrow">
          <img class="mgh-seal" :src="withBase('/seal.svg')" alt="" width="18" height="18" aria-hidden="true" />
          <span class="mgh-brand-en">Marglot</span>
          <span class="mgh-dot" aria-hidden="true">·</span>
          <span class="mgh-brand-zh">朱批</span>
          <span class="mgh-sep" aria-hidden="true"></span>
          <span class="mgh-eyebrow-note">本地 LaTeX 论文协作台</span>
        </div>

        <h1 class="mgh-h1">写论文时，让 AI 对齐你的想法</h1>

        <p class="mgh-sub">
          在页面上逐段批注、逐字看清每一轮改了什么，并把你的写作倾向沉淀下来；多个 AI 会话的进展也在简报里一眼可见。
        </p>

        <div class="mgh-actions">
          <a class="mgh-btn mgh-btn-primary" :href="withBase('/guide/quick-start')">快速开始</a>
          <a class="mgh-btn mgh-btn-secondary" href="https://github.com/yangtaihong59/marglot" target="_blank" rel="noreferrer">
            GitHub
            <svg class="mgh-ext" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <path d="M5.5 3.5h7v7M12.5 3.5L4 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </a>
        </div>
      </div>

      <div class="mgh-stage-wrap">
        <figure class="mgh-stage">
          <button
            type="button"
            class="mgh-frame"
            aria-label="点击查看大图：Marglot 主界面"
            @click="openLightbox('/home/hero-light.webp', '/home/hero-dark.webp', 'Marglot 工作台主界面：目录、中英双栏对照阅读、页边批注与本轮逐字改动对比', 'Marglot 工作台：目录、中英双栏对照、本轮改动与批注卡片在同一页面展开（示例论文内容虚构）')"
          >
            <img
              class="mgh-img mg-only-light"
              :src="withBase('/home/hero-light.webp')"
              width="1760"
              height="1087"
              alt="Marglot 浅色工作台主界面：左侧目录，右侧中英双栏逐段对照、批注卡片与本轮逐字对比"
            />
            <img
              class="mgh-img mg-only-dark"
              :src="withBase('/home/hero-dark.webp')"
              width="1760"
              height="1087"
              alt="Marglot 深色工作台主界面：左侧目录，右侧中英双栏逐段对照、批注卡片与本轮逐字对比"
            />
          </button>
          <figcaption class="mgh-caption">
            示例论文（虚构）中英双栏对照：目录、页边批注、本轮逐字对比与同步状态同屏呈现。点击图片可放大查看。
          </figcaption>
        </figure>
      </div>
    </section>

    <!-- 2. 痛点到做法：三个一组的短利益点 -->
    <section class="mgh-sec mgh-pillars-sec">
      <div class="mgh-wrap">
        <div class="mgh-sec-head">
          <p class="mgh-kicker">从痛点到做法</p>
          <h2 class="mgh-h2">让每一轮人机改稿，都有据可查</h2>
        </div>

        <div class="mgh-pillars">
          <article v-for="item in pillars" :key="item.num" class="mgh-pillar" :class="{ 'is-zhu': item.accent === 'zhu' }">
            <span class="mgh-pillar-num">{{ item.num }}</span>
            <h3 class="mgh-pillar-title">{{ item.title }}</h3>
            <p class="mgh-pillar-body">{{ item.body }}</p>
          </article>
        </div>
      </div>
    </section>

    <!-- 3. 五大能力真实界面展示：交替行 -->
    <section class="mgh-sec mgh-showcase-sec">
      <div class="mgh-wrap">
        <div class="mgh-sec-head mgh-showcase-head">
          <div>
            <p class="mgh-kicker">核心工作流</p>
            <h2 class="mgh-h2">五个界面，接住论文写作的每一环</h2>
          </div>
          <nav class="mgh-jumps" aria-label="功能快速跳转">
            <a v-for="item in showcase" :key="item.id" :href="`#feat-${item.id}`" class="mgh-jump">
              {{ item.label }}
            </a>
          </nav>
        </div>

        <div class="mgh-rows">
          <article
            v-for="(item, idx) in showcase"
            :id="`feat-${item.id}`"
            :key="item.id"
            class="mgh-row"
            :class="{ 'is-rev': idx % 2 === 1, 'is-zhu': item.accent === 'zhu' }"
          >
            <div class="mgh-row-copy">
              <div class="mgh-row-tag">
                <span class="mgh-row-num">{{ item.num }}</span>
                <span>{{ item.label }}</span>
              </div>
              <h3 class="mgh-h3">{{ item.title }}</h3>
              <p class="mgh-row-summary">{{ item.summary }}</p>
              <ul class="mgh-row-points">
                <li v-for="pt in item.points" :key="pt">{{ pt }}</li>
              </ul>
              <a class="mgh-link" :href="withBase(item.link)">
                {{ item.linkText }}
                <span class="mgh-arrow" aria-hidden="true">→</span>
              </a>
            </div>

            <div class="mgh-row-media">
              <div class="mgh-mini-stage">
                <button
                  type="button"
                  class="mgh-frame"
                  :aria-label="`点击查看大图：${item.label}`"
                  @click="openLightbox(item.light, item.dark, item.alt, `${item.label} · ${item.title}`)"
                >
                  <img
                    class="mgh-img mg-only-light"
                    :src="withBase(item.light)"
                    width="1500"
                    height="950"
                    :alt="item.alt"
                  />
                  <img
                    class="mgh-img mg-only-dark"
                    :src="withBase(item.dark)"
                    width="1500"
                    height="950"
                    :alt="item.alt"
                  />
                </button>
              </div>
            </div>
          </article>
        </div>
      </div>
    </section>

    <!-- 4. 一轮协作流程（保留 mg-flow 含义，视觉更轻） -->
    <section class="mgh-sec mgh-flow-sec">
      <div class="mgh-wrap">
        <div class="mgh-sec-head">
          <p class="mgh-kicker">工作闭环</p>
          <h2 class="mgh-h2">一轮协作，五步闭环</h2>
          <p class="mgh-lede">作者在网页上读稿、批注、拍板；AI 经命令行与 MCP 导出、改稿、逐条回复，下一轮只看改动。</p>
        </div>

        <ol class="mgh-flow">
          <li class="mgh-role mgh-r1">作者 · 网页端</li>
          <li class="mgh-role mgh-r2">AI · 命令行与 MCP</li>
          <li
            v-for="s in flowSteps"
            :key="s.n"
            class="mgh-step"
            :class="[`mgh-s${s.n}`, { 'is-zhu': s.zhu }]"
          >
            <span class="mgh-step-n">{{ s.n }}</span>
            <div class="mgh-step-body">
              <strong class="mgh-step-title">{{ s.title }}</strong>
              <span class="mgh-step-desc">
                <template v-if="s.code">
                  {{ s.desc.split(s.code)[0] }}<code>{{ s.code }}</code>{{ s.desc.split(s.code)[1] }}
                </template>
                <template v-else>{{ s.desc }}</template>
              </span>
            </div>
          </li>
        </ol>
      </div>
    </section>

    <!-- 5. 本机跑起来 -->
    <section class="mgh-sec mgh-start-sec">
      <div class="mgh-wrap">
        <div class="mgh-start-box">
          <div class="mgh-start-copy">
            <p class="mgh-kicker">本机运行</p>
            <h2 class="mgh-h2">两分钟在本机跑起来</h2>
            <p class="mgh-lede">
              需要 Python 3.11+ 与 Git，无需前端构建。仓库自带虚构示例论文，启动后打开 <code>http://127.0.0.1:8790/</code>。
            </p>
            <a class="mgh-link" :href="withBase('/guide/quick-start')">
              查看完整安装与配置指南
              <span class="mgh-arrow" aria-hidden="true">→</span>
            </a>
          </div>
          <div class="mgh-start-code vp-doc">
            <slot name="install-code" />
          </div>
        </div>
      </div>
    </section>

    <!-- 6. 收尾按钮带 -->
    <section class="mgh-cta">
      <div class="mgh-wrap mgh-cta-inner">
        <img class="mgh-cta-seal" :src="withBase('/seal.svg')" alt="" width="28" height="28" aria-hidden="true" />
        <h2 class="mgh-cta-title">把下一轮改稿，放进看得清的页面</h2>
        <p class="mgh-cta-sub">
          Marglot 取 margin（页边）与 polyglot（多语）；朱批，取朱笔批于页边之意。本地运行，稿件留在你的仓库里。
        </p>
        <div class="mgh-actions">
          <a class="mgh-btn mgh-btn-primary" :href="withBase('/guide/quick-start')">快速开始</a>
          <a class="mgh-btn mgh-btn-secondary" href="https://github.com/yangtaihong59/marglot" target="_blank" rel="noreferrer">
            GitHub
            <svg class="mgh-ext" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <path d="M5.5 3.5h7v7M12.5 3.5L4 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </a>
        </div>
      </div>
    </section>

    <!-- 轻量大图查看层（无第三方依赖） -->
    <Teleport to="body">
      <div
        v-if="lightbox"
        class="mgh-lb"
        role="dialog"
        aria-modal="true"
        :aria-label="lightbox.caption"
        @click.self="closeLightbox"
      >
        <div class="mgh-lb-box">
          <div class="mgh-lb-bar">
            <span class="mgh-lb-cap">{{ lightbox.caption }}</span>
            <button type="button" class="mgh-lb-close" aria-label="关闭预览" @click="closeLightbox">✕</button>
          </div>
          <img
            class="mgh-lb-img"
            :src="withBase(isDark ? lightbox.dark : lightbox.light)"
            :alt="lightbox.alt"
          />
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.mgh {
  --mgh-wrap: 1120px;
  color: var(--vp-c-text-1);
}

.mgh-wrap {
  max-width: var(--mgh-wrap);
  margin: 0 auto;
  padding: 0 32px;
}

/* ---------- 1. Hero ---------- */
.mgh-hero {
  padding: 68px 0 40px;
}

.mgh-hero-head {
  text-align: center;
  max-width: 820px;
}

.mgh-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 14px 5px 10px;
  border-radius: 999px;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg-soft);
  font-size: 13px;
  line-height: 1;
  color: var(--vp-c-text-2);
}

.mgh-seal {
  display: block;
  width: 17px;
  height: 17px;
}

.mgh-brand-en {
  font-weight: 600;
  color: var(--vp-c-text-1);
}

.mgh-dot {
  color: var(--vp-c-text-3);
}

.mgh-brand-zh {
  font-family: var(--mg-f-display);
  font-weight: 900;
  color: var(--mg-zhu);
}

.mgh-sep {
  width: 1px;
  height: 11px;
  background: var(--vp-c-divider);
  margin: 0 2px;
}

.mgh-eyebrow-note {
  color: var(--vp-c-text-2);
}

.mgh-h1 {
  margin: 24px auto 0;
  font-family: var(--mg-f-display);
  font-size: clamp(34px, 5vw, 56px);
  line-height: 1.16;
  font-weight: 900;
  letter-spacing: -0.02em;
  color: var(--vp-c-text-1);
  text-wrap: balance;
}

.mgh-sub {
  margin: 18px auto 0;
  max-width: 600px;
  font-size: 17.5px;
  line-height: 1.7;
  color: var(--vp-c-text-2);
  text-wrap: pretty;
}

.mgh-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
  margin-top: 28px;
}

.mgh-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 44px;
  padding: 0 24px;
  border-radius: 999px;
  font-size: 15px;
  font-weight: 500;
  text-decoration: none;
  transition: background-color 0.18s ease, border-color 0.18s ease, transform 0.15s ease;
}

.mgh-btn-primary {
  background: var(--mgh-btn-bg);
  color: var(--mgh-btn-fg);
}

.mgh-btn-primary:hover {
  background: var(--mgh-btn-bg-hover);
  color: var(--mgh-btn-fg);
}

.mgh-btn-secondary {
  background: var(--mgh-btn-alt-bg);
  color: var(--vp-c-text-1);
  border: 1px solid var(--mgh-btn-alt-border);
}

.mgh-btn-secondary:hover {
  background: var(--mgh-btn-alt-hover);
  color: var(--vp-c-text-1);
}

.mgh-ext {
  opacity: 0.65;
}

/* Hero screenshot stage */
.mgh-stage-wrap {
  max-width: 1180px;
  margin: 48px auto 0;
  padding: 0 32px;
}

.mgh-stage {
  margin: 0;
  padding: 16px;
  border-radius: 20px;
  background: var(--mgh-stage-bg);
  border: 1px solid var(--mgh-stage-border);
}

.mgh-frame {
  display: block;
  width: 100%;
  padding: 0;
  border: 1px solid var(--mgh-frame-border);
  border-radius: 12px;
  overflow: hidden;
  background: var(--vp-c-bg);
  box-shadow: var(--mgh-frame-shadow);
  cursor: zoom-in;
  transition: transform 0.22s ease, box-shadow 0.22s ease;
}

.mgh-frame:hover {
  transform: translateY(-2px);
}

.mgh-img {
  display: block;
  width: 100%;
  height: auto;
}

.mgh-caption {
  margin: 14px 4px 2px;
  text-align: center;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--vp-c-text-3);
}

/* ---------- Shared section typography ---------- */
.mgh-sec {
  padding: 88px 0;
}

.mgh-sec-head {
  max-width: 680px;
}

.mgh-kicker {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--mg-zhu);
}

.mgh-h2 {
  margin: 0;
  font-family: var(--mg-f-display);
  font-size: clamp(26px, 3.2vw, 38px);
  line-height: 1.24;
  font-weight: 900;
  letter-spacing: -0.015em;
  color: var(--vp-c-text-1);
  text-wrap: balance;
}

.mgh-lede {
  margin: 14px 0 0;
  font-size: 16px;
  line-height: 1.7;
  color: var(--vp-c-text-2);
}

.mgh-lede code {
  font-family: var(--vp-font-family-mono);
  font-size: 0.88em;
  padding: 2px 6px;
  border-radius: 5px;
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
}

/* ---------- 2. Three-up borderless pillars ---------- */
.mgh-pillars-sec {
  padding-top: 72px;
  padding-bottom: 72px;
}

.mgh-pillars {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 44px;
  margin-top: 44px;
}

.mgh-pillar {
  padding-top: 20px;
  border-top: 1px solid var(--vp-c-divider);
}

.mgh-pillar-num {
  display: inline-block;
  font-family: var(--vp-font-family-mono);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--vp-c-brand-1);
  margin-bottom: 10px;
}

.mgh-pillar.is-zhu .mgh-pillar-num {
  color: var(--mg-zhu);
}

.mgh-pillar-title {
  margin: 0;
  font-size: 17px;
  line-height: 1.45;
  font-weight: 700;
  color: var(--vp-c-text-1);
}

.mgh-pillar-body {
  margin: 10px 0 0;
  font-size: 14.5px;
  line-height: 1.75;
  color: var(--vp-c-text-2);
}

/* ---------- 3. Alternating showcase rows ---------- */
.mgh-showcase-sec {
  border-top: 1px solid var(--vp-c-divider);
}

.mgh-showcase-head {
  max-width: none;
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
}

.mgh-jumps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.mgh-jump {
  display: inline-flex;
  align-items: center;
  padding: 6px 13px;
  border-radius: 999px;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg);
  font-size: 13px;
  font-weight: 500;
  color: var(--vp-c-text-2);
  text-decoration: none;
  transition: color 0.16s ease, border-color 0.16s ease, background-color 0.16s ease;
}

.mgh-jump:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-text-3);
  background: var(--vp-c-bg-soft);
}

.mgh-rows {
  display: flex;
  flex-direction: column;
  gap: 96px;
  margin-top: 64px;
}

.mgh-row {
  display: grid;
  grid-template-columns: minmax(0, 5fr) minmax(0, 7fr);
  gap: 52px;
  align-items: center;
  scroll-margin-top: 88px;
}

.mgh-row.is-rev {
  grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
}

.mgh-row.is-rev .mgh-row-copy {
  order: 2;
}

.mgh-row.is-rev .mgh-row-media {
  order: 1;
}

.mgh-row-tag {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--vp-c-brand-1);
  margin-bottom: 12px;
}

.mgh-row.is-zhu .mgh-row-tag {
  color: var(--mg-zhu);
}

.mgh-row-num {
  font-family: var(--vp-font-family-mono);
  font-size: 12px;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--vp-c-brand-soft);
}

.mgh-row.is-zhu .mgh-row-num {
  background: var(--mg-zhu-soft);
}

.mgh-h3 {
  margin: 0;
  font-size: clamp(22px, 2.2vw, 27px);
  line-height: 1.32;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--vp-c-text-1);
  text-wrap: balance;
}

.mgh-row-summary {
  margin: 14px 0 0;
  font-size: 15.5px;
  line-height: 1.75;
  color: var(--vp-c-text-2);
}

.mgh-row-points {
  margin: 16px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mgh-row-points li {
  position: relative;
  padding-left: 16px;
  font-size: 14px;
  line-height: 1.65;
  color: var(--vp-c-text-2);
}

.mgh-row-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.68em;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--vp-c-text-3);
}

.mgh-row.is-zhu .mgh-row-points li::before {
  background: var(--mg-zhu);
}

.mgh-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 20px;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--vp-c-brand-1);
  text-decoration: none;
}

.mgh-row.is-zhu .mgh-link {
  color: var(--mg-zhu);
}

.mgh-link:hover .mgh-arrow {
  transform: translateX(3px);
}

.mgh-arrow {
  display: inline-block;
  transition: transform 0.16s ease;
}

.mgh-mini-stage {
  padding: 12px;
  border-radius: 16px;
  background: var(--mgh-stage-bg);
  border: 1px solid var(--mgh-stage-border);
}

/* ---------- 4. Lightweight 5-step flow ---------- */
.mgh-flow-sec {
  border-top: 1px solid var(--vp-c-divider);
}

.mgh-flow {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  column-gap: 24px;
  row-gap: 0;
  margin: 44px 0 0;
  padding: 0;
  list-style: none;
}

.mgh-role {
  grid-row: 1;
  padding: 0 0 10px;
  border-bottom: 1.5px solid var(--vp-c-divider);
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--vp-c-text-3);
}

.mgh-r1 {
  grid-column: 1 / 4;
}

.mgh-r2 {
  grid-column: 4 / 6;
}

.mgh-step {
  grid-row: 2;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 20px;
}

.mgh-step-n {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg);
  font-family: var(--vp-font-family-mono);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--vp-c-brand-1);
}

.mgh-step.is-zhu .mgh-step-n {
  border-color: transparent;
  background: var(--mg-zhu-soft);
  color: var(--mg-zhu);
}

.mgh-step-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.mgh-step-title {
  font-size: 15.5px;
  font-weight: 700;
  color: var(--vp-c-text-1);
}

.mgh-step-desc {
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--vp-c-text-2);
}

.mgh-step-desc code {
  font-family: var(--vp-font-family-mono);
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
}

/* ---------- 5. Quick start ---------- */
.mgh-start-sec {
  padding-top: 12px;
  padding-bottom: 88px;
}

.mgh-start-box {
  display: grid;
  grid-template-columns: minmax(0, 5fr) minmax(0, 7fr);
  gap: 44px;
  align-items: center;
  padding: 40px 44px;
  border-radius: 20px;
  background: var(--mgh-surface);
  border: 1px solid var(--mgh-stage-border);
}

.mgh-start-code :deep(div[class*='language-']) {
  margin: 0;
  border-radius: 12px;
}

/* ---------- 6. Closing CTA band ---------- */
.mgh-cta {
  border-top: 1px solid var(--vp-c-divider);
  padding: 96px 0 104px;
  text-align: center;
}

.mgh-cta-inner {
  max-width: 780px;
}

.mgh-cta-seal {
  display: block;
  width: 28px;
  height: 28px;
  margin: 0 auto 20px;
}

.mgh-cta-title {
  margin: 0;
  font-family: var(--mg-f-display);
  font-size: clamp(26px, 3.4vw, 38px);
  line-height: 1.24;
  font-weight: 900;
  letter-spacing: -0.015em;
  color: var(--vp-c-text-1);
  text-wrap: balance;
}

.mgh-cta-sub {
  margin: 16px auto 0;
  max-width: 540px;
  font-size: 15.5px;
  line-height: 1.75;
  color: var(--vp-c-text-2);
}

/* ---------- Lightbox ---------- */
.mgh-lb {
  position: fixed;
  inset: 0;
  z-index: 200;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(12, 14, 18, 0.82);
  backdrop-filter: blur(6px);
}

.mgh-lb-box {
  max-width: min(1280px, 95vw);
  max-height: 92vh;
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  overflow: hidden;
  background: var(--vp-c-bg);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow: 0 32px 80px rgba(0, 0, 0, 0.55);
}

.mgh-lb-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--vp-c-divider);
  font-size: 13.5px;
  color: var(--vp-c-text-2);
}

.mgh-lb-close {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 0;
  background: transparent;
  color: var(--vp-c-text-2);
  cursor: pointer;
}

.mgh-lb-close:hover {
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
}

.mgh-lb-img {
  display: block;
  max-width: 100%;
  max-height: calc(92vh - 50px);
  width: auto;
  height: auto;
  object-fit: contain;
}

/* ---------- Responsive ---------- */
@media (max-width: 959px) {
  .mgh-hero {
    padding: 48px 0 28px;
  }

  .mgh-stage-wrap {
    margin-top: 36px;
  }

  .mgh-sec {
    padding: 64px 0;
  }

  .mgh-pillars {
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
    margin-top: 32px;
  }

  .mgh-rows {
    gap: 64px;
    margin-top: 44px;
  }

  .mgh-row,
  .mgh-row.is-rev {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }

  .mgh-row.is-rev .mgh-row-copy,
  .mgh-row.is-rev .mgh-row-media {
    order: initial;
  }

  .mgh-flow {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
    margin-top: 28px;
  }

  .mgh-role {
    grid-column: 1 !important;
    grid-row: auto !important;
    margin-top: 20px;
  }

  .mgh-r1 {
    margin-top: 0;
  }

  .mgh-step {
    grid-row: auto !important;
    flex-direction: row;
    align-items: flex-start;
    gap: 14px;
    padding: 14px 0 4px;
  }

  .mgh-s1 { order: 2; }
  .mgh-s2 { order: 3; }
  .mgh-s3 { order: 4; }
  .mgh-r1 { order: 1; }
  .mgh-r2 { order: 5; }
  .mgh-s4 { order: 6; }
  .mgh-s5 { order: 7; }

  .mgh-start-box {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
    padding: 28px 24px;
  }

  .mgh-cta {
    padding: 72px 0 80px;
  }
}

@media (max-width: 639px) {
  .mgh-wrap,
  .mgh-stage-wrap {
    padding: 0 20px;
  }

  .mgh-hero {
    padding: 36px 0 20px;
  }

  .mgh-eyebrow {
    font-size: 12px;
    padding: 4px 12px 4px 9px;
  }

  .mgh-h1 {
    font-size: 32px;
    line-height: 1.2;
  }

  .mgh-sub {
    font-size: 15.5px;
    line-height: 1.7;
  }

  .mgh-actions {
    gap: 10px;
  }

  .mgh-btn {
    height: 42px;
    padding: 0 20px;
    font-size: 14.5px;
  }

  .mgh-stage {
    padding: 8px;
    border-radius: 14px;
  }

  .mgh-mini-stage {
    padding: 6px;
    border-radius: 12px;
  }

  .mgh-frame {
    border-radius: 8px;
  }

  .mgh-caption {
    font-size: 12.5px;
    text-align: left;
  }

  .mgh-jumps {
    gap: 6px;
  }

  .mgh-jump {
    padding: 5px 11px;
    font-size: 12.5px;
  }

  .mgh-start-box {
    padding: 24px 18px;
    border-radius: 14px;
  }

  .mgh-start-code :deep(pre),
  .mgh-start-code :deep(code) {
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 12.5px;
  }
}
</style>
