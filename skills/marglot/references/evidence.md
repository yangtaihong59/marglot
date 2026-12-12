# 按段核验证据

先看 `paper(action="list")` 确认论文和文档。下列命令都在工具目录下运行，P 是论文 ID，M 是当前核验模型。默认文档 main，附录全程传 `--doc supp`，尤其是 show。MCP 使用 evidence 领域，先用 `action="help",topic="sign"` 看签名参数。

## 独立核验

```bash
python -m marglot evidence list --paper P --doc main --blind --unsigned-by M --json
python -m marglot evidence list --paper P --doc main --blind --unsigned-by M --json --para rel-01
python -m marglot evidence show --paper P --doc main --claim c0001 --blind
python -m marglot evidence show --paper P --doc main --claim c0001 --blind --full
```

1. 用 paras 选段，再用 claims 选主张。可直接复用 nextSteps，保留 blind。批量筛查先收齐 ID 再签，避免集合变化导致翻页漏项。
2. show 的 evidence 序号从 1 开始，与机械检查一致。按条对照原 PDF 和完整摘录，核对页码、上下文、译文与主张范围。摘要、未读页和空页都不能证明原件缺项。
3. 签名前再次读取该条 `--blind --full`，确认 check.hash 与核验时一致。变动则重核。禁止凭摘要或 TSV 短哈希签名。确需签名才传 `--claim C --hash H --model M --verdict V --reason "理由"` 给 `evidence sign --paper P`。写后只读复查。

## 查来源和共享笔记

- `evidence sources` 跨文档列出缺 PDF 的主张 ID，加 `--claim C` 读全部键和缺项。预览省略 write 和 pdf_search，后者可能复制 PDF。未写回的来源以预览为准。
- `evidence refnote --op list` → `--op list --status reading` 或 `--op list --key K`。缺篇只查元数据不会建模板。已有笔记才直接读 `evidence refnote --key K`，缺失时该命令会新建模板，要先确认有意创建。
- 机械核对用 `evidence check --failed-only` → `evidence check --claim C`，查看不带 write。失败筛选只改变显示，写回仍覆盖所选检查范围。
