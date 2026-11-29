<script setup lang="ts">
import { defineComponent, h } from 'vue'

const MockFigure = defineComponent({
  props: { on: Boolean },
  setup(props) {
    return () =>
      props.on
        ? h('div', { class: 'fig' }, [
            h('svg', { width: 64, height: 36, viewBox: '0 0 64 36', 'aria-hidden': 'true' }, [
              h('rect', { x: 0.5, y: 0.5, width: 63, height: 35, fill: 'none', stroke: 'currentColor', opacity: 0.35 }),
              h('polyline', {
                points: '4,30 14,22 24,25 34,12 44,16 54,6 60,9',
                fill: 'none',
                stroke: 'currentColor',
                'stroke-width': 1.6,
              }),
            ]),
            h('span', '图 3　不同观测间隔下的位置误差'),
          ])
        : h('div', { class: 'fig off' }, '图 3（图片插件未启用）')
  },
})

// 审阅界面示意：内容全部是虚构的示例论文。st 为插件启用状态，决定示意里出现哪些界面；窄屏才显示手机工具栏。
defineProps<{
  st: Record<string, boolean>
}>()
</script>

<template>
  <div class="mock">
    <div class="mock-bar">
      <strong>示例论文</strong>
      <span class="pill">正文 ▾</span>
      <span class="sp" />
      <span v-if="st.pages" class="pill">11 / 12 页</span>
      <span v-if="st['diff-view']" class="pill">基准：第 2 轮</span>
      <span v-if="st['reading-progress']" class="pill"><span class="ring" aria-hidden="true" />62%</span>
      <span class="pill zhu">批注 3</span>
    </div>

    <div class="mock-body">
      <div v-if="st.toc" class="toc">
        <div>I 引言</div>
        <div>II 方法</div>
        <div class="cur">III 结果 <b>2</b></div>
        <div>IV 讨论</div>
      </div>
      <div v-else />

      <div class="paras">
        <div class="para focus">
          <span class="pid">
            ¶ res-04
            <span v-if="st['sync-badges']" class="badge ok">已同步</span>
            <span v-if="st['evidence-ui']" class="badge ev">证据 2/2</span>
          </span>
          <div class="zh">
            在观测稀疏时，滤波误差<template v-if="st['diff-view']"><del>明显</del><ins>降低 38%</ins></template><template v-else>降低 38%</template>，其中增益
            <span v-if="st.katex" class="math">K<sub>k</sub> = P<sub>k</sub>H<sup>⊤</sup>S<sub>k</sub><sup>−1</sup></span>
            <span v-else class="math src">K_k=P_kH^\top S_k^{-1}</span>
            随新息自适应调整。
          </div>
          <div class="en">
            With sparse observations the filtering error
            <template v-if="st['diff-view']"><del>drops markedly</del> <ins>drops by 38%</ins></template><template v-else>drops by 38%</template>,
            where the gain
            <span v-if="st.katex" class="math">K<sub>k</sub></span><span v-else class="math src">K_k</span>
            adapts to the innovation.
          </div>
          <div class="inline-note" :class="{ 'rail-on': st.rail }">
            <div class="note"><span class="who">作者 · 第 3 轮</span>“明显”太主观，换成具体数字。</div>
            <div class="note reply"><span class="who">回复</span>已改为“降低 38%”，英文同步。</div>
          </div>
        </div>

        <div v-if="st.floats" class="para figrow"><MockFigure :on="st.figures" /></div>

        <div class="para">
          <span class="pid">
            ¶ res-05
            <span v-if="st['sync-badges']" class="badge stale">英文待同步</span>
          </span>
          <div class="zh">观测间隔超过 20 s 后，两种方法的差距继续拉大。</div>
          <div class="en">The gap keeps widening once the interval exceeds 20 s.</div>
        </div>

        <div v-if="!st.floats" class="para figrow"><MockFigure :on="st.figures" /></div>
      </div>

      <div v-if="st.rail" class="rail">
        <div class="note"><span class="who">作者 · 第 3 轮</span>“明显”太主观，换成具体数字。</div>
        <div class="note reply"><span class="who">回复</span>已改为“降低 38%”，英文同步。</div>
      </div>
      <div v-else />
    </div>

    <div v-if="st['mobile-dock']" class="dock">
      <span>目录</span><span>批注</span><span>未读 ↓</span><span>设置</span>
    </div>
  </div>
</template>


