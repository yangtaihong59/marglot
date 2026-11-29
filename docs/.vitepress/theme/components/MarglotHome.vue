<script setup lang="ts">
import { ref } from 'vue'
import { withBase } from 'vitepress'
import ReviewMock from './ReviewMock.vue'
import { plugins, pluginGroups } from '../../data/plugins'
import { inlineCode } from './inline'

const allOn: Record<string, boolean> = Object.fromEntries(plugins.map((p) => [p.name, true]))

const groups = pluginGroups.map((g) => ({
  ...g,
  items: plugins.filter((p) => p.group === g.id),
}))

const copied = ref('')
async function copy(id: string) {
  const el = document.getElementById(id)
  if (!el) return
  try {
    await navigator.clipboard.writeText(el.innerText)
    copied.value = id
    setTimeout(() => (copied.value = ''), 1500)
  } catch {
    const r = document.createRange()
    r.selectNodeContents(el)
    const s = getSelection()
    s?.removeAllRanges()
    s?.addRange(r)
  }
}
</script>

<template>
  <div class="mg-home">
    <div class="wrap">
      <div class="hero">
        <div>
          <p class="eyebrow">中英双语 LaTeX 论文审阅</p>
          <h1>在页边，<br />给两种语言的稿子<span class="zhu">批注</span>。</h1>
          <p class="lede">逐段并排读完整篇论文，在段落上写批注，提交一轮后批量改稿、逐条回复。下一轮打开时，改了什么一目了然。</p>
          <p class="name-note">Marglot 取 margin（页边）与 polyglot（多语）。中文名“朱批”，取古人以朱笔在页边批注之意。</p>
          <div class="cta">
            <a class="btn primary" :href="withBase('/guide/quick-start')">快速开始</a>
            <a class="btn" href="#plugins">看插件架构</a>
            <a class="btn" href="https://github.com/yangtaihong59/marglot">GitHub</a>
          </div>
        </div>
        <div aria-label="审阅界面示意">
          <ReviewMock :st="allOn" />
        </div>
      </div>

      <section id="flow">
        <p class="eyebrow">一轮审阅</p>
        <h2>从读到改，批注不丢</h2>
        <div class="flow">
          <div class="step"><h3>对照阅读</h3><span class="who-tag">作者</span><p>中文主稿与英文稿按 <code>%%¶</code> 段落编号对齐，左右并排。</p></div>
          <div class="step zhu"><h3>页边批注</h3><span class="who-tag">作者</span><p>选中文字写批注，断网时先存成草稿，联网后再发出。</p></div>
          <div class="step"><h3>提交一轮</h3><span class="who-tag">作者</span><p>一次提交覆盖全部文档，并在 git 里记下这一轮的稿件快照。</p></div>
          <div class="step"><h3>导出与改稿</h3><span class="who-tag">协作者 / AI</span><p><code>export</code> 导出成清单，按清单批量修改稿件。</p></div>
          <div class="step"><h3>逐条回复</h3><span class="who-tag">协作者 / AI</span><p><code>reply</code> 写回每条批注；下一轮以快照为基准显示改动。</p></div>
        </div>
        <p class="more"><a :href="withBase('/guide/workflow')">一轮审阅的完整流程 →</a></p>
      </section>

      <section id="features">
        <p class="eyebrow">功能</p>
        <h2>为长篇、多文档、多轮修改而做</h2>
        <div class="feat">
          <div><h3>一篇论文，多份文档</h3><p>正文、补充材料、cover letter、审稿回复在顶栏切换。文档清单写在 <code>paper-review.toml</code>，没写时自动识别。</p></div>
          <div><h3>本轮改了什么</h3><p>以上一轮快照、同步点或 HEAD 为基准，逐段显示增删；可以只看本轮改过的段落。</p></div>
          <div><h3>中英是否同步</h3><p>每段标出中文改了之后英文是否跟上，未同步的段落一键筛出。</p></div>
          <div><h3>公式、图表照原样</h3><p>KaTeX 本地排版；图表按逻辑位置插在段落之间，PDF 图自动生成预览。</p></div>
          <div><h3>证据核实</h3><p>正文里的主张逐条挂上原文证据和双重核实签名，在段落旁的抽屉里查看与确认。</p></div>
          <div><h3>手机和平板也能批</h3><p>窄屏改成单栏，常用操作放在底部工具栏；阅读进度逐段记下，换设备接着读。</p></div>
        </div>
      </section>

      <section id="plugins">
        <div class="plug-intro">
          <div>
            <p class="eyebrow">架构</p>
            <h2>万物皆插件</h2>
            <p class="intro-text">核心只管注册、生命周期、事件和数据契约。LaTeX 解析、公式、对比、同步、导出、编译、证据，连目录和阅读进度在内，都是插件。内置插件和第三方插件用同一套接口。</p>
          </div>
          <div class="core">
            <h3>核心只做五件事</h3>
            <ol>
              <li>论文、文档与插件的注册，依赖解析</li>
              <li>段落模型与中英对齐（按 <code>%%¶</code> 编号合并）</li>
              <li>批注存储的协议</li>
              <li>HTTP、访问守卫与事件总线</li>
              <li>插件加载：后端 <code>PluginHost</code>，前端 <code>plugins.js</code></li>
            </ol>
          </div>
        </div>

        <div class="tbl-wrap">
          <table>
            <thead><tr><th>类别</th><th>内置插件</th><th>接入方式</th></tr></thead>
            <tbody>
              <tr v-for="g in groups" :key="g.id">
                <td>{{ g.title }}</td>
                <td>
                  <span v-for="p in g.items" :key="p.name" class="pname">
                    <code>{{ p.name }}</code><span v-if="p.default === 'public-off'" class="off-pub">公开版默认关</span>
                  </span>
                </td>
                <td v-html="inlineCode(g.wiring)" />
              </tr>
            </tbody>
          </table>
        </div>
        <p class="more"><a :href="withBase('/plugins/')">全部内置插件 →</a>　<a :href="withBase('/plugins/authoring')">写一个插件 →</a></p>
      </section>

      <section id="start">
        <p class="eyebrow">上手</p>
        <h2>本机运行，或写一个插件</h2>
        <div class="code-grid">
          <div class="code">
            <div class="cap"><span>启动服务（只监听 127.0.0.1）</span><button class="copy" type="button" @click="copy('mg-c1')">{{ copied === 'mg-c1' ? '已复制' : '复制' }}</button></div>
