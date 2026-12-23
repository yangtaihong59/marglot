"""内置插件清单（显式列出，顺序即默认加载顺序；依赖由插件核心再做拓扑排序）。

这是唯一按名字列出插件的地方（组合根）：核心模块只经钩子、事件与服务使用插件，需要默认插件集合时才
惰性 import 本模块；``marglot.ext.*`` 不得 import 本模块（见 tests/test_boundaries.py）。"""

from __future__ import annotations

from .ext.access import ACCESS_LOOPBACK, STORE_SQLITE
from .ext.block_edit import BLOCK_EDIT
from .ext.builds import BUILDS
from .ext.crossrefs import CROSSREFS
from .ext.diff_rounds import DIFF_ROUNDS
from .ext.evidence import EVIDENCE, EVIDENCE_UI
from .ext.export_md import EXPORT_MD
from .ext.figures import FIGURES
from .ext.floats import FLOATS
from .ext.image_review import IMAGE_REVIEW
from .ext.init_docs import INIT_DOCS
from .ext.katex import KATEX
from .ext.lang_profiles import LANG_PROFILES
from .ext.latex import RENDER_LATEX, SOURCE_LATEX
from .ext.pages import PAGES
from .ext.pdf_view import PDF_VIEW
from .ext.round_events import ROUND_EVENTS
from .ext.search import SEARCH
from .ext.skeleton import SKELETON
from .ext.style_memory import STYLE_MEMORY
from .ext.ui import DIFF_VIEW, DRAFTS, RAIL, READING_PROGRESS, SYNC_BADGES, TOC, WORD_COUNT
from .ext.video import VIDEO
from .ext.lang_sync import LANG_SYNC
from .tools import declare

# 前端插件的顺序也是段头徽标、操作按钮等按插件顺序排列时的顺序（改动对比、同步状态、已读）。
BUILTIN = (ACCESS_LOOPBACK, STORE_SQLITE, SOURCE_LATEX, RENDER_LATEX, LANG_PROFILES, KATEX, FIGURES, FLOATS, IMAGE_REVIEW, LANG_SYNC, DIFF_ROUNDS,
           BUILDS, PAGES, PDF_VIEW, EXPORT_MD, INIT_DOCS, EVIDENCE, EVIDENCE_UI, ROUND_EVENTS, DIFF_VIEW, SYNC_BADGES,
           READING_PROGRESS, WORD_COUNT, TOC, RAIL, DRAFTS, SKELETON, BLOCK_EDIT, STYLE_MEMORY, VIDEO, SEARCH, CROSSREFS)
# 内置插件的外部命令声明在 import 时登记，插件的实现模块（不经宿主直接调用时）也受同一白名单约束。
for _plugin in BUILTIN:
    declare(_plugin.name, _plugin.capabilities)

# enable 未指定时采用 default。显式列表（包括 minimal 的空列表）只在基础插件之上添加所列插件。
PRESETS = {
    "default": ("builds", "skeleton", "lang-sync", "sync-badges", "evidence", "evidence-ui", "round-events", "block-edit", "style-memory", "search", "crossrefs"),
    "minimal": (),
}
