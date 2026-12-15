"""纯前端的内置插件：目录、阅读进度、字数统计、批注列表、离线草稿、同步徽标、改动对比。

代码在平铺窗口壳里（static/shell/，设计见 static/DESIGN.md）：应用用 ``Tiling.app(name, {plugin})``、文档扩展用
``Tiling.docExt(<插件名>, …)`` 登记，壳按页面上的插件清单（``<meta name="marglot-plugins">``）决定加载哪些。
后端不需要为它们登记任何东西；插件关闭后对应应用不出现在启动器里、文档扩展不加载。
"""

from __future__ import annotations

from ..plugins import Plugin, PluginContext


def _frontend_only(ctx: PluginContext) -> None:
    """前端由壳按插件名开关，后端无需登记。"""


TOC = Plugin(name="toc", display_name="目录", category="阅读与导航", version="1", summary="应用“目录”：条目、节号、各节未读 / 修改 / 批注计数、当前节高亮（前端）",
             setup=_frontend_only)
READING_PROGRESS = Plugin(name="reading-progress", display_name="阅读进度", category="阅读与导航", version="1",
                          summary="逐段已读、阅读进度环、未读跳转（u / p）与“标为已读”（前端；已读数据仍存批注库）",
                          setup=_frontend_only)
WORD_COUNT = Plugin(name="word-count", display_name="字数统计", category="阅读与导航", version="1",
                    summary="正文词数 / 字数与字符数统计、选区统计与设置开关（前端）",
                    setup=_frontend_only)
RAIL = Plugin(name="rail", display_name="批注列表", category="阅读与导航", version="1", summary="应用“批注列表”：本论文全部批注按文档分组，点一条跳到该段（前端）",
              setup=_frontend_only)
SYNC_BADGES = Plugin(name="sync-badges", display_name="同步徽标", category="中英同步", version="1", default=False, requires=("zh-en-sync",),
                     summary="同步徽标：逐段同步状态、缺段折叠条的状态、“已同步”标记开关与文档管理里的同步点（前端）",
                     setup=_frontend_only)
DIFF_VIEW = Plugin(name="diff-view", display_name="对比界面", category="批注与协作轮次", version="1", requires=("diff-rounds",),
                   summary="改动对比界面：本轮修改徽标、段落“对比”、对比基准与“本轮修改”筛选、批注“改前 / 改后”（前端）",
                   setup=_frontend_only)
DRAFTS = Plugin(name="drafts", display_name="离线草稿", category="批注与协作轮次", version="1", summary="离线草稿：网络失败时暂存新批注、恢复后补发、顶栏“待发送”（前端）",
                setup=_frontend_only,
                capabilities=("write:浏览器 localStorage paper-review:drafts",))
