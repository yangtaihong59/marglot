"""内置插件清单（显式列出，顺序即默认加载顺序；依赖由插件核心再做拓扑排序）。

这是唯一按名字列出插件的地方（组合根）：核心模块只经钩子、事件与服务使用插件，需要默认插件集合时才
惰性 import 本模块；``marglot.ext.*`` 不得 import 本模块（见 tests/test_boundaries.py）。"""

from __future__ import annotations

from .ext.access import ACCESS_LOOPBACK, STORE_SQLITE
from .ext.block_edit import BLOCK_EDIT
from .ext.builds import BUILDS
from .ext.diff_rounds import DIFF_ROUNDS
from .ext.evidence import EVIDENCE, EVIDENCE_UI
from .ext.export_md import EXPORT_MD
from .ext.figures import FIGURES
from .ext.floats import FLOATS
from .ext.init_docs import INIT_DOCS
from .ext.katex import KATEX
from .ext.latex import RENDER_LATEX, SOURCE_LATEX
from .ext.pages import PAGES
from .ext.pdf_view import PDF_VIEW
from .ext.round_events import ROUND_EVENTS
from .ext.skeleton import SKELETON
from .ext.style_memory import STYLE_MEMORY
from .ext.ui import DIFF_VIEW, DRAFTS, RAIL, READING_PROGRESS, SYNC_BADGES, TOC, WORD_COUNT
from .ext.zh_en_sync import ZH_EN_SYNC
from .tools import declare

# 前端插件的顺序也是段头徽标、操作按钮等按插件顺序排列时的顺序（改动对比、同步状态、已读）。
BUILTIN = (ACCESS_LOOPBACK, STORE_SQLITE, SOURCE_LATEX, RENDER_LATEX, KATEX, FIGURES, FLOATS, ZH_EN_SYNC, DIFF_ROUNDS,
           BUILDS, PAGES, PDF_VIEW, EXPORT_MD, INIT_DOCS, EVIDENCE, EVIDENCE_UI, ROUND_EVENTS, DIFF_VIEW, SYNC_BADGES,
           READING_PROGRESS, WORD_COUNT, TOC, RAIL, DRAFTS, SKELETON, BLOCK_EDIT, STYLE_MEMORY)
# 内置插件的外部命令声明在 import 时登记，插件的实现模块（不经宿主直接调用时）也受同一白名单约束。
for _plugin in BUILTIN:
    declare(_plugin.name, _plugin.capabilities)

# 插件预设（marglot init-config --preset）：在各插件 Plugin.default 的基础上再开启哪些。
# basic：公开默认集合，从读稿、批注、对比起步，按需再开；author：作者预设开启的插件（中英同步、编译、
# 按块编辑、证据核实、轮次事件和写作倾向）。
PRESETS = {
    "basic": (),
    "author": ("builds", "zh-en-sync", "sync-badges", "evidence", "evidence-ui", "round-events", "block-edit", "style-memory"),
}
