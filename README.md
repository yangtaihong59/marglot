# Marglot · 朱批：双语论文修改与审阅

文档站：<https://yangtaihong59.github.io/marglot/>

> 原名 **paper-review**（2026-11-29 更名，旧仓库地址自动跳转）。Marglot 取 margin（页边）与 polyglot（多语）：在页边给多语稿件批注；中文名“朱批”取古人以朱笔在页边批注之意。

一个面向 LaTeX 稿件的本地工具：以中文为主稿，用稳定段落编号同步英文，并在网页中逐段对照、批注和回复。一个服务可同时管理多篇论文，每篇论文下可有多个 LaTeX 文档（正文、补充材料、cover letter、审稿回复等）。页面仅监听回环地址，数学公式使用随仓库提供的 KaTeX，PDF 使用随仓库提供的 pdf.js，无需前端构建或 CDN。桌面、手机和 8–11 英寸平板各有专门的版式。

## 设计原则

- **万物皆插件**：核心只管注册、生命周期、事件与数据契约；LaTeX 解析、公式、对比、同步、导出等都是插件，第三方插件用同一套接口（见“插件”一节）。
- **命令行与 MCP 皆可**：网页能做的事，命令行和 MCP 都能做。`python -m marglot mcp` 是 stdio MCP 服务，工具清单由命令行注册表自动生成；插件新增的命令自动同时获得命令行与 MCP 入口（见[命令行与 MCP](https://yangtaihong59.github.io/marglot/guide/mcp)）。

## 快速开始

需要 Python **3.11 或更高版本**、Git；页数可选安装 `pdfinfo`，证据核实需要 `pdftoppm` 与 `pdftotext`。克隆后：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m marglot list
python -m marglot serve --paper example
```

浏览器访问 <http://127.0.0.1:8790/>。示例稿件是虚构文本，仅用于演示。端口被占用时可指定 `--port 8791` 或加 `--next-free`。远程机器使用 SSH 转发，在自己的电脑运行：

```bash
ssh -N -L 8790:127.0.0.1:8790 <服务器别名>
```

如果通过私网反向代理（例如 `tailscale serve`）访问，服务默认拒绝非回环的 `Host`。可用环境变量放行指定主机名（不含端口，逗号分隔），其他主机名仍按 DNS 重绑定防护拒绝：

```bash
MARGLOT_ALLOWED_HOSTS="myhost,myhost.example.ts.net" python -m marglot serve --paper example
```

旧变量名 `PAPER_REVIEW_ALLOWED_HOSTS` 仍然有效；两者都设置时以 `MARGLOT_` 为准。


## 从 paper-review 升级

- 命令改为 `python -m marglot …`（没有打包安装，因此没有单独的 console script）；旧命令 `python -m paper_review …` 仍可用，会先打印一行改名提示再转发。
- 环境变量前缀改为 `MARGLOT_`，旧前缀 `PAPER_REVIEW_` 仍接受。
- 已有数据无需迁移：`paper-review.toml` 文档清单、`paper-session/review/` 批注库、`refs/paper-review/...` 轮次快照、schema 字符串 `paper_review.*`、浏览器本地设置与 `X-Paper-Review` 请求头都保持原名。
- 名字只在 `marglot/branding.py` 一处定义。

## 接入自己的稿件

复制 `config.toml` 为不提交的 `config.local.toml`，设置 `repo` 为论文 Git 仓库目录（相对于配置文件或绝对路径），每篇论文在白名单中添加 `[[papers]]`：

```toml
repo = "/path/to/my-papers"
[server]
host = "127.0.0.1"
port = 8790
[[papers]]
id = "my-paper"
name = "MyPaper"            # 可选：页面左上角显示的简称
dir = "my-paper"
manuscript = "manuscript-ieee"
title = "我的论文"
# default_base = "last-round"
```

`dir` 相对 `repo`，`manuscript` 相对论文目录；工具拒绝越过这些目录的路径。除显式登记外，`repo` 根目录下含 `paper-review.toml` 或 `manuscript*/main.tex` 的目录会被自动发现（`discover = false` 关闭），增删论文后刷新页面即可。运行时在子命令之后添加 `--config config.local.toml`，例如：

```bash
python -m marglot serve --config config.local.toml --paper my-paper
python -m marglot rebuild --config config.local.toml --paper my-paper
```

中英同步脚本随包分发：`marglot/ext/zh_en_sync/zh_en_sync.py`（只依赖 Python 标准库）；若配置 `[plugins.zh-en-sync] tool`、`[defaults] sync_tool` 或论文条目的 `sync_tool`，路径相对 `repo`（也可为绝对路径）。页面上的逐段同步徽标需要启用 `zh-en-sync` 与 `sync-badges` 插件（见下文“插件”）。每篇稿件需要英文 `main.tex`、中文 `zh/main.tex`，及两边 `\input` 引用的内容；对应段落分别标 `%%¶ intro-01` 和 `%%¶ intro-01 zh=<中文指纹>`。两边用相同编号，编号不重用。工具可读取 `shared/`、`glossary.tsv`、各语言的 `.aux` / `.bbl` 与图片。它是面向此约定的 LaTeX 渲染器，不保证支持全部宏；未知宏会显示出来供检查。

### 多个文档

每篇论文的文档清单取自 `<论文>/paper-review.toml`（`python -m marglot init-docs --paper my-paper [--write]` 可生成）：

```toml
[[docs]]
id = "main"                 # 批注库的文档维度，定下后不要改
name = "正文"
kind = "manuscript"         # manuscript / supplement / cover-letter / response / attachment / other
root = "manuscript-ieee"    # 相对论文目录
zh = "zh/main.tex"          # 主文件，相对 root；zh / en 可只有一侧
en = "main.tex"
build_dir = "build"         # .aux/.bbl/.pdf 位于 <主文件所在目录>/<build_dir>/
build = { zh = "latexmk main.tex", en = "latexmk main.tex" }   # 可选；参数列表执行，不经 shell
sync = true                 # 参与 zh_en_sync 同步检查
page_limit = 12

[[docs]]
id = "response"
name = "审稿回复"
kind = "response"
root = "letters"
en = "response.tex"
```

没有声明文件时按常见文件名猜测（`main.tex`、`supplementary.tex`，以及文件名含 cover / response / rebuttal / letter / appendix 的 `.tex`）。只有一种语言的文档固定为单语视图。批注、已读和对比基准按文档分开；批注轮次按论文计，一次提交覆盖全部文档。声明了 `build` 并启用 `builds` 插件时，可在“设置 → 信息 → 文档与构建”中“编译并解析”，命令以参数列表在主文件所在目录运行，日志写在 `paper-session/review/builds/`。

## 修改流程

1. 在中文主稿修改后，执行 `python marglot/ext/zh_en_sync/zh_en_sync.py changes --root <稿件目录> --since <同步点> --output <输出前缀>`，检查新增、改动、删除和调序。
2. 同步英文并人工核对译义、数学式和引用，逐段更新英文编号行的中文 SHA。指纹算法与 `marglot/ext/zh_en_sync/zh_en_sync.py` 的 `fingerprint()` 一致；不要批量盖章绕过翻译核对。
3. 执行 `python marglot/ext/zh_en_sync/zh_en_sync.py check --root <稿件目录> --json`。退出码 0 表示通过，1 表示有告警，2 表示运行错误。检查数字和引用集合、术语及漂移，不能替代人工核对。
4. 按稿件自己的构建说明编译中英文 PDF，再用 `report --root <稿件目录> --since <同步点> --zh-pdf <中文PDF> --en-pdf <英文PDF>` 生成比较报告。页面上限通过 `sync-config.json` 的 `max_pages` 设置，缺省为 18；报告与检查无告警后可用 `mark-synced` 创建快照和 `zh-en-sync/*` 标签。此操作修改 Git 对象和标签，不会 push；首次同步和参数参见 `python marglot/ext/zh_en_sync/zh_en_sync.py --help` 及各子命令的 `--help`。
5. 在网页选择段落、添加批注并提交一轮；用命令行 `export` 导出，处理后用 `reply` 写回，再用 `rebuild` 刷新。随仓库附有供 AI 使用的 `.agents/skills/paper-zh-en-sync/SKILL.md`。

```bash
python -m marglot export --config config.local.toml --paper my-paper --round latest [--doc main]
python -m marglot reply --config config.local.toml --paper my-paper --id 1 --status addressed --reply '已修改' [--by <署名>]
python -m marglot rebuild --config config.local.toml --paper my-paper [--doc supp | --all] [--compile]
python -m marglot rebuild --config config.local.toml --all-papers
```

网页上的批注与轮次操作在命令行里也都有（输出 JSON），同时也是 MCP 工具：

```bash
python -m marglot note list     --paper my-paper [--status open] [--round all|current|latest|N]
python -m marglot note add      --paper my-paper --para intro-01 --text "…" [--quote "…"]
python -m marglot note followup --paper my-paper --id 3 --text "…"     # 追问；note accept 接受处理
python -m marglot round submit  --paper my-paper [--note "…"]          # 与网页“提交”相同
python -m marglot reads list|mark|unmark --paper my-paper [--doc main] [--para ID …]  # 已读（与网页“标为已读”同一份记录）
python -m marglot ui clients                                            # 遥控已打开的页面，见下
python -m marglot ui layout [--client ID]
python -m marglot ui open --app doc|pdf|toc|notes|evidence|… [--paper P] [--doc D] [--lang zh|en] [--workspace N]
python -m marglot ui goto --paper P [--doc D] --para ID [--sentence N | --quote "…"] [--lang zh|en] [--pdf]
python -m marglot ui workspace N [--paper P]
python -m marglot ui focus|close --window w3
python -m marglot ui view --window w3 zh|both|en
python -m marglot mcp --config config.local.toml                        # stdio MCP 服务
```

**界面遥控**（`ui`）：窗口、工作区、跳转与高亮只存在浏览器里，`ui` 命令经运行中的服务（各论文状态目录里的 `server.json`）把指令推给已打开的页面，页面执行完应答，命令打印 JSON（默认等 5 秒，`--timeout` 可改）。不给 `--client` 时发给最近活跃（键盘、鼠标、切回标签页）的页面；没有页面连接时报错。指令只有上面这几种（白名单），页面不执行任意代码。`ui layout` 返回工作区、窗口树、各窗口的应用与论文 / 文档 / 视图、焦点和可用应用名；`ui open` 与启动器相同（在焦点窗口处 dwindle 切开，文档以外的应用每个工作区一个）；`ui goto` 跳到段落（或其中第 N 句、含某段文字的那一句）并把这一句与另一种语言里的对应句一起短暂高亮，返回两边高亮的文字，`--pdf` 时 PDF 窗口也跳过去；`ui workspace N --paper P` 切工作区并绑定论文，空工作区按首次打开的版面开窗。这些命令也都是 MCP 工具（`ui_clients`、`ui_layout`、`ui_open`、`ui_goto`、`ui_workspace`、`ui_focus`、`ui_close`、`ui_view`、`reads_list`、`reads_mark`、`reads_unmark`）。设计见 `static/DESIGN.md` §10。

对比基准默认取已有同步点或 HEAD。配置 `default_base = "last-round"` 时，基准是**最近一轮提交批注时页面上的稿件**：依次取该轮记录的工作区快照、提交时的 HEAD、同步 tag；“和上一轮对比”因此只标出这一轮之后的改动。`page_limit` 设置英文正文页数上限（默认 12）。

## 页面功能

- **平铺窗口阅读台**：页面像 Hyprland 的平铺窗口管理器。正文、补充材料、PDF、目录、批注、证据、文档管理、设置都是“应用”，从启动器（`mainMod+Enter` 或顶栏“+”）打开；新窗口把焦点窗口一分为二（dwindle），可拖分隔条、拖标题栏停靠或交换、浮动、全屏。工作区 1–9 各绑定一篇论文，顶栏的论文选择器作用于当前工作区。首次打开时左边是“目录”、右边是正文，焦点在正文；布局记在浏览器里，刷新后原样恢复。
- **文档窗口**：标题栏里切换文档与中 / 双 / 英视图（每个窗口各自记）；漏斗按钮打开本窗口的面板：批注显示（轮次、状态）、对比基准、改动段落显示对比与段落筛选（本轮修改 / 有批注 / 未读 / 证据……）。同一文档可开在多个窗口，批注与已读在各窗口间同步。点交叉引用在旁边开窗显示目标，Shift+点击浮动打开。
- **配套应用跟随焦点**：目录、PDF、证据跟随本工作区最近获得焦点的文档窗口；顶栏的阅读进度、待处理跳转与页数也一样。
- **PDF 阅读器**（`pdf-view`）：启动器里的“PDF”或文档窗口里按 `f` 打开已登记文档中 / 英文的构建产物 PDF（本地 pdf.js：选中复制、搜索、缩放、目录与链接，控件在标题栏一行，另有下载按钮，按原文件名保存当前 PDF）；编译加 `-synctex=1` 时文档窗口与 PDF 同步滚动，⌘/Ctrl + 单击按句互相定位：PDF 上点一句，文档窗口里英文这一句与中文对应句同时高亮。PDF 插图在页面里按显示宽度矢量渲染。
- **跨文档引用**：xr / xr-hyper 的 `\externaldocument` 按编译目录读外部文档的 `.aux`，同一论文里已登记文档的标签可点过去；子目录里的附件文档也可登记。
- **对照与对比**：中英逐段并排，相对对比基准标出“本轮修改”（中文逐字、英文逐词），只在一种语言里删掉的段也标“本轮删除”；可只看中文、英文或本轮改过的段落。目录只用一种语言的标题，双栏下另一语言作副标题。
- **图表的逻辑位置**：图表按段落逻辑排版，不跟随为 PDF 版面而放的源码位置（LaTeX 与 PDF 不受影响）。优先级：中文编号行 `%%¶ fig-03 after=meth-15` 显式锚点；段号前缀错位的浮动体移到第一个同前缀且引用它的段落之后；先于首次 `\ref` 出现的浮动体移到该段之后。被移动的图表注明 PDF 中的原位置；设置里可切回“LaTeX 源码”，`config.toml` 中 `floats = "source"` 关闭此功能。
- **阅读进度**：逐段标已读（段落改动后回到未读，点“读后有改动”在段内看标为已读时 → 现在的差异，与本轮对比同一位置、同一样式），顶栏圆环显示进度，可跳到上一段 / 下一段未读，缺失的段不计入进度；可选“标已读后跳到下一段未读”与“突出未读段”。
- **引用悬停**：`\cite` 编号取自各语言 `.aux`，悬停显示 `.bbl` 中的条目；压缩后的引用组（如 [17–19]）悬停列出组内全部文献。
- **批注与轮次**：选中文字批注，自动带引文；可跨段批注、加分类标签。批注卡片默认放在正文右侧的旁注栏，与引文同高并用细线相连（窗口放不下时、或在漏斗面板里改为段后时，放在段下，双栏时落在引文所在的一栏）；默认只显示“本轮 + 待处理”，可按轮次与状态筛选，历史批注折叠；应用“批注”按文档分组列出全部批注。点“提交批注”先看提交页（按文档、段落分组），确认后锁定本轮。
- **接受 / 再改**：处理方回复后可“接受”或“再改”（追问挂在原批注下形成对话串）；已提交批注可展开该段提交时与现在的行内差异。
- **提交事件与页数**：启用 `round-events` 插件时，提交后在 `<论文>/paper-session/review/events/` 写事件文件，供外部脚本守望；顶栏显示焦点文档的英文页数/上限（需要 `pdfinfo`）。
- **离线草稿与幂等**：网络失败时批注暂存在浏览器 localStorage，顶栏显示“待发送 n 条”，恢复后自动补发；后端用 `client_request_id` 去重，命令行 `dedupe` 可合并历史重复。
- **手机与平板**：手机（≤ 900 px）焦点窗口占满屏，底部栏是窗口与工作区面板、目录、阅读进度与上下未读、启动器；从窗口里打开的窗口（引用目标、PDF、证据、目录）从底部滑出，焦点留在原窗口；轻点一段浮出操作条（批注、已读、对比、看另一语言），左右滑切换中 / 双 / 英。触屏平板最多两格并排（横屏左右、竖屏上下，拖中间的缝调比例），首次打开为左目录、右正文。
- **读后有改动汇总**：顶栏进度旁显示“N 段读后有改动”（标为已读之后又被改过的段），点它或按 `i` 逐段跳过去并展开“标为已读时 → 现在”的差异，确认后重新标已读。
- **渲染规则**：不认识的宏与环境按论文 `paper-review.toml` 的 `[render]` 规则与论文目录内模板（`.cls`/`.sty`）的定义归类显示（包裹、标题、丢弃、文字、框、展开），书籍类结构（`\chapter`、按章编号）内置；仍不认识的只显示文字并加可点的淡色标记。见 `docs/guide/render-rules.md`。
- **论证骨架**（`skeleton`）：从稿件旁的 `skeleton.yaml` 读取全文 → 节 → 段 → 句的论证结构，应用“骨架”按问题与主张两种视图逐级展开，`skeleton check` 提示承接缺口、支撑链断开、要点冗余与英文稿句数差异，另有盲读对照。见 `docs/skeleton.md`。
- **按块编辑源码**（`block-edit`，默认关闭）：段头“源码”或 `s` 键在原位打开 CodeMirror 编辑这一块的 LaTeX，正文块即时预览；导言区按块编辑；保存带乐观锁，磁盘上已改则给出差异；保存后可自动重编 PDF。见 `docs/guide/block-edit.md`。
- **快捷键**（`?` 打开完整列表）：mainMod（Alt / Ctrl+Shift，Mac 为 ⌥，设置里可改）+ h / j / k / l 焦点、+ Shift 交换、+ 1–9 工作区、+ Shift + 1–9 移窗、+ q 关窗、+ f 全屏、+ v 浮动、+ e 换分割方向、+ Enter 启动器；文档窗口里的单键只作用于焦点窗口：`j` / `k` 待处理批注、`u` / `p` 未读、`n` 收起 / 展开全部批注、`f` PDF、`e` / `Shift+E` 证据。

界面设计约定（tokens、版式、组件规则）见 `static/DESIGN.md`。

## 证据与双重核实（可选）

用来核实稿件中的实质性内容：对某篇文献的描述、正文里的数字、图表。需要在配置里启用 `evidence` 与 `evidence-ui` 插件。每条“主张”挂在某段的一句话（或一个引用）上，附结构化证据，再经过两道核实：AI 签名（可多次、多模型交叉）与作者在网页上确认。不使用时没有任何影响。

- **存储**：`<论文>/evidence/claims/c0001.json`（一条主张一个文件，schema `paper_review.claim.v1`：类型、锚点段落与原句、引用键、证据项：原文摘录与翻译、原图、数据来源、图表数据）与只追加的 `<论文>/evidence/attestations.jsonl`（AI 签名、机械检查、作者确认）。这两者建议随稿件进 Git 以便审查；原图、截图、候选与本地 PDF 放 `<论文>/paper-session/evidence/`（不入库）。
- **哈希与失效**（`hash_v = 2`）：每条核实记录带被核实内容的 SHA-256（类型、复述、中文引文、引用键、全部证据项；不含备注、段落编号和英文引文）。主张或证据一改，旧签名和作者确认全部失效；英文引文变化只作提示（“英文引文已变 / 英文未同步”），不让签名失效。“签名”是带内容哈希的核实记录，不是密码学签名，防篡改靠 Git 历史。
- **状态**：作者存疑 > 未核实 / 已失效 > 有分歧（各模型结论不全是 support）> 已核实（AI 全为 support 且作者确认）> 待作者确认。
- **页面**：主张所在句加点线下划线和小徽标；点开在应用“证据”里显示这条主张（手机上从底部滑出），作者可“确认 / 有问题 / 撤销”。顶栏胶囊打开证据总览（按节或按状态分组、按状态筛选，点行跳到该句）。网页对稿件目录只读，唯一例外是作者确认追加到 `attestations.jsonl`。

命令行（`./review` 为仓库根目录的包装脚本，等同 `python -m marglot`）：

```bash
./review evidence para    --paper my-paper --para intro-02 [--lang zh]    # 段落的网页文字：锚点原句照它写
./review evidence add     --paper my-paper --file claim.json --by <写入者>
./review evidence import  --paper my-paper --file claims.jsonl            # 先全部校验再写
./review evidence extract --paper my-paper [--doc main] --per-cite        # 每个 \cite 生成一条可 import 的主张骨架
./review evidence sources --paper my-paper [--pdf-search DIR …] [--write] # 按引用键从 .bib 补全文献信息与本地 PDF
./review evidence list    --paper my-paper [--status awaiting-author] [--json]
./review evidence list    --paper my-paper --blind --unsigned-by <模型> --json   # 独立交叉核验：隐藏他人结论
./review evidence sign    --paper my-paper --claim c0001 --hash <当前哈希> --model <模型> --verdict support --reason "…"
./review evidence sign    --paper my-paper --batch signs.json              # 整批校验，任一条哈希过期则整批拒绝
./review evidence check   --paper my-paper [--write]                       # 摘录逐字对 PDF、图片 sha、引文在段中
./review evidence crop    --paper my-paper --pdf <论文内 PDF> --page 3 --bbox x,y,w,h --out img/c0001-1.png
./review evidence refnote --paper my-paper --key <bib键> --op show|init|start|append|done [--file part.md] --by <写入者>
```

**交叉核验**：用 `list --blind --unsigned-by <模型>` 取得不含其他结论的主张，交给任意模型独立判断，再用 `sign --batch` 以该模型名写回；同一主张多个模型的签名并列显示，结论不一致即为“有分歧”。工具本身不调用任何模型。

**共享文献笔记**（`paper-session/evidence/refnotes/<bib 键>.md`，不入库）：多人或多个代理分批核实时，同一篇文献只读一次。笔记记录文献信息、关键页的原文摘录与翻译，`start` / `done` 标记在读与读完（文件锁防止互相覆盖）。笔记是工作材料，不是证据：写进主张的摘录仍须逐字来自 PDF，由 `check` 核对。

可选约定：`extract` 会把 `\devnum{}` 数字匹配到稿件目录的 `numbers_ledger.md`，把图表关联到 `materials/figure-scripts/` 里的脚本；`sources` 会读取 `materials/references/manifest.json`（引用键 → 本地 PDF）。没有这些文件时相应部分为空。

## 插件

除核心（论文与文档注册、段落模型与中英对齐、批注存储协议、HTTP 与事件总线、插件加载）外，功能都是插件，内置 26 个，实现在 `marglot/ext/<插件>/`。公开版默认关闭下面几个，需要时在配置里点名：

| 插件 | 作用 | 为什么默认关 |
|---|---|---|
| `builds` | 应用“文档管理”里的“编译并解析”、`rebuild --compile` | 会执行 `paper-review.toml` 声明的编译命令 |
| `zh-en-sync`、`sync-badges` | 逐段中英同步状态与页面徽标 | 依赖中英同步的编号与指纹约定 |
| `evidence`、`evidence-ui` | 证据与双重核实 | 依赖本地 PDF 与证据库 |
| `round-events` | 提交一轮后写事件文件 | 供外部脚本守望，单人使用时用不上 |
| `block-edit` | 页面里按块编辑 LaTeX 源码（正文块、导言、共享文件）并即时预览，见 `docs/guide/block-edit.md` | 会直接写 `.tex` 文件 |

```toml
[plugins]
enable  = ["zh-en-sync", "sync-badges"]   # 打开默认关闭的插件，或点名已安装的第三方插件
disable = ["drafts"]                      # 关掉默认开启的插件
```

名字写错或依赖缺失时服务在启动时直接报错。运行中的服务可用 `GET /api/plugins`（或命令 `plugins`）查看全部插件、启用状态、钩子与外部命令声明。插件登记的命令行子命令自动也是 MCP 工具，插件作者不用写 MCP 代码。第三方插件经 entry points 组 `marglot.plugins` 分发，只在 `enable` 里点名才加载；写法见 [PLUGINS.md](PLUGINS.md) 与示例 `examples/marglot-hello/`，完整说明见[文档站](https://yangtaihong59.github.io/marglot/plugins/)。

## 数据与安全

批注、已读状态、缓存、导出与编译日志保存在 `<论文>/paper-session/review/`；请将 `paper-session/` 加入自己论文仓库的 `.gitignore`。网页只读取稿件；写入只发生在该目录，以及作者确认证据时追加的 `<论文>/evidence/attestations.jsonl`。声明了 `build` 并点“编译并解析”（或 `rebuild --compile`）时会运行声明的编译命令，请只对自己信任的稿件仓库启用。提交一轮时会在稿件仓库写一个 `refs/paper-review/<论文目录>/round-<轮>` 引用保存当时的工作区快照（不碰 `.git/index`，不随普通 push 推送）。服务仅接受回环监听和回环 Host（及 `PAPER_REVIEW_ALLOWED_HOSTS` 显式放行的主机名），写请求需要专用请求头；界面遥控（`/api/ui/…`）受同样的检查，下发给页面的只能是白名单指令（`layout`、`open`、`goto`、`workspace`、`focus`、`close`、`view`），参数都是数据，页面不执行任意代码；它不是面向公网的多用户服务，不要直接暴露到公网。

## 测试

```bash
pip install -r requirements-dev.txt
playwright install chromium   # 浏览器端测试需要；缺少时这些测试被跳过
python -m pytest
```

测试在临时目录里生成虚构稿件仓库（另有固定的虚构稿件 `tests/fixtures/demo-repo/`）（含同步标签、单侧段落、插图、表格、参考文献与 PDF）和虚构的多论文、多文档仓库，使用临时状态目录，不写真实论文。浏览器端测试覆盖桌面、手机与平板版式，还需要 `pdfinfo`（页数）与 `node`（KaTeX 检查）。文档站本地构建（需要 Node.js 20+ 与 pnpm，版本由 `package.json` 的 `packageManager` 指定，可经 corepack 调用）：

```bash
corepack pnpm install
corepack pnpm docs:build      # 或 docs:dev 本地预览
```

KaTeX 使用 MIT 许可，见 `static/vendor/katex/LICENSE`；pdf.js 使用 Apache-2.0 许可，见 `static/vendor/pdfjs/LICENSE`；CodeMirror 6（按块编辑）使用 MIT 许可，见 `static/vendor/codemirror/LICENSE`；项目其余代码尚未声明开源许可。
