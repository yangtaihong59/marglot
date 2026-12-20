"""段落模型（核心合同）：渲染插件交给核心的条目，以及核心对“渲染结果”“文档源环境”的要求。

核心不解析任何标记语言，也不看渲染器的节点模型：它只按这里的字段把中英两侧按编号对齐、标出改动、组装成行。
渲染插件（内置的是 LaTeX 渲染）负责把自己的解析结果填进 ``Item``，并在渲染结果上给出 ``classify`` 与 ``differ``。

``doc.render`` 返回的渲染结果须提供：
- ``items: list[Item]``：一种语言的条目，按源码顺序；
- ``title: str``、``aux_info: dict``、``stats() -> dict``、``bib_tables(lang) -> dict``；
- ``classify(cells: dict[str, Item | None]) -> (kind, wide)``：一行（各语言条目合在一起，None 表示该语言没有这段）的块类型与是否通栏，
  ``kind`` 取自 ``BLOCK_KINDS``；
- ``differ``：改动对比，``same(a, b) -> bool``（两组词元是否相同）、``whole(tokens, state) -> html``（整段新增或删除）、
  ``html(old, new, lang) -> html``（行内对比）。

``doc.source`` 返回的环境须提供 ``files``（本次读到的源文件，相对文档根目录）与 ``warnings``（遍历告警）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# 块的类型（行的 kind 字段；前端按 kind-<类型> 排版）。
BLOCK_KINDS = ("para", "figure", "table", "float-part", "title", "author", "abstract", "keywords", "item", "equation")
# 参与节号与目录的标题层级。
SECTION_LEVELS = ("part", "chapter", "section", "subsection", "subsubsection")


@dataclass
class Item:
    """一种语言里的一个条目：正文块（type="block"）或标题（type="heading"）。"""

    type: str
    id: str | None              # 块：编号（未编号块为 ~… 伪编号）；标题：独立编号，没有时为 None
    file: str                   # 源文件（相对该语言的根目录）
    line: int
    html: str = ""
    tokens: list = field(default_factory=list)  # 改动对比用的词元，由同一渲染结果的 differ 解释
    sha: str = ""               # 块内容指纹（批注与已读按它判断段落是否改过）
    visible: bool = True        # 块渲染后是否有可见内容
    unmarked: bool = False      # 没有编号行的文字
    part: str = "main"          # main / supp（旧用法：正文后接补充材料）
    labels: list = field(default_factory=list)
    media: list = field(default_factory=list)  # 块里的图片 [{id, url, name}]
    level: str = ""             # 标题层级（SECTION_LEVELS 之一或更低）
    starred: bool = False
    label: str | None = None    # 标题的交叉引用标签
    number: str = ""
    text: str = ""
    title: str = ""             # 标题在目录里的文字（去掉修订删去的原文、取书签版本等）；空时同 text
    anchor: str = ""
    as_block: Callable[[], "Item"] | None = None  # 标题与另一语言的正文块同号时，按行内标题块显示
    source: Any = None          # 文档源的原始条目（行变换插件按需读取，核心不看）
    native: Any = None          # 渲染器私有数据（classify 用，核心不看）
