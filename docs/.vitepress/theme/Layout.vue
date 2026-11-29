<script setup lang="ts">
import DefaultTheme from 'vitepress/theme'
import HomeShot from './components/HomeShot.vue'
</script>

<!-- 首页在默认主题的 home 布局上只加两处：名字寓意一行、产品截图 -->
<template>
  <DefaultTheme.Layout>
    <template #home-hero-actions-after>
      <p class="mg-name-note">Marglot 取 margin（页边）与 polyglot（多语）；朱批，取朱笔批于页边之意。</p>
    </template>
    <template #home-hero-after>
      <HomeShot />
    </template>
  </DefaultTheme.Layout>
</template>

<style scoped>
.mg-name-note {
  margin: 16px auto 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--vp-c-text-3);
}
</style>
