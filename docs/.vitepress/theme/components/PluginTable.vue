<script setup lang="ts">
import { plugins, pluginCategories, pluginTiers } from '../../data/plugins'
import { inlineCode } from './inline'

const defaults: Record<string, string> = {
  required: '服务必需',
  on: '默认启用',
  optional: '默认启用（最小预设关闭）',
}

const sections = pluginTiers.map((tier) => ({
  ...tier,
  categories: pluginCategories
    .map((cat) => ({
      ...cat,
      items: plugins.filter((p) => p.tier === tier.id && p.category === cat.id),
    }))
    .filter((cat) => cat.items.length > 0),
}))
</script>

<template>
  <section v-for="sec in sections" :key="sec.id" class="mg-ptier">
    <h3 :id="'tier-' + sec.id" tabindex="-1">{{ sec.title }}</h3>
    <p class="mg-wiring">{{ sec.desc }}</p>
    <div v-for="cat in sec.categories" :key="cat.id" class="mg-ptable">
      <h4 :id="'cat-' + sec.id + '-' + cat.id" tabindex="-1">{{ cat.title }}</h4>
      <p class="mg-wiring" v-html="inlineCode(cat.wiring)" />
      <table>
        <thead>
          <tr><th>插件</th><th>作用与接入点</th><th>默认</th></tr>
        </thead>
        <tbody>
          <tr v-for="p in cat.items" :key="p.name">
            <td><strong>{{ p.displayName }}</strong><br><code>{{ p.name }}</code></td>
            <td>
              <span v-html="inlineCode(p.summary)" />
              <span class="mg-req">接入 <code v-for="h in p.hooks" :key="h" class="mg-hook">{{ h }}</code></span>
              <span v-if="p.requires" class="mg-req">依赖 <code v-for="r in p.requires" :key="r">{{ r }}</code></span>
            </td>
            <td>{{ defaults[p.default] }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.mg-ptier { margin-top: 28px; }
.mg-ptable h4 { margin-top: 22px; }
.mg-wiring { margin: 4px 0 0; color: var(--vp-c-text-2); font-size: 14px; }
.mg-req { display: block; margin-top: 4px; font-size: 13px; color: var(--vp-c-text-2); }
.mg-hook { margin-right: 4px; }
td { vertical-align: top; }
td:first-child code, td:last-child { white-space: nowrap; }
</style>