<pre id="mg-c1" v-pre><span class="cm"># Python 3.11+；无需前端构建</span>
pip install -r requirements.txt
python -m marglot serve --paper example

<span class="cm"># 远程查看：SSH 端口转发后打开 http://127.0.0.1:8790/</span>
ssh -N -L 8790:127.0.0.1:8790 &lt;服务器别名&gt;

<span class="cm"># 提交一轮之后</span>
python -m marglot export --paper example --round latest
python -m marglot reply  --paper example --batch replies.json</pre>
          </div>
          <div class="code">
            <div class="cap"><span>最小插件（entry points 分发，配置里点名才加载）</span><button class="copy" type="button" @click="copy('mg-c2')">{{ copied === 'mg-c2' ? '已复制' : '复制' }}</button></div>
<pre id="mg-c2" v-pre><span class="kw">from</span> marglot.plugins <span class="kw">import</span> Plugin, PluginContext

<span class="kw">def</span> setup(ctx: PluginContext) -&gt; None:
    <span class="kw">def</span> routes(app, services):
        @app.get(<span class="st">"/api/x-hello"</span>)
        <span class="kw">def</span> hello() -&gt; dict:
            <span class="kw">return</span> {<span class="st">"greeting"</span>: ctx.config.get(<span class="st">"greeting"</span>, <span class="st">"hello"</span>)}
    ctx.add_routes(routes)
    ctx.on(<span class="st">"round.submitted"</span>, <span class="kw">lambda</span> submitted, **kw: ...)

