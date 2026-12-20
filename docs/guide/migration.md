# 从旧版中英同步升级到多语言同步

这次升级移除了 `zh-en-sync`。升级程序不会自动搬动论文。请先备份，再逐篇执行 `marglot migrate-langs`。团队共用仓库只迁一次，其他人拉取同一份迁移提交后更新本机配置。

| 你现在的稿件 | 应当怎么做 |
| --- | --- |
| 英文在稿件根目录的 `main.tex`，中文在 `zh/main.tex` | 走下方完整流程，预览应为 `bilingual` |
| 单语稿，清单里用 `zh =` 或 `en =` 指定主文件 | 预览应为 `config-only`，只改清单，跳过多语同步检查 |
| 已有 `langs/<语言>/main.tex` | `already-migrated` 只表示发现新目录。核对清单和同步文件版本，勿重复搬动 |
| 自定义目录，或只有西语和英语等其他组合 | 参考[稿件组织](./manuscript.md)手写 `langs` 和 `files`。旧中英迁移器无法推断任意目录的对应关系 |

## 1. 升级前留好恢复点

暂停网页保存、自动编译和其他协作者写入，停止服务。记下旧版安装来源及版本或提交。把论文目录、全局配置、插件覆盖文件、批注库和附件完整复制到仓库外。默认状态目录是论文下的 `paper-session/review/`，指定过 `--state-dir` 时另备份实际目录。新版首次打开旧批注库会更新表结构，Git 通常不包含这个库。

Git 用户先用 `git status --short` 检查未提交内容，单独保存改稿，记下 `git rev-parse HEAD`。保留旧 PDF、未定义引用清单、段落编号和已知的未同步项，便于逐项比较。多篇论文先选一篇试迁。

## 2. 更新程序和插件配置

按原安装方式升级 Marglot，暂不启动服务。检查仓库的 `marglot.toml` 或显式指定的配置，源码运行还要检查 `config.toml`。检查本机插件覆盖文件，位置见 `marglot doctor`。

- 从启用、禁用列表中移除 `zh-en-sync`。使用默认预设无需新增配置。手写启用列表时加入 `lang-sync`，需要网页徽标再加入 `sync-badges`，其余插件保持原样。
- 删除旧的 `[plugins.zh-en-sync]` 配置段及 `sync_tool` 键。不要把旧脚本路径交给新插件。遇到“未知插件”时先查本机覆盖文件。
- 保留论文 ID、文档 ID 和段落 ID。批注要靠这些编号找到原文。

## 3. 先预览，再写入

在论文仓库根目录执行。把 `example` 换成论文 ID 或目录名。自定义配置时，每条命令都加同一组 `--config /path/to/config.toml --repo /path/to/repo` 参数。

```bash
marglot migrate-langs --paper example
```

先检查模式、移动清单、新配置和同步记录数。预览成功退出也可能列出“需手工”项。先修正这些路径并重新预览。工具会拒绝带有手工项的写入。另看说明文字、历史记录及仓库外的 CI、编辑器和编译脚本，这些引用可能需要自己修改。看到 `nothing` 或与预期不符的模式时先检查选中的论文和根目录。

确认预览正确后执行一次。

```bash
marglot migrate-langs --paper example --write
```

Git 稿件使用 `git mv`，移动可能已暂存，其他改写和新文件还需检查。非 Git 稿件会自动备份，默认在 `~/.local/state/marglot/backups/` 下，可在写入时用 `--backup-dir` 指定仓库外尚不存在的目录。记下输出的备份路径。

| 原位置或写法 | 迁移后 |
| --- | --- |
| `main.tex`、`sections/` | `langs/en/main.tex`、`langs/en/sections/` |
| `zh/main.tex`、`zh/sections/` | `langs/zh/main.tex`、`langs/zh/sections/` |
| `lang-en.tex`、`zh/lang-zh.tex` | 各语言目录的 `lang.tex` |
| `shared/` | 保留在稿件根目录 |
| 英文编号行的 `zh=` 与旧同步记录 | 导入根目录 `SYNC.json` 的 `paper.lang_sync.v2`，去掉编号行上的 `zh=`，保留段号 |

不要提前删掉旧指纹。迁移器用它恢复上次对齐状态，缺失标记、单侧缺段和已有分歧需要人工复核。

## 4. 验收后再恢复协作

```bash
marglot sync status --paper example
marglot sync check --paper example
```

核对各语言段数、编号、告警和原有分歧。`diverged` 表示多方都改过，先比较原文，确认各语种表达一致后才对齐。不要用批量对齐清掉旧差异。按新清单在各语言目录重新编译正文和补充材料，比较页数、图表、参考文献和交叉引用。重启服务后抽查旧批注、已读状态、文档切换和语言选择。

Git 用户检查 `git status --short`、`git diff` 和 `git diff --cached`，只暂存本次迁移文件，单独提交。把这次提交作为下一轮比较起点。通知协作者更新本机插件设置和旧路径，避免再次执行写入。

## 5. 下一轮改稿

以下示例假设刚提交迁移，随后修改工作区。已有新同步标签时可把 `HEAD` 换成实际的 `lang-sync/N` 标签。

```bash
marglot sync tasks --paper example --since HEAD --to en
# 翻译并核对后，把 intro-01 换成实际段号
marglot sync align --paper example intro-01
marglot sync check --paper example
marglot sync status --paper example
# 所有段均已同步、检查通过且需要创建本地同步标签时
marglot sync mark --paper example
```

`align` 只记录指纹，不翻译正文。仅润色一种语言且含义不变时，可用 `marglot sync align --paper example intro-01 --only en --note grammar`。旧脚本的 PDF 对照报告没有同名替代命令，请分别编译和核对。

## 出错时如何回退

停止写入，保存现场和错误输出。若只做了预览，稿件无需还原。若已开始写入，把当前目录另存，使用同一恢复点的稿件、配置、状态库和旧程序在独立目录恢复。已提交且团队共享的迁移可用 `git revert <迁移提交>` 撤回受控文件，再恢复未纳入 Git 的状态和本机配置。核实旧批注与 PDF 后再开放编辑。不要让旧程序打开已升级的唯一一份批注库。
