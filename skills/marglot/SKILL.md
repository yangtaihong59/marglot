---
name: marglot
description: 使用 Marglot（朱批，人与 AI 共同写作 LaTeX 论文的工作台，python -m marglot）的全部日常操作：启动/重启/检查服务、遥控已打开的页面（ui open/goto/layout/workspace/close）、处理用户提交的一轮批注（export→改稿→rebuild→reply→打开批注框）、论证骨架（skeleton）、改稿后的解析问题自查、把写了一半的旧论文（可能是别人的、不在 git 里、单语或双语）接入 Marglot。用户说“朱批”“Marglot”“批注”“导出这一轮”“回复批注”“打开批注框”“看一下页面”“接入这篇论文”时使用。
---

# Marglot 使用

Marglot 的原则：网页能做的事，命令行与 MCP 都能做。安装后运行 `marglot <命令>`，或在源码仓库根目录运行 `python -m marglot <命令>`。`--config/--repo/--state-dir` 写在子命令之后。

## 遇到什么事，读哪份

| 事 | 读 |
|---|---|
| 启动、重启、服务是否活着、远程查看、隔离实例 | `references/serve.md` |
| 打开窗口、跳到某一句、切工作区、关窗口 | `references/ui.md` |
| 用户提交了一轮批注，要处理并回复 | `references/review-loop.md` |
| AI 改完稿，请作者核对或拍板（`note add --by NAME --quote "…"`） | `references/review-loop.md` |
| 论证骨架：看、查、盲读对照 | `references/skeleton.md` |
| 接入或改稿后调校渲染（未识别宏/环境、虚线编号、降级表格），交给用户看之前必做 | `references/render-tuning.md`（脚本 `scripts/render_audit.py`） |
| 一篇旧论文要接入 Marglot | `references/onboard.md`（脚本 `scripts/onboard_paper.py`） |

## 硬规则

1. 中文主稿（`zh/`）是源头：先改中文，再让英文跟随；编号行 `%%¶ <id>` 定下后不改、不重用。
2. 回复或改完批注后，用 `ui open --app notes` 把批注框打开给用户看（见 `ui.md`）。
3. **接入新论文或大改稿件后，交给用户看之前必须跑完 `render-tuning.md` 的渲染调校闭环**（rebuild → `render_audit.py audit` → 写 `[render]` → 再 rebuild，直到未识别数为 0 或剩余项逐条写明理由）；交付时向用户报告未识别数（应为 0）与写入的 `[render]` 条目。小改稿后也至少 `rebuild` 看一遍统计，别等用户截图。
4. 不碰别人的会话：只停自己起的 tmux 会话（`kill-session -t <名>`），绝不 `kill-server`，不动默认 tmux 服务器。
5. 批注库在 `<论文>/paper-session/review/`（不入库）；试验、演示一律用 `--state-dir` 指到临时目录，不写真实批注库。
6. `reply` 是处理用户已提交批注的正常步骤，可直接做；`round submit`、`note delete`、`dedupe --apply` 会替用户提交或删改批注，未经用户同意不要对真实论文执行。
7. 接入旧论文：先 snapshot 存原稿，再 number，最后 verify；任何一步不要跳。
8. 写、改、审正文前先读作者手写的 `story.md`（`skeleton story --paper P`）。主旨文件由作者编辑，主旨有改动时先对齐骨架再确认指纹。见 `references/skeleton.md`。
