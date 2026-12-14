# 从 paper-review 升级

Marglot 原名 **paper-review**，2026-11-29 更名，旧仓库地址会自动跳转。升级不需要迁移任何数据。

## 改了什么

- **命令**：改为 `python -m marglot …`。旧命令 `python -m paper_review …` 仍然可用：它会在标准错误打印一行改名提示，再转发到新入口。
- **环境变量**：前缀改为 `MARGLOT_`，例如 `MARGLOT_ALLOWED_HOSTS`。旧前缀 `PAPER_REVIEW_` 仍然接受，两者都设置时以 `MARGLOT_` 为准。
- **名字定义**：英文名、中文名、页面标题、环境变量前缀等只在 `marglot/branding.py` 一处定义。

## 从 `python -m marglot` 到 `marglot` 命令 {#console-script}

Marglot 现在可以安装（`pipx install`、`uv tool install` 或 `pip install -e .`，见[快速开始](./quick-start#install)），装好后有命令 `marglot`，用法与 `python -m marglot` 完全相同；`python -m marglot`、`python -m paper_review` 与包装脚本 `./review` 仍可用，不必改已有的脚本和常驻命令。普通安装后，未指定 `--config` 时先读论文仓库根的 [`marglot.toml`](./quick-start#presets)，没有才用内置默认值。源码和可编辑安装仍优先读工具目录的 `config.toml`。新增 `marglot doctor` 做环境自检。

## 没改什么

下面这些持久化的标识**保留旧名**，否则已有的批注、证据与轮次快照会对不上：

| 标识 | 位置 |
|---|---|
| `paper-review.toml` | 论文目录下的文档清单 |
| `paper-session/review/` | 批注库与缓存目录 |
| `refs/paper-review/<论文目录>/round-<轮>` | 每轮的稿件快照引用 |
| `paper_review.*.v*` | 导出、批注、证据等数据的 schema 字符串 |
| `paper-review:` | 浏览器 localStorage 键前缀（视图偏好、草稿等） |
| `X-Paper-Review` | 写请求必须携带的请求头 |

所以旧的批注库、导出文件和浏览器里记住的设置，在 Marglot 下原样可用。

## 插件化之后 {#plugins}

升级后，没有 `[plugins]` 或省略 `enable` 的配置会自动使用 `default`，启用[八个可选插件](../plugins/)。已有 `enable` 列表仍按原列表加载。旧脚本中的 `--preset author` 和 `--preset basic` 分别等同于 `--preset default` 和 `--preset minimal`。双语稿自动使用随包脚本，已有自定义路径继续优先，无需迁移。网页和 CLI 保存的开关优先于主配置。

请先确认稿件可信，核对论文清单中的 `build`。网页保存源码会写回原 `.tex`，配置了编译命令时默认自动重编。想保留最小功能，可用 `marglot init-config --preset minimal --write` 新建配置。已有配置先用 `doctor` 确认是否有开关覆盖，按[配置说明](./configuration#plugins)恢复主配置后，修改下面这一项并重启服务。

```toml
[plugins]
enable = []
```

## 兼容的旧链接

旧链接 `?paper=<目录名>`、`?paper=<id>&supp=1` 继续可用；新链接形如 `?paper=<id>&doc=supp`。
