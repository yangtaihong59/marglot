# Marglot 开发与发布

仓库保留两个长期分支。普通用户克隆默认分支 `main`。从 Git 工作区升级时，Marglot 跟随当前分支的上游，切到 `dev` 会收到尚未发布的改动。

| 分支 | 用途 | 提交方式 |
| --- | --- | --- |
| `main` | 稳定版，GitHub Pages 从这里部署 | 通过 Pull Request 合入，等待 `Marglot checks` 通过 |
| `dev` | 日常开发、修复、集成测试 | 维护者可以直接提交，也可接受以 `dev` 为目标的 Pull Request |

两个分支都禁止强推和删除。请勿提交个人论文、批注库、凭据或本机配置。

## 日常开发

```bash
git fetch origin
git switch dev
git pull --ff-only origin dev
```

首次切换时，Git 会从唯一的远端同名分支创建本地跟踪分支。提交前用 `git diff --cached` 检查暂存内容。完成测试后运行 `git push origin dev`。外部贡献者请从自己的 fork 向 `dev` 提交 Pull Request。

## 检查

CI 在两个分支的推送和 Pull Request 上运行核心回归测试并构建文档。完整命令见 [checks.yml](.github/workflows/checks.yml)。涉及网页交互时，另用 Playwright 运行受影响的浏览器测试。涉及配置或数据格式变化时，更新迁移指南和更新记录。

## 发布

1. 核对 `main...dev` 差异、更新记录和测试结果。用 `dev` 向 `main` 发起 Pull Request。
2. 等待检查通过，选择 **Create a merge commit**，保留开发历史。不要删除 `dev`。维护者独立发布时无需第二人批准。
3. 确认 Pages 部署结果（有文档变更时），将发布提交同步回开发分支。

```bash
git fetch origin
git switch dev
git pull --ff-only origin dev
git merge --ff-only origin/main
git push origin dev
```

如果发布期间 `dev` 已有新提交，快进会停止。此时在 `dev` 合并 `origin/main`，检查差异、解决冲突并重新测试后再推送。需要回退版本时，用新的撤销提交走同样的发布流程，不改写已发布历史。