PLUGIN = Plugin(name=<span class="st">"hello"</span>, version=<span class="st">"0.1"</span>,
                summary=<span class="st">"示例"</span>, setup=setup, default=False)

<span class="cm"># config.toml</span>
<span class="cm"># [plugins]</span>
<span class="cm"># enable = ["hello"]</span></pre>
          </div>
        </div>

        <div class="compat">
          <div>
            <h3>稿件怎么组织</h3>
            <ul>
              <li><code>zh/</code> 放中文主稿，是唯一的源头；英文稿与之逐段对应</li>
              <li>每段以 <code>%%¶ &lt;id&gt;</code> 起头，编号定下后不再改</li>
              <li><code>shared/</code> 放两种语言共用的宏和表体</li>
            </ul>
            <p class="more"><a :href="withBase('/guide/manuscript')">稿件组织 →</a></p>
          </div>
          <div>
            <h3>从 paper-review 升级</h3>
            <ul>
              <li>旧入口 <code>python -m paper_review</code> 仍可用，会转发到新入口</li>
              <li>环境变量 <code>MARGLOT_*</code> 优先，旧前缀 <code>PAPER_REVIEW_*</code> 照常接受</li>
              <li>批注库、轮次快照 <code>refs/paper-review/…</code>、<code>paper-review.toml</code> 保持原名，旧数据原样可读</li>
            </ul>
            <p class="more"><a :href="withBase('/guide/upgrade')">升级说明 →</a></p>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.mg-home {
  background: var(--mg-paper);
  color: var(--mg-ink);
  font-family: var(--mg-f-body);
  font-size: 16px;
  line-height: 1.7;
  padding-inline: 16px;
}
.wrap { max-width: 1120px; margin: 0 auto; }
a { color: var(--mg-blue); }
a:focus-visible, button:focus-visible { outline: 2px solid var(--mg-blue); outline-offset: 2px; }
h1, h2, h3 { text-wrap: balance; margin: 0; }
h2 { font-family: var(--mg-f-display); font-weight: 900; font-size: clamp(26px, 3.4vw, 34px); line-height: 1.25; }
h3 { font-size: 17px; font-weight: 700; }
p { margin: 0; }
.eyebrow { font-family: var(--mg-f-mono); font-size: 12px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--mg-muted); margin-bottom: 6px; }
code { font-family: var(--mg-f-mono); font-size: 0.88em; }
section { padding-block: 56px; border-top: 1px solid var(--mg-rule); }
.more { margin-top: 20px; font-size: 14px; }
.more a { text-decoration: none; margin-right: 12px; }
.more a:hover { text-decoration: underline; }

.hero { display: grid; grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.2fr); gap: 48px; align-items: center; padding-block: 48px 64px; }
.hero h1 { font-family: var(--mg-f-display); font-weight: 900; font-size: clamp(36px, 4.6vw, 54px); line-height: 1.12; letter-spacing: -0.01em; }
.hero h1 .zhu { color: var(--mg-zhu); }
.lede { margin-top: 20px; font-size: 18px; color: var(--mg-muted); max-width: 30em; }
.name-note { margin-top: 18px; font-size: 14px; color: var(--mg-muted); max-width: 34em; border-left: 2px solid var(--mg-zhu); padding-left: 12px; }
.cta { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 28px; }
.btn {
  display: inline-flex; align-items: center; gap: 8px; padding: 10px 16px; border-radius: 6px; font-size: 15px; font-weight: 500;
  text-decoration: none; border: 1px solid var(--mg-rule); color: var(--mg-ink); background: var(--mg-sheet); cursor: pointer; font-family: inherit;
}
.btn.primary { background: var(--mg-ink); color: var(--mg-paper); border-color: var(--mg-ink); }
.btn.small { padding: 4px 10px; font-size: 13px; margin-top: 8px; }

