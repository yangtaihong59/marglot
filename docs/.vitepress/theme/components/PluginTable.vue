<script setup lang="ts">
import { plugins, pluginGroups } from '../../data/plugins'
import { inlineCode } from './inline'

const defaults: Record<string, string> = {
  required: '必须启用',
  on: '启用',
  'public-off': '公开版关闭',
}
const groups = pluginGroups.map((g) => ({ ...g, items: plugins.filter((p) => p.group === g.id) }))
</script>

<template>
  <div v-for="g in groups" :key="g.id" class="mg-ptable">
    <h3 :id="'group-' + g.id" tabindex="-1">{{ g.title }}</h3>
    <p class="mg-wiring" v-html="inlineCode(g.wiring)" />
    <table>
      <thead>
        <tr><th>插件</th><th>作用与接入点</th><th>默认</th></tr>
      </thead>
      <tbody>
        <tr v-for="p in g.items" :key="p.name">
          <td><code>{{ p.name }}</code></td>
          <td>
            <span v-html="inlineCode(p.summary)" />
            <span class="mg-req">接入 <code v-for="h in p.hooks" :key="h" class="mg-hook">{{ h }}</code></span>
            <span v-if="p.requires" class="mg-req">依赖 <code v-for="r in p.requires" :key="r">{{ r }}</code></span>
          </td>
          <td :class="{ 'mg-off': p.default === 'public-off' }">{{ defaults[p.default] }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.mg-ptable h3 { margin-top: 32px; }
.mg-wiring { margin: 4px 0 0; color: var(--vp-c-text-2); font-size: 14px; }
.mg-req { display: block; margin-top: 4px; font-size: 13px; color: var(--vp-c-text-2); }
.mg-hook { margin-right: 4px; }
td { vertical-align: top; }
td:first-child code, td:last-child { white-space: nowrap; }
</style>
