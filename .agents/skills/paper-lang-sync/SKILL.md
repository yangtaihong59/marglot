---
name: paper-lang-sync
description: 用 Marglot 同步 LaTeX 论文的任意语言版本，检查翻译偏差、记录单语润色并核对各版 PDF。
---

# 论文多语言同步

先读论文的 paper-review.toml，确认工作树、论文 ID、文档 ID、语言和页数要求。旧稿先看 docs/guide/migration.md。以下将 P 换成论文 ID，非正文在每条 sync 命令后加 `--doc 文档ID`。

1. 运行 `marglot sync status --paper P`。有同布局的上次提交或标签时，用 `marglot sync tasks --paper P --since HEAD --to en` 查看相对工作区基准的待办，替换基准和目标语言。核对既有未提交改动，保留其他作者的工作。
2. 按任务指定的来源和目标语言逐段修改。各语言共用稳定的 `%%¶ <id>`，删除号不复用。核对术语表、数字、公式、引用和共享表体。遇到分歧先比较各版，无法确定含义时保留分歧并列出问题。
3. 核对完一段才执行 `marglot sync align --paper P intro-01`。仅单语润色且含义未变时用 `marglot sync align --paper P intro-01 --only en --note grammar`，填入实际语言和原因。不要批量覆盖未核对的记录。
4. 执行 `marglot sync check --paper P` 和 `marglot sync status --paper P`。按清单在各语言主文件目录编译正文和补充材料。对照 PDF 检查页数、公式、图表、引用和排版，报告未解决问题。
5. 需要建立同步点且各段均已同步、检查通过、页数符合要求时执行 `marglot sync mark --paper P`。报告本地标签、变更段号、检查结果及剩余工作。
