# 启动与服务

环境先查 `doctor`，需要详情再查 `doctor --json`。插件先查 `plugins list`，按名用 `plugins --id NAME` 查权限与外部命令。网页齿轮 → 插件与 `plugins enable NAME`、`plugins disable NAME` 共用覆盖文件，按仓库与主配置路径隔离，优先于主配置。请用户核对依赖和权限后再确认。切换无需重启网页服务。MCP 只提供查询。

## 启动

```bash
cd /path/to/marglot
python -m marglot serve --paper <论文> --port 8790        # 只监听 127.0.0.1
```

| 参数 | 作用 |
|---|---|
| `--paper` | 默认打开哪篇（论文编号、目录名或路径）；其他论文在页面顶栏切换 |
| `--port` / `--host` | 端口（默认取 `config.toml` 的 `server.port`）；host 只能是 `127.0.0.1`、`localhost`、`::1` |
| `--next-free` | 端口被占用时依次试后续端口；起测试实例必加，启动日志第一行打印实际地址 |
| `--repo` | 读另一个稿件仓库（目录下每个含 `paper-review.toml` 或 `manuscript*/main.tex` 的子目录是一篇论文） |
| `--state-dir` | 批注库与缓存放到别处（`<state-dir>/<论文编号>/`）；测试、演示、预览用，不碰真实批注 |
| `--config` | 另一份配置（接入自己的稿件时复制一份不提交的 `config.local.toml`） |

`--config/--repo/--state-dir` 是各子命令自己的参数，写在子命令之后：`python -m marglot list --repo R`，不是 `python -m marglot --repo R list`。

## 常驻（tmux）

通用写法：用自己专用的 tmux socket，不碰默认服务器；命令用 `bash --noprofile --norc -c` 起以避免交互 shell 配置影响启动，解释器写绝对路径。

```bash
env -u TMUX tmux -L <socket> new-session -d -s <会话名> \
  "bash --noprofile --norc -c 'cd <工具目录> && exec <python绝对路径> -m marglot serve --paper <论文> --port <端口>'"
env -u TMUX tmux -L <socket> ls                                  # 看会话
env -u TMUX tmux -L <socket> kill-session -t <会话名>            # 停；重启 = 先停再起
```

- 只对自己起的会话 `kill-session`；绝不 `kill-server`（会杀光该 socket 下全部会话，在默认服务器上等于杀光用户的所有会话）。
- 启动后验证：`pgrep -af "marglot serve"` 有进程，日志出现 `Uvicorn running`。

## 服务是否活着

- 看 `server.json`：`<论文>/paper-session/review/server.json`（用了 `--state-dir` 时在 `<state-dir>/<论文编号>/server.json`），内容 `{"pid","host","port"}`；`kill -0 <pid>` 确认进程在。
- `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<端口>/api/plugins` 返回 200 即服务在。
- `python -m marglot ui clients` 列出已连接的页面（编号、形态、工作区、论文、最近活跃）；没有页面时返回 `{"clients": []}`，此时 `ui` 的其他命令会报“没有已连接的页面”，请用户打开页面。

## 远程查看

服务只监听本机回环。从自己电脑用端口转发，再开 `http://127.0.0.1:<端口>/`：

```bash
ssh -L <端口>:127.0.0.1:<端口> <本机主机名>
```

链接 `?paper=<论文>&doc=supp#p-<段落编号>` 直达论文、文档与段落；`?paper=` 可写论文编号或目录名。

## 起隔离的测试实例

```bash
python -m marglot serve --repo <临时稿件仓库> --state-dir <临时目录> --paper <论文> --port 18790 --next-free
```

同一份 `--repo/--state-dir` 要同时给后续的 `ui`、`rebuild`、`export` 等命令，它们靠 `<state-dir>/<论文>/server.json` 找到这个实例。用完按会话名 `kill-session`。

## 常见问题

- “论文不在白名单中”：`--paper` 指的目录必须在 `--repo` 根目录下一层，且有 `paper-review.toml` 或 `manuscript/main.tex`、`manuscript-ieee/main.tex`；否则在 `config.toml` 写 `[[papers]]`（见 `onboard.md`）。
- 端口占用：加 `--next-free`，或换端口。
- 整批改稿并通过检查后，执行一次 `python -m marglot sync-reader --paper <论文>`。打开的阅读页会在下一次轮询时同步（前台约 20 秒内）。若使用隔离实例，`--state-dir` 要与服务一致。阅读窗口「⋯ → 重新载入」可主动查看磁盘上的版本。
