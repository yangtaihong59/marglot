"""纯前端的内置插件（后端只负责注入脚本）：目录、阅读进度、批注侧栏、离线草稿、手机底部工具栏、快捷键说明、
同步徽标、改动对比。

这些功能的代码在 static/<名字>.js，以 ``Marglot.plugin`` 注册；核心只经前端钩子（docLoaded、rendered、
rowBadges…）与插槽（para-head、pbar、settings-section、drawer…）调用它们，不按名字认插件。插件未启用时
对应钩子没有实现者、插槽里没有内容，标了 ``data-plugin`` 的界面隐藏。
"""

from __future__ import annotations

from ..plugins import Plugin, PluginContext


def _script(path: str):
    def setup(ctx: PluginContext) -> None:
        ctx.add_script(path)
    return setup


TOC = Plugin(name="toc", version="1", summary="目录：条目、节号、各节未读/修改/批注计数、当前节高亮（前端）",
             setup=_script("static/toc.js"))
MOBILE_DOCK = Plugin(name="mobile-dock", version="1", summary="手机底部工具栏：目录、视图、阅读进度、设置按钮放到拇指够得着的位置（前端）",
                     setup=_script("static/mobile-dock.js"))
READING_PROGRESS = Plugin(name="reading-progress", version="1",
                          summary="逐段已读、阅读进度环、未读跳转（u / p）与“标为已读”（前端；已读数据仍存批注库）",
                          setup=_script("static/reading-progress.js"))
RAIL = Plugin(name="rail", version="1", summary="批注侧栏：卡片贴着引文排布（Google Docs 式）；关闭后批注总在段下（前端）",
              setup=_script("static/rail.js"))
SHORTCUTS_HELP = Plugin(name="shortcuts-help", version="1",
                        summary="快捷键说明：设置里的“快捷键”一节与 ? 键，条目由核心与各插件声明（前端）",
                        setup=_script("static/shortcuts-help.js"))
SYNC_BADGES = Plugin(name="sync-badges", version="1", default=False, requires=("zh-en-sync",),
                     summary="同步徽标：逐段同步状态、缺段折叠条的状态、“已同步”标记开关与信息栏的同步点（前端）",
                     setup=_script("static/sync-badges.js"))
DIFF_VIEW = Plugin(name="diff-view", version="1", requires=("diff-rounds",),
                   summary="改动对比界面：本轮修改徽标、段落“对比”、对比基准与“只看本轮改过的段落”筛选、批注“改前 / 改后”（前端）",
                   setup=_script("static/diff-view.js"))
DRAFTS = Plugin(name="drafts", version="1", summary="离线草稿：网络失败时暂存新批注、恢复后补发、顶栏“待发送”（前端）",
                setup=_script("static/drafts.js"),
                capabilities=("write:浏览器 localStorage paper-review:drafts",))