.flow { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); margin-top: 32px; counter-reset: s; }
.step { padding: 0 18px 0 0; position: relative; }
.step::before {
  counter-increment: s; content: counter(s); display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%;
  border: 1.5px solid var(--mg-ink); font-family: var(--mg-f-mono); font-size: 13px; margin-bottom: 12px; background: var(--mg-paper); position: relative; z-index: 1;
}
.step::after { content: ''; position: absolute; top: 14px; left: 28px; right: 0; border-top: 1.5px dashed var(--mg-rule); }
.step:last-child::after { display: none; }
.step.zhu::before { border-color: var(--mg-zhu); color: var(--mg-zhu); }
.step p { font-size: 14px; color: var(--mg-muted); margin-top: 6px; }
.who-tag { font-size: 12px; font-family: var(--mg-f-mono); color: var(--mg-muted); }

.feat { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 28px 36px; margin-top: 32px; }
.feat p { font-size: 14.5px; color: var(--mg-muted); margin-top: 6px; }
.feat h3::before { content: ''; display: inline-block; width: 8px; height: 8px; background: var(--mg-ink); margin-right: 8px; vertical-align: 2px; transform: rotate(45deg); }

.plug-intro { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 40px; align-items: start; }
.intro-text { margin-top: 14px; color: var(--mg-muted); }
.core { margin-top: 18px; border: 1.5px solid var(--mg-ink); border-radius: 8px; padding: 14px 16px; background: var(--mg-sheet); }
.core ol { margin: 8px 0 0; padding-left: 20px; font-size: 14.5px; list-style: decimal; }
.core ol li { padding: 2px 0; }

.tbl-wrap { overflow-x: auto; margin-top: 28px; border: 1px solid var(--mg-rule); border-radius: 8px; background: var(--mg-sheet); }
table { border-collapse: collapse; width: 100%; font-size: 13.5px; min-width: 640px; margin: 0; display: table; }
th, td { text-align: left; padding: 8px 12px; border: 0; border-bottom: 1px solid var(--mg-rule); vertical-align: top; }
th { font-size: 12px; color: var(--mg-muted); font-weight: 500; background: var(--mg-wash); }
tr { background: transparent !important; border: 0; }
tr:last-child td { border-bottom: 0; }
td :deep(code) { white-space: nowrap; font-family: var(--mg-f-mono); font-size: 0.88em; }
.pname { display: inline-block; margin: 0 10px 2px 0; }
.off-pub { color: var(--mg-muted); font-size: 11.5px; white-space: nowrap; margin-left: 4px; padding: 0 6px; border: 1px dashed var(--mg-muted); border-radius: 999px; }

.code-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 28px; margin-top: 28px; }
.code { position: relative; background: var(--mg-wash); border: 1px solid var(--mg-rule); border-radius: 8px; min-width: 0; }
.code pre { margin: 0; padding: 14px 16px; overflow-x: auto; font-family: var(--mg-f-mono); font-size: 12.8px; line-height: 1.6; color: var(--mg-ink); }
.code .cap { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 10px 6px 16px; border-bottom: 1px solid var(--mg-rule); font-size: 12px; color: var(--mg-muted); }
.copy { font: inherit; font-size: 12px; background: none; border: 1px solid var(--mg-rule); border-radius: 4px; padding: 2px 8px; color: var(--mg-ink); cursor: pointer; flex: none; }
.cm { color: var(--mg-muted); }
.kw { color: var(--mg-blue); font-weight: 500; }
.st { color: var(--mg-add-ink); }

.compat { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 40px; margin-top: 32px; font-size: 14.5px; }
.compat ul { margin: 8px 0 0; padding-left: 18px; color: var(--mg-muted); list-style: disc; }
.compat li { padding: 2px 0; }

@media (max-width: 900px) {
  .hero, .plug-intro, .code-grid, .compat { grid-template-columns: minmax(0, 1fr); }
  .feat { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .flow { grid-template-columns: minmax(0, 1fr); gap: 18px; }
  .step { padding: 0 0 0 44px; }
  .step::before { position: absolute; left: 0; top: 0; margin: 0; }
  .step::after { display: none; }
}
@media (max-width: 640px) {
  .feat { grid-template-columns: minmax(0, 1fr); }
  .hero { padding-block: 28px 48px; gap: 32px; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; }
}
</style>