<style scoped>
.mock {
  background: var(--mg-sheet);
  border: 1px solid var(--mg-rule);
  border-radius: 10px;
  box-shadow: 0 18px 40px -24px rgba(20, 30, 50, 0.35);
  overflow: hidden;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--mg-ink);
  font-family: var(--mg-f-body);
}
.mock-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--mg-rule);
  background: var(--mg-wash);
  font-size: 12.5px;
  flex-wrap: wrap;
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid var(--mg-rule);
  background: var(--mg-sheet);
  white-space: nowrap;
}
.pill.zhu { border-color: var(--mg-zhu); color: var(--mg-zhu); }
.sp { flex: 1; }
.ring {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: conic-gradient(var(--mg-blue) 0 62%, var(--mg-rule) 62% 100%);
  -webkit-mask: radial-gradient(circle, transparent 4.5px, #000 5px);
  mask: radial-gradient(circle, transparent 4.5px, #000 5px);
}
.mock-body { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; }
.toc { width: 118px; border-right: 1px solid var(--mg-rule); padding: 12px 10px; font-size: 12px; color: var(--mg-muted); }
.toc div { padding: 3px 6px; border-radius: 4px; display: flex; justify-content: space-between; gap: 6px; }
.toc .cur { background: var(--mg-wash); color: var(--mg-ink); font-weight: 500; }
.toc b { font-weight: 500; color: var(--mg-blue); }
.paras { padding: 14px; min-width: 0; display: grid; gap: 12px; }
.para {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
  padding: 10px 10px 8px;
  border-radius: 6px;
  border: 1px solid transparent;
  position: relative;
}
.para.focus { border-color: var(--mg-rule); background: color-mix(in srgb, var(--mg-wash) 55%, transparent); }
.para.figrow { padding-top: 2px; padding-bottom: 2px; }
.pid {
  position: absolute;
  top: -9px;
  left: 8px;
  font-family: var(--mg-f-mono);
  font-size: 10.5px;
  color: var(--mg-muted);
  background: var(--mg-sheet);
  padding: 0 4px;
  display: flex;
  gap: 6px;
  align-items: center;
}
.badge { font-family: var(--mg-f-body); font-size: 10.5px; padding: 0 5px; border-radius: 3px; border: 1px solid var(--mg-rule); }
.badge.ok { color: var(--mg-add-ink); border-color: var(--mg-add-ink); }
.badge.ev { color: var(--mg-blue); border-color: var(--mg-blue); }
.badge.stale { color: var(--mg-del-ink); border-color: var(--mg-del-ink); }
.en { color: var(--mg-muted); font-family: Georgia, 'Times New Roman', serif; font-size: 13px; }
ins { background: var(--mg-add); color: var(--mg-add-ink); text-decoration: none; border-radius: 2px; padding: 0 1px; }
del { background: var(--mg-del); color: var(--mg-del-ink); border-radius: 2px; padding: 0 1px; }
.math { font-family: 'Times New Roman', Georgia, serif; font-style: italic; white-space: nowrap; }
.math.src { font-family: var(--mg-f-mono); font-style: normal; font-size: 0.85em; color: var(--mg-muted); white-space: normal; word-break: break-all; }
.fig { grid-column: 1 / -1; }
.figrow :deep(.fig) {
  grid-column: 1 / -1;
  border: 1px dashed var(--mg-rule);
  border-radius: 6px;
  padding: 8px;
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 12px;
  color: var(--mg-muted);
}
.figrow :deep(.fig svg) { flex: none; }
.figrow :deep(.fig.off) { justify-content: center; font-style: italic; }
.figrow { grid-template-columns: minmax(0, 1fr); }
.rail { width: 150px; border-left: 1px solid var(--mg-rule); padding: 12px 10px; display: grid; align-content: start; gap: 10px; }
.note {
  border-left: 2px solid var(--mg-zhu);
  background: var(--mg-zhu-wash);
  padding: 6px 8px;
  border-radius: 0 4px 4px 0;
  font-size: 12px;
  line-height: 1.5;
}
.note .who { font-size: 10.5px; color: var(--mg-zhu); font-weight: 700; display: block; }
.note.reply { border-left-color: var(--mg-blue); background: var(--mg-wash); }
.note.reply .who { color: var(--mg-blue); }
.inline-note { grid-column: 1 / -1; display: grid; gap: 8px; }
.inline-note.rail-on { display: none; }
.dock {
  display: none;
  justify-content: space-around;
  border-top: 1px solid var(--mg-rule);
  padding: 7px 4px;
  font-size: 12px;
  color: var(--mg-muted);
  background: var(--mg-wash);
}

@media (max-width: 640px) {
  .toc, .rail { display: none; }
  .mock-body { grid-template-columns: minmax(0, 1fr); }
  .para { grid-template-columns: minmax(0, 1fr); }
  /* 窄屏没有侧栏，批注总在段下 */
  .inline-note.rail-on { display: grid; }
  .dock { display: flex; }
}
</style>
