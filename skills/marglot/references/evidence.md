# 按段核验证据

先看 `paper(action="list")` 确认论文和文档。下列命令都在工具目录下运行，P 是论文 ID，M 是当前核验模型。默认文档 main，附录全程传 `--doc supp`，尤其是 show。MCP 使用 evidence 领域，先用 `action="help",topic="sign"` 看签名参数。

## 独立核验

```bash
python -m marglot evidence list --paper P --doc main --blind --unsigned-by M --json
python -m marglot evidence list --paper P --doc main --blind --unsigned-by M --json --para rel-01
python -m marglot evidence show --paper P --doc main --claim c0001 --blind
```

1. 用 paras 选段，再用 claims 选主张。可直接复用 nextSteps，保留 blind。批量筛查先收齐 ID 再签，避免集合变化导致翻页漏项。
2. show 直接返回单条原件。按 evidence 数组顺序从 1 起计数，对应机械检查序号。按条对照原 PDF 和完整摘录，核对页码、上下文、译文与主张范围。摘要、未读页和空页都不能证明原件缺项。
3. 签名前用 `show --blind` 再读该条，确认 check.hash 与核验时一致。变动则重核。禁止凭摘要或 TSV 短哈希签名。确需签名才传 `--claim C --hash H --model M --verdict V --reason "理由"` 给 `evidence sign --paper P`。写后只读复查。

## 查来源和共享笔记

- `evidence sources` 跨文档列出缺 PDF 的主张 ID，加 `--claim C` 读全部键和缺项。预览省略 write 和 pdf_search，后者可能复制 PDF。未写回的来源以预览为准。
- `evidence refnote --op list` → `--op list --status reading` 或 `--op list --key K`。缺篇只查元数据不会建模板。已有笔记才直接读 `evidence refnote --key K`，缺失时该命令会新建模板，要先确认有意创建。
- 机械核对用 `evidence check --failed-only` → `evidence check --claim C`，查看不带 write。失败筛选只改变显示，写回仍覆盖所选检查范围。

## 登记正文与表格数字

CLI 和 MCP 的动作同名。论文 ID 用 P，附录用 `--doc supp`，英文用 `--lang en`。先查文档，再按位置和数据 ID 下钻。分页默认 20、最多 50 项，输出始终限制 32 KiB。沿 nextSteps 翻页或缩小范围。

1. `data-list` 读段目录，`data-list --para 段号` 读位置。按语义、TD 表键和行键、列、分量核对目标，禁止只按数值猜配。`data-show --id ID` 读一项和直接输入，带 `--used-by` 查下游。
2. 只用已获授权的来源。本机 `$XDG_CONFIG_HOME/marglot/roots.toml` 的 `[P]` 下用别名映射绝对目录，论文中只写别名和相对路径。先登记文件与运行，再登记数值。`data-put --file node.json` 先预检，核准后加 `--write`，更新须带 `--hash 完整旧rev`。文件需 SHA-256，数值写 metric、unit、scope.stage、value、inputs 和 op。细节见 `docs/guide/mcp.md` 的“正文与表格的数据来源”。
3. 按核出的数字写稿，保留现有宏。重建后重新读取位置 ID。`data-bind --file bind.json` 预检，核准后加 `--write`。示例 `{"statement":"甲胜 16 次","bindings":[{"position":"位置ID","ref":"wins"}]}`。同一个复合格可给多个分量，其他用途分别登记。修改还须 `--claim C --hash 主张完整旧哈希`。
4. `data-check --id ID` 查上游与复算，`data-check --claim C` 还查稿件。只有后者加 `--write` 才追加工具记录。冲突后重读，禁止自动替换 SHA、复制签名或代作者确认。签 AI 意见仍按上面的独立核验流程。
5. 汇总复算不代表从原始输入复跑。发布前逐文档和语言查 `blocking`，排查 unbound、preview、stale。作者决定保留和可公开的子集。
