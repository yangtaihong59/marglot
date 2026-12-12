"""工具名称与环境变量前缀的唯一来源。

改名时只改这里（再加上包目录 git mv 与 import 替换这一步机械操作；原名 paper-review，2026-11-29 更名）：网页标题、浏览器标签后缀、
命令行描述、服务端启动提示、FastAPI 标题都从这里取；index.html 里的 {{APP_TITLE}} 等占位符由服务端替换。

下列持久化标识**不随名字变化**，以免旧批注、证据与轮次快照对不上：
SQLite / 导出 / 证据的 schema 字符串（``paper_review.*.v*``）、``refs/paper-review/...`` 快照引用与其提交作者名、
论文目录下的 ``paper-review.toml`` 文档清单、``paper-session/review/`` 数据目录、
浏览器 localStorage 键（``paper-review:``）与写请求头 ``X-Paper-Review``。
"""

from __future__ import annotations

import os

APP_NAME = "Marglot"               # 英文名：margin（页边）+ polyglot（多语）
APP_NAME_ZH = "朱批"                # 中文名：古人以朱笔在页边批注
APP_TITLE = f"{APP_NAME} · {APP_NAME_ZH}"   # 页面加载前的 <title>
APP_SHORT = APP_NAME_ZH             # 浏览器标签后缀：“<论文> · 朱批”
APP_TAGLINE = "人与 AI 共同写作 LaTeX 论文的工作台"
PACKAGE = "marglot"                 # 包名与命令名（python -m marglot）
LEGACY_PACKAGE = "paper_review"     # 原名 paper-review，旧入口 python -m paper_review 仍转发到这里

# 环境变量前缀，按顺序查找、靠前优先：新前缀 MARGLOT_，旧前缀 PAPER_REVIEW_ 仍接受。
ENV_PREFIXES = ("MARGLOT_", "PAPER_REVIEW_")


def env(suffix: str, default: str | None = None) -> str | None:
    """依次读 <前缀><suffix>（见 ENV_PREFIXES），都没有时返回 default。"""
    for prefix in ENV_PREFIXES:
        value = os.environ.get(prefix + suffix)
        if value is not None:
            return value
    return default


def html_placeholders() -> dict[str, str]:
    """index.html 占位符 → 文本。"""
    return {"APP_TITLE": APP_TITLE, "APP_NAME": APP_NAME, "APP_NAME_ZH": APP_NAME_ZH, "APP_SHORT": APP_SHORT}
