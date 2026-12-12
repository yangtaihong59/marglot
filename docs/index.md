---
layout: home
title: Marglot · 朱批
titleTemplate: 人与 AI 共同写作 LaTeX 论文
pageClass: mg-home

hero:
  name: Marglot · <span class="mg-zhu">朱批</span>
  text: 人与 AI 共同写作 LaTeX 论文的<span class="mg-nb">协作工作台</span>
  tagline: 作者在页面上读稿、批注、定方向；AI 经命令行与 MCP 改稿、编译、回复。<br>同一份稿件、同一套段落编号，每一轮往返都看得清。
  actions:
    - theme: brand
      text: 快速开始
      link: /guide/quick-start
    - theme: alt
      text: 插件
      link: /plugins/
    - theme: alt
      text: GitHub
      link: https://github.com/yangtaihong59/marglot

features:
  - icon: '<svg class="mg-ic-zhu" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="7.5" height="16" rx="1.5"/><rect x="13.5" y="4" width="7.5" height="16" rx="1.5"/><path d="M5.5 8.5h2.5M5.5 12h2.5M16 8.5h2.5M16 12h2.5"/></svg>'
    title: 批注即任务
    details: 中英稿件按段落编号并排对齐，选中文字写批注。提交一轮后 AI 导出批注、改稿并逐条回复；AI 也可以写批注，标为“待你看”。
    link: /guide/workflow
    linkText: 一轮协作
  - icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4h-4"/><path d="M9 12.5l2 2 4-4.5"/></svg>'
    title: 多轮修改与本轮改动
    details: 每轮提交时记下稿件快照。下一轮以它为基准逐字标出中英两侧的增删，可以只看改过的段落，一眼看清 AI 改了什么。
    link: /guide/workflow#对比基准
    linkText: 对比基准
  - icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8h14l-3.5-3.5"/><path d="M20 16H6l3.5 3.5"/></svg>'
    title: 中英同步检查
    details: 每段标出中文改动后英文是否跟上，未同步的段落一键筛出。同步脚本只依赖 Python 标准库。
    link: /guide/manuscript#paragraph-ids
    linkText: 段落编号与同步
  - icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v4M12 8H6v4M12 8h6v4M6 12v4M18 12v4"/><circle cx="12" cy="4" r="1.2"/></svg>'
    title: 论证骨架与主旨
    details: 作者写主旨，AI 抽出“全文 → 节 → 段 → 句”的骨架并检查断裂、要点过多和读着散的段；盲读对照显示读者实际读懂了什么。
    link: /skeleton
    linkText: 论证骨架
  - icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3.5v4M15 3.5v4"/><path d="M6.5 7.5h11V11a5.5 5.5 0 0 1-11 0z"/><path d="M12 16.5v4"/></svg>'
    title: 万物皆插件
    details: 核心只管注册、生命周期、事件与数据契约。LaTeX 解析、公式、对比、同步都是插件，第三方插件用同一套接口。
    link: /plugins/
    linkText: 插件总览
  - icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="M7 10l3 2.5L7 15"/><path d="M12.5 15H17"/></svg>'
    title: AI 与作者同样能操作
    details: 网页能做的事，命令行和 MCP 都能做：批注、提交一轮、导出、回复、编译，以及让作者的页面跳到某一句。插件新增的命令自动同时获得命令行与 MCP 入口。
    link: /guide/mcp
    linkText: 命令行与 MCP
---

<section class="mg-flow-sec">

## 一轮协作

<p class="mg-lede">作者在网页上读稿、写批注；AI（或合作者）用命令行与 MCP 导出、改稿、回复，作者下一轮只看改动。</p>

<ol class="mg-flow">
  <li class="role r1">作者 · 网页</li>
  <li class="step"><span class="n">1</span><b>对照阅读</b><span>中英逐段并排</span></li>
  <li class="step zhu"><span class="n">2</span><b>页边批注</b><span>选中文字写批注</span></li>
  <li class="step"><span class="n">3</span><b>提交一轮</b><span>记下稿件快照</span></li>
  <li class="role r2">AI · 命令行与 MCP</li>
  <li class="step"><span class="n">4</span><b>导出与改稿</b><span><code>export</code> 出批注清单</span></li>
  <li class="step"><span class="n">5</span><b>逐条回复</b><span><code>reply</code> 写回每条批注</span></li>
</ol>

</section>

<section class="mg-start">
<div class="mg-start-text">

## 本机跑起来

<p class="mg-lede">需要 Python 3.11+ 与 Git，无需前端构建。仓库自带一篇示例论文，启动后打开 <code>http://127.0.0.1:8790/</code>。</p>

[完整指南 →](./guide/quick-start)

</div>
<div class="mg-start-code">

```bash
git clone https://github.com/yangtaihong59/marglot
cd marglot
pip install -r requirements.txt
python -m marglot serve --paper example
```

</div>
</section>
