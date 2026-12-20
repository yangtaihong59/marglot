"""测试用的虚构稿件仓库：在临时目录里生成带同步标签、单侧段落、插图与表格的小型 Git 仓库。

全部内容为虚构；只写入调用方给的临时目录，不触碰真实论文。
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIT = ["git", "-c", "user.name=Review Test", "-c", "user.email=review@example.invalid", "-c", "commit.gpgsign=false"]

_spec = importlib.util.spec_from_file_location("lang_sync_demo", ROOT / "marglot" / "ext" / "lang_sync" / "lang_sync.py")
_sync = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _sync
_spec.loader.exec_module(_sync)

# (编号, 中文, 英文)；英文为 None 表示该段只有中文。版本 2 对其中几段做了修改。
SECTIONS = {
    "front": ("Overview", "概述", [
        ("front-01", "本文用虚构内容演示双语审阅流程，所有数据均为示例。这里的第二句话用来提供另一个可选中的句子。",
         "This paper uses fictional content to demonstrate the review workflow. The second sentence offers another selectable sentence."),
        ("front-02", "示例方法在合成数据上取得了稳定的结果，并且运行时间很短。第二句说明数据完全虚构。",
         "The demo method gives stable results on synthetic data and runs quickly. The second sentence says the data are fictional."),
    ]),
    "introduction": ("Introduction", "引言", [
        ("intro-01", "审阅一篇双语论文需要同时对照中文和英文。人工逐段核对既慢又容易遗漏差异。",
         "Reviewing a bilingual paper requires comparing Chinese and English side by side. Manual checking is slow and easy to get wrong."),
        ("intro-02", "我们用公式 $a^2+b^2=c^2$ 展示数学排版。接着再用一句不含公式的话作为引文候选。",
         "We use the formula $a^2+b^2=c^2$ to demonstrate math typesetting. Then a formula-free sentence serves as a quote candidate."),
        ("intro-03", "这一段在第一版里写得比较啰嗦，需要精简。第二版把它压缩成了两句话。",
         "This paragraph was verbose in the first version. The second version compresses it into two sentences."),
        ("intro-04", "这一段的中文在第二版里被修改，但英文还没有同步。这会在页面上显示为英文过期。",
         "This paragraph's Chinese text changes in version two while the English is not yet synchronized."),
        ("intro-05", "第五段用来提供足够多的独立句子，方便测试选择引文。每个句子都足够长，并且在段内唯一。第三个句子继续补充一些内容。",
         "Paragraph five provides enough independent sentences for quote selection. Each sentence is long enough and unique within the paragraph."),
        ("intro-06", "第六段同样是普通文字，没有公式也没有引用。它与相邻段落一起用来测试跨段选择。",
         "Paragraph six is plain text without formulas or citations. Together with its neighbours it tests cross-paragraph selection."),
    ]),
    "method": ("Method", "方法", [
        ("meth-01", "方法部分的第一段在中英文两边都有。后面三段只有中文，用来展示单侧段落折叠条。",
         "The first paragraph of the method exists in both languages. The next three exist only in Chinese to show one-sided folding."),
        ("meth-02", "只有中文的第一段，说明单侧折叠的效果。这段话的英文尚未撰写。", None),
        ("meth-03", "只有中文的第二段，同样没有英文对应。这里写得足够长以便折叠条统计。", None),
        ("meth-04", "只有中文的第三段，结束这一组单侧段落。折叠条会把它们合并成一行。", None),
    ]),
    "results": ("Results", "结果", [
        ("res-01", "实验显示示例方法优于基线。第二句给出一个虚构的数字 12.5，仅作演示。",
         "The experiments show that the demo method beats the baseline. The second sentence gives a fictional number 12.5 for illustration."),
        ("res-02", "第二个结果段落说明误差随噪声增大而增大。第二句补充说明这是合成数据的结论。",
         "The second results paragraph says the error grows with noise. The second sentence adds that this holds for synthetic data."),
        ("res-03", "第三个结果段落总结全文，并与已有工作对照 \\cite{demo-a,demo-b,demo-c}。第二句再次强调所有结论只适用于示例。",
         "The third results paragraph summarizes the paper and compares it with prior work \\cite{demo-a,demo-b,demo-c}. The second sentence stresses that all conclusions apply to the demo only."),
    ]),
}
# 版本 2 的改动：{编号: (新中文, 新英文或 None 表示英文不动)}
V2 = {
    "intro-03": ("这一段在第二版里被压缩成了两句话。读者现在可以更快读完。", "This paragraph is compressed into two sentences in version two. Readers can now finish it faster."),
    "intro-04": ("这一段的中文在第二版里被改写，英文还没有同步。页面会提示英文过期。", None),
}
FIGURE = ("fig-01", r"\begin{figure}[t]\centering\includegraphics{figures/demo}\caption{Demo figure.}\label{fig:demo}\end{figure}",
          r"\begin{figure}[t]\centering\includegraphics{figures/demo}\caption{示例图。}\label{fig:demo}\end{figure}")
TABLE = ("tab-01",
         r"\begin{table}[t]\caption{Demo table.}\label{tab:demo}\begin{tabular}{lr}\toprule Method & Error\\ \midrule Demo & 1.0\\ Base & 2.0\\ \bottomrule\end{tabular}\end{table}",
         r"\begin{table}[t]\caption{示例表。}\label{tab:demo}\begin{tabular}{lr}\toprule 方法 & 误差\\ \midrule 示例 & 1.0\\ 基线 & 2.0\\ \bottomrule\end{tabular}\end{table}")

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c63f8ffff3f0005fe02fea7d6a5390000000049454e44ae426082")


# 虚构的三条参考文献：.aux 给编号，.bbl 给标题，用于连续引用压缩与悬停提示。
DEMO_AUX = "\\relax\n\\bibcite{demo-a}{1}\n\\bibcite{demo-b}{2}\n\\bibcite{demo-c}{3}\n"
DEMO_BBL = "\\begin{thebibliography}{1}\n" + "".join(
    f"\\bibitem{{demo-{k}}}\nA.~Author, ``{t},'' \\emph{{Demo Journal}}, 2020.\n\n"
    for k, t in (("a", "A fictional first reference"), ("b", "A fictional second reference"),
                 ("c", "A fictional third reference"))) + "\\end{thebibliography}\n"


def minimal_pdf(pages: int) -> bytes:
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [" + " ".join(f"{3 + i} 0 R" for i in range(pages)) + f"] /Count {pages} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"] * pages
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FILLER = 45  # 填充段数量：页面要有足够的高度，滚动与侧栏布局的断言才有意义


def _filler():
    for n in range(4, FILLER + 4):
        if n == 12:  # 有五个以上独立句子的段落，放在页面靠下的位置，侧栏卡片布局测试要求其上方卡片不挤占空间
            yield ("res-12", "第十二段用来提供足够多的独立句子，并且每个句子都写得很长很长，足以在正文版心里单独占满一整行甚至更多的行数。第二个句子继续补充虚构的内容，同样保证长度超过一整行，避免与相邻的句子共用同一行的位置。第三个句子描述另一个独立的虚构场景，仍然需要足够多的字数才能把后面的句子推到下一行去。第四个句子用来保证引文候选的数量，写法与前面保持一致，长度也尽量拉长一些。第五个句子用来收尾，同样保证足够的长度，让它与前后句在页面上有清楚的垂直间隔。第六个句子留作备用，避免边界情况，并且也不要太短。",
                   "Paragraph twelve has many independent sentences. Each sentence is long enough and unique within the paragraph.")
            continue
        yield (f"res-{n:02d}", f"补充的第{n}个结果段落，用来撑起页面高度。这一句同样是虚构的，并且足够长。第三句再增加一点篇幅，让侧栏有空间排布。",
               f"Filler results paragraph {n} gives the page enough height. This sentence is also fictional and long enough. A third sentence adds length so the side rail has room.")


def _paras(version: int):
    for name, (en_title, zh_title, rows) in SECTIONS.items():
        items = []
        for pid, zh, en in rows:
            if version >= 2 and pid in V2:
                new_zh, new_en = V2[pid]
                zh, en = new_zh, (new_en if new_en is not None else en)
                stale = new_en is None
            else:
                stale = False
            items.append((pid, zh, en, stale))
        if name == "results":
            items += [(pid, zh, en, False) for pid, zh, en in _filler()]
            items.append((FIGURE[0], FIGURE[2], FIGURE[1], False))
            items.append((TABLE[0], TABLE[2], TABLE[1], False))
        yield name, en_title, zh_title, items


def write_manuscript(manuscript: Path, version: int) -> None:
    (manuscript / "zh" / "sections").mkdir(parents=True, exist_ok=True)
    (manuscript / "sections").mkdir(parents=True, exist_ok=True)
    names = list(SECTIONS)
    inputs = "".join(f"\\input{{sections/{n}}}\n" for n in names)
    head = "\\documentclass{article}\n\\graphicspath{{figures/}}\n\\begin{document}\n"
    for root in (manuscript, manuscript / "zh"):
        (root / "main.tex").write_text(head + inputs + "\\end{document}\n", encoding="utf-8")
    old = {}
    for name, en_title, zh_title, items in _paras(1):
        old[name] = {pid: en for pid, _, en, _ in items}
    for name, en_title, zh_title, items in _paras(version):
        zh_lines, en_lines = [f"\\section{{{zh_title}}}"], [f"\\section{{{en_title}}}"]
        for pid, zh, en, stale in items:
            zh_lines += [f"%%¶ {pid}", zh, ""]
            if en is not None:
                fp_text = zh
                if stale:  # 英文未同步：指纹仍是旧中文的
                    fp_text = next(z for p, z, _, _ in _paras_by_name(1, name) if p == pid)
                en_lines += [f"%%¶ {pid} zh={_sync.fingerprint(fp_text)}", en, ""]
        (manuscript / "zh" / "sections" / f"{name}.tex").write_text("\n".join(zh_lines), encoding="utf-8")
        (manuscript / "sections" / f"{name}.tex").write_text("\n".join(en_lines), encoding="utf-8")


def _paras_by_name(version: int, name: str):
    for n, _, _, items in _paras(version):
        if n == name:
            return items
    return []


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output([*GIT, "-C", str(repo), *args], text=True).strip()


PLUGINS_ALL_ON = '["lang-sync", "sync-badges", "builds", "skeleton", "evidence", "evidence-ui", "round-events", "block-edit", "style-memory", "search", "crossrefs"]'


def build_demo(tmp: Path) -> Path:
    """返回 config.toml 路径。仓库内：demo-paper/manuscript，三个同步点（zh-en-sync/1..3，另有 /7 指向 HEAD）。"""
    repo = tmp / "repo"
    paper = repo / "demo-paper"
    manuscript = paper / "manuscript"
    repo.mkdir()
    git(repo, "init", "-q")
    fig = manuscript / "figures"
    fig.mkdir(parents=True)
    (fig / "demo.png").write_bytes(PNG)
    for root in (manuscript, manuscript / "zh"):
        (root / "build").mkdir(parents=True, exist_ok=True)
    (manuscript / "build" / "main.pdf").write_bytes(minimal_pdf(5))
    (manuscript / "zh" / "build" / "main.pdf").write_bytes(minimal_pdf(4))
    for root in (manuscript, manuscript / "zh"):
        (root / "build" / "main.aux").write_text(DEMO_AUX, encoding="utf-8")
        (root / "build" / "main.bbl").write_text(DEMO_BBL, encoding="utf-8")
    (repo / ".gitignore").write_text("build/\n")
    (manuscript / "SYNC.json").write_text('{"schema": "paper.lang_sync.v2", "tag": "zh-en-sync/3", "utc": "2026-11-01T00:00:00Z", "paragraphs": {}, "retired_ids": []}\n')
    (manuscript / "SYNC.md").write_text("## zh-en-sync/1\n\n## zh-en-sync/2\n\n## zh-en-sync/3\n")
    write_manuscript(manuscript, 1)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "v1")
    git(repo, "tag", "zh-en-sync/1")
    git(repo, "commit", "-q", "--allow-empty", "-m", "v1b")
    git(repo, "tag", "zh-en-sync/2")
    git(repo, "commit", "-q", "--allow-empty", "-m", "v1c")
    git(repo, "tag", "zh-en-sync/3")
    git(repo, "tag", "zh-en-sync/7")
    write_manuscript(manuscript, 2)  # 工作区中的当前稿：相对 zh-en-sync/2 有修改
    cfg = tmp / "config.toml"
    # 显式启用全部内置插件。示例配置的默认集合由 test_integration 覆盖。
    cfg.write_text(f'repo = "{repo}"\n[plugins]\nenable = {PLUGINS_ALL_ON}\n[server]\nhost = "127.0.0.1"\nport = 8790\n'
                   '[[papers]]\nid = "example"\nname = "DEMO"\ndir = "demo-paper"\nmanuscript = "manuscript"\ntitle = "示例论文"\npage_limit = 12\ndefault_base = "last-round"\n',
                   encoding="utf-8")
    return cfg
