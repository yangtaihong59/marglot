"""``python -m paper_review`` 的兼容入口：打印一行改名提示后转发到 ``python -m marglot``。"""

import sys

from marglot.branding import APP_TITLE, LEGACY_PACKAGE, PACKAGE
from marglot.cli import main

print(f"提示：{LEGACY_PACKAGE} 已改名为 {APP_TITLE}，请改用 python -m {PACKAGE}（本次已自动转发）。",
      file=sys.stderr, flush=True)
sys.exit(main())
