---
layout: doc
aside: false
sidebar: false
title: 观看演示
description: 从选中一句话、写下批注，到回看回复并接受，一轮双语论文审阅的真实操作。
---

<script setup>
import { withBase } from 'vitepress'
</script>

# 一轮双语论文审阅

「稳定的结果」指重复运行，还是换了数据集也稳定？选中这几个字写下问题，收到回复后回到原句核对。

<video controls playsinline preload="metadata" :poster="withBase('/demo/poster.jpg')" :src="withBase('/demo/review.mp4')" style="width:100%;border-radius:10px;border:1px solid var(--vp-c-divider)" aria-label="Marglot 双语审阅演示，含中文字幕，无声"></video>

<a :href="withBase('/demo/review.mp4')">直接观看 MP4</a> · [从示例稿开始](/guide/quick-start) · [查看审阅流程](/guide/workflow)

这段无声录屏使用虚构示例稿。选中文字，点击「批注」，输入问题后按 Enter 保存。点击「提交批注」核对本轮内容并提交。刷新后点击「待确认」，对照原句查看回复，满意时点击「接受」。

演示回复已预先写好，通过 Marglot 命令行录入。实际审阅时，由合作者或你接入的 AI 助手回复。
