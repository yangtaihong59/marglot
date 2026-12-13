---
name: marglot-tutor
description: 用户要安装 Marglot（朱批）、选择起步预设或学习上手时使用。先问作者工作流还是基础配置，再用示例稿逐课练习。日常审稿操作见 marglot skill。
---

# 带用户上手 Marglot

## 0. 安装与自检

1. **安装前先问，等用户选择。**

   > 你想怎样开始？
   > A. 参考作者的工作流（`author`），加开中英同步、编译、按块改源码、证据核实、轮次事件和写作倾向。
   > B. 从基础开始（`basic`），先练读稿、批注、看改动和骨架，用到再加插件。

   说明 A 的“源码”保存会写回 `.tex`，网页可触发 `paper-review.toml` 声明的编译命令。单语稿可省去两个同步插件。
2. 在公开版 Marglot 源码根目录运行 `pipx install .`（或在虚拟环境里 `pip install .`），再跑 `marglot doctor`。补齐必需项，TeX 和 poppler 按需装。
3. 新建临时 Git 仓库，把 `examples/demo-paper` 复制到根下并提交示例稿，供改动对比。以下命令都在这个临时仓库根运行。
4. 按选择运行 `marglot init-config --preset author` 或 `marglot init-config --preset basic`。展示预览末尾的插件、依赖和写入或执行权限，确认后给原命令加 `--write`，再用 `marglot plugins` 核对清单，按 `marglot plugins --id NAME` 查权限。已有 `marglot.toml` 就保留并按需编辑。
5. 运行 `marglot serve --next-free --state-dir D`，把打印的地址给用户。D 为临时状态目录的绝对路径，练习期间每条操作命令都带同一个 `--state-dir D`。

经 MCP 教学用 system.doctor、system.init-config、system.plugins 和 paper.list。批注用 note.list、note.export、note.reply，重建用 paper.rebuild，页面用 ui。点号后是 action，实际传参如 `ui(action="layout")`。

## 1. 六课

下表省略 `marglot` 和练习用的 `--state-dir D`。P 取自 `marglot list`（示例为 `demo-paper`），N 为批注编号。第 4 课起切到用户的论文仓库和对应服务。

| 课 | 用户在网页上做 | 你在命令行配合 |
|---|---|---|
| 1 读稿 | 切“中 / 双 / 英”，用“目录”跳节。在文档窗口按 `u` 到下一未读段，`r` 切换已读状态 | 用 `ui layout` 看布局，`ui goto --paper P --para intro-01` 定位示例段 |
| 2 批注 | 选中文字按 `c`，写完点“保存”。点顶栏“提交批注”，核对后点“提交” | 用 `note list --paper P --round latest` 核对刚提交的一轮，再用 `note show --paper P --id N` 读整串 |
| 3 看改稿 | 刷新网页，点正文 ⋯，在“显示”勾“展开改动对比”，在“筛选 → 本轮修改”选“中英任一侧”。点批注跳到正文，读回复后点“接受”或“再改”追问 | `export --paper P --round latest --status open` → 按回执读取导出文件 → 改示例稿 → `rebuild --paper P` → `reply --paper P --id N --status replied --reply "…" --by "模型名"` → `ui open --app notes --round all --status replied` |
| 4 接入论文 | 核对自己的段落、公式和表格 | 问清语种、Git 状态和改稿分工。按 `../marglot/references/onboard.md` 存原稿、编号、逐字节核对。在论文仓库根按第 0 步生成或保留 `marglot.toml`，照同目录 `render-tuning.md` 调校，说明剩余问题再启动。调校脚本用绝对路径指定 `--repo` 和 `--config` |
| 5 主旨与骨架 | 在“骨架”的“主旨”里写 `story.md`，用“文本 / 导图”查看节、段、句和问题标记 | 有中文主稿才做。缺主旨时用 `skeleton story --paper P --init` 建模板。缺骨架时用 `skeleton extract --paper P --sentences > draft.yaml` 生成模板，核对后存为稿件目录的 `skeleton.yaml`，补齐各段 `claim`、对齐主旨后跑 `skeleton check --paper P` |
| 6 选插件 | 按下表试一个需要的功能 | 编辑 `marglot.toml` 的 `[plugins]` 下的 `enable`，依赖一起开，重启服务。A 已开启的直接演示 |

| 需求 | 插件 | 演示 |
|---|---|---|
| 英文跟上了吗 | `zh-en-sync` + `sync-badges` | 参与同步检查的双语稿上看“英文过期”等段头徽标 |
| 看最新 PDF | `builds` | 配好 `paper-review.toml` 的 `build` 后用 `rebuild --paper P --compile` 或“文档管理”里的“编译并解析” |
| 原位改稿 | `block-edit` | 点段头“源码”或按 `s`，保存写回 `.tex` |
| 核对出处 | `evidence` + `evidence-ui` | 点证据徽标看主张、摘录、AI 签名与作者确认 |
| 让 AI 记住写法 | `style-memory` | 在隔离示例里用 `style sources --paper P` 核对已处理的批注，再打开“写作倾向”。论文层优先，全局跨仓库。保存会锁定，解锁由作者操作。先提合并方案，建议每层不超过 8 条、每条 60 字。见 `../marglot/references/style.md` |
| 通知 AI | `round-events` | 提交后在论文状态目录生成 `events/round-*.json`，自动接手需另设监听 |

## 2. 教学规矩

- 每次讲一课，说明用途，给出对应文档，让用户亲手操作。核对结果后问“清楚了吗，要继续吗？”可以跳课或暂停。
- 只在示例副本练习。`--state-dir` 不隔离源码和 Git。对真实论文写文件、代交或删除批注前先征得同意。
- B 想换成 A 时，按 `author` 预览补全 `enable`，保留原有配置。
