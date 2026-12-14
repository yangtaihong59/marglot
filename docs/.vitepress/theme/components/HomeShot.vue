<script setup lang="ts">
import { useData, withBase } from 'vitepress'

const { isDark } = useData()
</script>

<template>
  <figure class="mg-shot">
    <a class="frame" :href="withBase(isDark ? '/review-dark.webp' : '/review-light.webp')" target="_blank" title="查看原图">
      <img class="only-light" :src="withBase('/review-light.webp')" width="2304" height="1440"
           alt="Marglot 审阅界面：左侧是目录，右侧阅读窗口中英两栏逐段对照，本轮改动逐字高亮，段落下方是批注卡片" />
      <img class="only-dark" :src="withBase('/review-dark.webp')" width="2304" height="1440" loading="lazy"
           alt="Marglot 暗色界面中的目录和阅读窗口" />
    </a>
    <figcaption>
      在阅读窗口中对照示例论文（内容虚构）的中英文，<span class="hl">本轮改动逐字标出</span>，<span class="zhu">批注</span>与回复挂在段落下方。
    </figcaption>
  </figure>
</template>

<style scoped>
.mg-shot {
  margin: 0 auto;
  max-width: calc(1152px + 128px);
  padding: 0 64px;
}
.frame {
  display: block;
  border: 1px solid var(--vp-c-divider);
  border-radius: 12px;
  overflow: hidden;
  background: var(--vp-c-bg);
  box-shadow: 0 24px 56px -24px rgba(20, 30, 50, 0.28), 0 2px 6px rgba(20, 30, 50, 0.06);
}
.dark .frame {
  box-shadow: 0 24px 56px -24px rgba(0, 0, 0, 0.7), 0 0 0 1px rgba(255, 255, 255, 0.02);
}
img {
  display: block;
  width: 100%;
  height: auto;
}
.dark .only-light,
html:not(.dark) .only-dark {
  display: none;
}
figcaption {
  margin-top: 14px;
  text-align: center;
  font-size: 14px;
  line-height: 1.7;
  color: var(--vp-c-text-2);
}
.hl {
  color: var(--vp-c-brand-1);
}
.zhu {
  color: var(--mg-zhu);
}
@media (max-width: 959px) {
  .mg-shot { padding: 0 48px; }
}
@media (max-width: 639px) {
  .mg-shot { padding: 0 16px; }
  .frame { border-radius: 8px; }
  figcaption { font-size: 13px; text-align: left; }
}
</style>
