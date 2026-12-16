# 视频审阅

## 开启窗口

在已加载此版本的 Marglot（例如本机 8790）中，点右上角 **设置 → 插件**，搜索「视频审阅」。它位于「官方 · 扩展」的「批注与协作轮次」下。打开开关，离开设置时会自动应用并刷新。选中论文，点顶栏 **＋ → 视频审阅**。

插件名为 `video-review`，默认关闭。启用开关作用于该服务的所有论文。仅在打开视频窗口、请求视频清单或执行列版本命令时发现视频。关闭插件会移除窗口入口和接口，保留历史记录。

## 讨论一帧或一段

1. 将浏览器可播放的 MP4 放在当前论文的 `video/out/` 直属目录，点「刷新」。其他版本可点「添加视频」，输入例如 `video/drafts/talk.mp4`。只登记当前论文 `video/` 下已有的文件，拒绝绝对路径、远端地址、隐藏目录、符号链接和多硬链接文件。
2. 播放或拖动到目标画面，点「暂停批注」。默认记录当前秒数，填写结束秒数可标注区间。截图和标记都对应区间起点。
3. 在画面上拖出矩形或箭头，写下修改要求，点「发布批注」。默认附一张 JPEG 原帧，最长边 960 像素，可取消勾选。标记与原帧分开保存。展开截图可切换「查看原图」和「显示标记」。
4. 点时间线标记或批注时间跳回画面。橙色表示待处理，紫色表示待确认，绿色表示已完结。Agent 回复后点「刷新批注」，可接受或要求再改。完结后可撤回，恢复此前状态，历史记录保留。视频批注独立于正文轮次。
5. 顶部下拉框切换版本。相对路径或内容改变都会产生独立版本。若原片在同一路径被新文件覆盖，旧版保留讨论与已附截图，无法播放被替换的文件。需要保留可播放的旧片时，请在生成下一版时使用新文件名。插件不复制、不转码原片。

## Agent 读取和回复

在启用了同一插件的配置下运行。若服务使用了自定义 `--config` 或 `--state-dir`，命令也要传相同参数。用真实论文编号替换 `demo`，用前一步输出的完整 ID 替换 `VERSION` 和 `NOTE`。

```sh
marglot video list --paper demo
marglot video list --paper demo --version VERSION
marglot video frame --paper demo --version VERSION --note NOTE > original.jpg
marglot video reply --paper demo --version VERSION --note NOTE --text "已把字幕移到画面左上角，请复核。"
```

`list` 与 `reply` 输出 JSON。`start`、`end` 以秒计，单帧的 `end` 为空。`marks` 中的 `kind` 为 `rect` 或 `arrow`，`(x,y)` 到 `(u,v)` 是以画面左上为原点的归一化起终点，横向乘图宽、纵向乘图高，忽略播放器补出的黑边。`frame: true` 时可用 `frame` 命令将 JPEG 原帧写到标准输出。截图可能含未公开的论文信息，请只在本机受控目录内使用。

## 在简报里引用视频

打开播放器下方的「复制视频链接」，选择「当前时间」或「整个视频」。批注卡片上的「复制批注链接」可直接定位到这条意见。三种位置都支持复制 Markdown、短链接和网页地址。写简报时可直接粘贴 Markdown，在浏览器地址栏中使用网页地址。

| 目标 | 短链接示例 | 打开效果 |
|---|---|---|
| 整个视频 | `marglot:video/demo/VERSION` | 暂停在片头 |
| 指定秒 | `marglot:video/demo/VERSION?t=21.5` | 暂停在第 21.5 秒 |
| 一条批注 | `marglot:video/demo/VERSION?note=NOTE` | 暂停在批注起点并选中讨论 |

Agent 可先执行 `marglot video list --paper demo`，从 `versions` 中按 `path`、`modified` 选中所需版本，取完整的 `id` 替换 `VERSION`（64 位小写十六进制）。播放链接应选择 `available: true` 的版本。再执行 `marglot video list --paper demo --version VERSION`，从 `notes` 中取对应的 `id` 替换 `NOTE`（32 位小写十六进制）。链接里只填编号，不填本地文件路径。例如 `[检查字幕](marglot:video/demo/VERSION?t=21.5)`。

同一位置的短链接和网页地址可互换。例如，在服务根地址为 `http://127.0.0.1:8790/` 的环境中，`marglot:video/demo/VERSION?t=21.5` 对应 `http://127.0.0.1:8790/?to=video/demo/VERSION&t=21.5`。若使用 HTTPS 或子路径，请用「网页地址」复制实际部署地址。

切换位置会复用当前论文工作区的视频窗口。未发布的批注或回复会触发离开确认。没有启用视频审阅时，请先在设置中开启。若原片已移走或覆盖，原片链接将提示失效，原来的批注链接仍能查看讨论及已附截图。

## 数据位置与定位

状态位于每篇论文的 `<state>/video/reviews.sqlite`，默认在 `paper-session/review/` 下。首次发现文件或文件元数据变化时按相对路径和完整内容计算 SHA-256。播放按版本 ID 读取原文件，支持同源单段 HTTP Range。批注、回复与截图按论文、版本、批注 ID 隔离。

窗口应用名为 `video`，其 `open` 方法支持 `pid`、`version`、`time`（秒）、`note`。指定批注后优先跳至其起点。视频插件通过 Marglot 的统一链接注册接口处理复制与跳转。
