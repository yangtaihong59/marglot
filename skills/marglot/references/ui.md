# 遥控页面（ui）

窗口、工作区、跳转与高亮只存在浏览器里。`ui` 命令经运行中的服务把指令推给已打开的页面，页面执行完应答，命令打印 JSON。前提：服务在跑（`ui` 靠 `server.json` 找它，`--state-dir` 要与服务一致）且页面开着。

通用参数：`--client <页面编号>`（默认最近活跃的页面）、`--timeout <秒>`（默认 5）。页面执行失败（没有这个段落、不是阅读窗口）退出码 2，附原因。指令只有下面这些，页面只按白名单执行。

在页面上指定新窗位置时，点桌面平铺窗标题栏右侧的「左右切开新开…」或「上下切开新开…」，再从启动器选应用。⋯ 与右键标题栏打开同一个菜单，上节管理窗口，其中「切换分割方向」调整已有布局。分隔线下以应用名标明本窗操作。「阅读」的「显示」调整批注卡、对比和骨架主张，「筛选」决定保留哪些段落。可连续调节，Esc 返回 ⋯。筛选时 ⋯ 带圆点，清除筛选保留显示选项。`ui open` 默认按焦点窗的长宽自动选方向。

## 命令

```bash
python -m marglot ui clients                      # 已连接的页面，最近活跃的在前
python -m marglot ui layout                       # 工作区、窗口树、各窗口的应用/论文/文档/视图、焦点、可开的应用 ID（apps）

python -m marglot ui open --app doc [--paper P] [--doc D] [--lang zh|en] [--workspace N]
python -m marglot ui open --app style --paper P
python -m marglot ui open --app pdf [--paper P] [--lang zh|en]
python -m marglot ui open --app notes [--round focus|cur|all|<轮次号>] [--status open|replied|closed|any]

python -m marglot ui goto --paper P [--doc D] --para <段落编号> [--sentence N | --quote "句中一段文字"] [--lang zh|en] [--pdf]
python -m marglot ui workspace N [--paper P]      # 切到工作区 1–9，可绑定论文
python -m marglot ui focus --window w3
python -m marglot ui close --window w3
python -m marglot ui view  --window w3 zh|both|en # 阅读窗口：中文 / 双栏 / 英文
```

- `--app` 和 MCP 的 `app` 都填 `ui layout` 的 `apps` 里的 ID，中文名仅供对照。`doc`（阅读）、`notes`（批注列表）、`help`（帮助）、`pdf`（PDF）、`toc`（目录）、`style`（写作倾向）、`evidence`（证据）、`skeleton`（骨架）、`docs`（文档管理）、`settings`（设置）。可用项随插件变化。阅读可以开多个，其余应用每个工作区一个。
- `ui open --app style --paper P` 打开“写作倾向”。切本论文或全局，点句子编辑，填来源批注号核对原文，保存自动锁定。本论文的来源号能跳到对应批注，全局只看目录与编号。条目菜单可排序、锁定、解锁和删除。提升前须确认跨仓库使用并保留原条。见 `style.md`。
- `ui open --app notes` 的 `--round`：`focus` = 本轮 + 待处理（默认），`cur` = 当前轮，`all`，或轮次号；`--status any` 为全部状态，`replied` 看待确认的批注。
- `ui goto` 跳到段落（或其中第 N 句、含某段文字的那一句），把这一句与另一种语言里的对应句短暂高亮，返回 `{"highlight": {"zh": "…", "en": "…"}}`，对不上的一侧为 `null`；据此确认跳对了地方。`--sentence` 按 `--lang` 一侧数（默认中文），`--quote` 不给 `--lang` 时先找中文再找英文；`--pdf` 时 PDF 窗口也跳过去（没有就在旁边新开）。
- `ui workspace N --paper P`：空工作区按首次打开的版面开左目录、右阅读。

## 关闭整个工作区（需含该功能的版本）

```bash
python -m marglot ui close-workspace N     # 关闭工作区 N 的全部窗口并解绑论文；页面上有“撤销”
```

这条命令来自另一条并行开发的分支，**只有包含它的版本才有**；先 `python -m marglot ui --help` 确认子命令列表里有 `close-workspace`，没有就改用逐个 `ui close --window`（窗口编号见 `ui layout`）。

## 规则

- 回复或改完批注后，用 `ui open --app notes` 把批注列表打开给用户看，用户切过去就能看到你的回复与“本轮修改”：

  ```bash
  python -m marglot ui open --app notes --round all --status replied
  ```

- 想让用户看某处改动：`ui goto --paper P --para <id> --quote "…" --pdf`。
- 没有页面连接时不要反复重试；告诉用户打开页面（地址见 `serve.md`）。
- 经 MCP 用 `ui(action="clients")` → `ui(action="layout",client=C)` → `ui(action="goto",client=C,paper=P,para=ID,sentence=1)`，核对高亮，关闭前查布局。
