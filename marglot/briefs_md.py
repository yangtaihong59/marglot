# SPDX-License-Identifier: MPL-2.0

"""简报 Markdown 渲染与稳定段落编号（基于 markdown-it-py）。

安全边界：
- MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])，原始 HTML 按文本转义；
- 链接仅允许 http(s) 与站内 marglot: 格式（由启用的插件目录解析），拒绝 javascript:/data:/任意相对路径等；
- 图片仅允许简报库 assets/ 位图并改写为 api/briefs/assets/<name>，外部或非法图片不显示。

段落编号按“类型前缀（h/p/l/t/c/f/q）+ 归一化内容 SHA-256 前 8 位”生成，重复块追加 -2/-3。
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections import Counter
from typing import Callable
from urllib.parse import urlsplit

from markdown_it import MarkdownIt

from .briefs import ALLOWED_IMAGE_EXTS, ASSET_NAME_RE, BRIEFS_PAPER_ID, brief_signature
from .links import LinkCatalog

_HEADING_LEVELS = {"h1": "section", "h2": "section", "h3": "subsection"}
_BLOCK_META = {
    "bullet_list_open": ("list", "l"), "ordered_list_open": ("list", "l"),
    "table_open": ("table", "t"), "blockquote_open": ("quote", "q"),
    "fence": ("code", "c"), "code_block": ("code", "c"),
}
_ASSET_PREFIXES = ("./assets/", "assets/", "/api/briefs/assets/", "api/briefs/assets/")


def parse_marglot_link(raw: str) -> dict | None:
    """兼容旧的无宿主短链接解析接口。"""
    try:
        return LinkCatalog().parse(raw.strip()) if raw.strip().lower().startswith("marglot:") else None
    except ValueError:
        return None


def format_marglot_link(*, paper: str | None = None, doc: str = "main", para: str | None = None,
                        note: int | None = None, round_num: int | None = None,
                        brief: str | None = None) -> str:
    """按统一站内格式构造 marglot: URL。"""
    if brief is not None:
        link = dict(kind="brief", brief=brief, para=para)
    elif not paper:
        raise ValueError("缺少 paper 参数")
    elif note is not None:
        link = dict(kind="note", paper=paper, note=note)
    elif round_num is not None:
        link = dict(kind="round", paper=paper, round=round_num)
    else:
        link = dict(kind="paper", paper=paper, doc=doc or "main", para=para)
    return LinkCatalog().format(link)[0]


def _link_kind(url: str) -> str | None:
    if not url or any(ord(c) < 32 for c in url) or url.startswith("//") or "\\" in url:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return "external"
    if parsed.scheme == "marglot" or url.startswith(("?to=", "?paper=")):
        return "marglot"
    return None


def _marglot_link_title(info: dict) -> str:
    kind = info["kind"]
    if kind == "paper":
        parts = [f"打开论文 {info['paper']}"]
        if info.get("doc") and info["doc"] != "main":
            parts.append(info["doc"])
        if info.get("para"):
            parts.append(f"段落 {info['para']}")
        return " · ".join(parts)
    if kind == "note":
        return f"打开 {info['paper']} 的批注 #{info['note']}"
    if kind == "round":
        return f"打开 {info['paper']} 的第 {info['round']} 轮批注列表"
    if kind == "brief":
        base = f"打开简报 {info['brief']}"
        return f"{base} · {info['para']}" if info.get("para") else base
    return ""


def _safe_asset_name(raw: str) -> str | None:
    """校验图片路径：仅允许简报库 assets/<filename> 或 api/briefs/assets/<filename>。"""
    url = raw.strip()
    if not url or "\\" in url:
        return None
    parsed = urlsplit(url)
    if parsed.scheme or parsed.netloc:
        return None
    name = next((parsed.path[len(p):] for p in _ASSET_PREFIXES if parsed.path.startswith(p)), None)
    if not name or not ASSET_NAME_RE.fullmatch(name) or ".." in name or "/" in name:
        return None
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return name if ext in ALLOWED_IMAGE_EXTS else None


def _is_asset_candidate(raw: str) -> bool:
    url = raw.strip()
    return bool(url) and not any(ord(c) < 32 for c in url) and "\\" not in url and url.startswith(_ASSET_PREFIXES)


def _build_md() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    # markdown-it 对链接与图片共用 validateLink：放行合法链接与 assets/ 图片候选，
    # 随后在 render_link_open 中剥离非合法链接的 <a>，在 render_image 中丢弃非法图片。
    md.validateLink = lambda url: _link_kind(url) is not None or _is_asset_candidate(url)

    def render_link_open(tokens, idx, options, env) -> str:
        tok = tokens[idx]
        stack = env.setdefault("_link_strip", []) if isinstance(env, dict) else None
        raw = tok.attrGet("href") or ""
        kind = _link_kind(raw)
        resolver = env.get("resolver")
        resolved = resolver(raw) if kind and resolver else None
        if resolved is not None:
            kind = "marglot"
        fallback = parse_marglot_link(raw) if kind == "marglot" and resolved is None else None
        if kind == "marglot" and not resolved and not fallback:
            kind = None
        if kind is None:
            if stack is not None:
                stack.append(True)
            return ""
        if stack is not None:
            stack.append(False)
        if kind == "external":
            tok.attrSet("target", "_blank")
            tok.attrSet("rel", "noopener noreferrer")
            return md.renderer.renderToken(tokens, idx, options, env)
        if kind == "marglot":
            resolved = resolved or {"ok": True, "link": fallback}
            payload = resolved.get("link") or {}
            tok.attrJoin("class", "brief-link")
            tok.attrSet("data-marglot-kind", payload.get("kind", "unknown"))
            if not resolved.get("ok"):
                reason = str(resolved.get("reason") or "链接目标不存在")
                # 失效链接移除 href（HTML 占位链接），不可跳转但保留样式与提示
                tok.attrs = {k: v for k, v in (tok.attrs or {}).items() if k != "href"}
                tok.attrJoin("class", "is-broken")
                tok.attrSet("aria-disabled", "true")
                tok.attrSet("data-broken-reason", reason)
                tok.attrSet("title", f"链接失效：{reason}")
                return md.renderer.renderToken(tokens, idx, options, env)
            merged = payload
            if resolved.get("web"):
                tok.attrSet("href", resolved["web"])
                tok.attrSet("data-short", resolved["short"])
            for field in ("paper", "doc", "para", "note", "round", "brief"):
                if merged.get(field) is not None:
                    tok.attrSet(f"data-{field}", str(merged[field]))
            tok.attrSet("title", _marglot_link_title(merged) or "打开" + resolved.get("title", merged["kind"]))
            return md.renderer.renderToken(tokens, idx, options, env)
        return md.renderer.renderToken(tokens, idx, options, env)

    def render_link_close(tokens, idx, options, env) -> str:
        stack = env.get("_link_strip") if isinstance(env, dict) else None
        if stack and stack.pop():
            return ""
        return md.renderer.renderToken(tokens, idx, options, env)

    def render_image(tokens, idx, options, env) -> str:
        tok = tokens[idx]
        if env.get("field"):
            return html.escape(tok.content)
        name = _safe_asset_name(tok.attrGet("src") or "")
        if not name:
            return ""
        tok.attrSet("src", f"api/briefs/assets/{name}")
        tok.attrSet("alt", md.renderer.renderInlineAsText(tok.children or [], options, env).strip())
        tok.attrSet("loading", "lazy")
        tok.attrSet("data-zoom", "1")
        return md.renderer.renderToken(tokens, idx, options, env)

    def render_code(tokens, idx, _options, _env) -> str:
        tok = tokens[idx]
        lang = (tok.info.split(maxsplit=1)[0] if tok.info else "").strip()
        cls = f' class="lang-{html.escape(lang, quote=True)}"' if lang else ""
        return f'<pre class="brief-code"><code{cls}>{html.escape(tok.content.rstrip(chr(10)))}</code></pre>'

    def render_quote_open(tokens, idx, options, env) -> str:
        tokens[idx].attrJoin("class", "brief-quote")
        return md.renderer.renderToken(tokens, idx, options, env)

    md.renderer.rules.update({
        "link_open": render_link_open,
        "link_close": render_link_close,
        "image": render_image,
        "fence": render_code,
        "code_block": render_code,
        "blockquote_open": render_quote_open,
        "table_open": lambda *_a: '<div class="table-wrap"><table class="brief-table">',
        "table_close": lambda *_a: "</table></div>",
    })
    return md


_MD = _build_md()


def _iter_top_blocks(tokens):
    i, n = 0, len(tokens)
    while i < n:
        if tokens[i].nesting == 1:
            j = next((k for k in range(i + 1, n) if tokens[k].level == 0 and tokens[k].nesting == -1), n - 1)
            yield tokens[i : j + 1]
            i = j + 1
        else:
            yield [tokens[i]]
            i += 1


def parse_markdown_rows(detail: str, filename: str = "brief.json", *,
                        resolver: Callable[[str], dict | None] | None = None) -> list[dict]:
    """将 Markdown 文本按顶层块解析为 Marglot 阅读窗口行数组，并分配稳定内容哈希编号。"""
    if not detail or not detail.strip():
        return []
    text = detail.replace("\r\n", "\n").replace("\r", "\n")
    src_lines = text.splitlines()
    seen: Counter = Counter()
    rows: list[dict] = []
    md_env = {"resolver": resolver} if resolver is not None else {}

    def append_row(prefix: str, canonical: str, line: int, body_html: str, *,
                   kind: str = "", level: str = "", plain: str = "") -> None:
        norm = re.sub(r"\s+", " ", canonical.strip())
        base_id = f"{prefix}-{hashlib.sha256(f'{prefix}:{norm}'.encode('utf-8')).hexdigest()[:8]}"
        seen[base_id] += 1
        pid = base_id if seen[base_id] == 1 else f"{base_id}-{seen[base_id]}"
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        zh = {"html": body_html, "file": filename, "line": line, "sha": sha, "labels": [], "visible": True}
        row = {"key": f"b:{pid}", "id": pid, "cells": {"zh": zh}, "changed": {}}
        if level:
            zh.update({"text": plain, "anchor": pid, "number": ""})
            row.update({"type": "heading", "level": level})
        else:
            row.update({"type": "block", "kind": kind})
        rows.append(row)

    for group in _iter_top_blocks(_MD.parse(text)):
        tok = group[0]
        if tok.type == "hr":
            continue
        start, end = tok.map or (0, 0)
        line, raw_src = start + 1, "\n".join(src_lines[start:end]).strip()

        if tok.type == "heading_open":
            inline = group[1]
            if rendered := _MD.renderer.renderInline(inline.children or [], _MD.options, md_env).strip():
                plain = _MD.renderer.renderInlineAsText(inline.children or [], _MD.options, md_env).strip()
                append_row("h", inline.content, line, rendered,
                           level=_HEADING_LEVELS.get(tok.tag, "subsubsection"), plain=plain)
        elif tok.type == "paragraph_open":
            children = group[1].children or []
            if len(children) == 1 and children[0].type == "image":
                img = children[0]
                if asset := _safe_asset_name(img.attrGet("src") or ""):
                    alt = _MD.renderer.renderInlineAsText(img.children or [], _MD.options, md_env).strip()
                    cap = f"<figcaption>{html.escape(alt)}</figcaption>" if alt else ""
                    img_html = _MD.renderer.renderInline([img], _MD.options, md_env)
                    append_row("f", f"{asset}:{alt}", line,
                               f'<figure class="brief-fig">{img_html}{cap}</figure>', kind="figure")
            elif inner := _MD.renderer.renderInline(children, _MD.options, md_env).strip():
                append_row("p", raw_src, line, f"<p>{inner}</p>", kind="para")
        elif tok.type in _BLOCK_META:
            kind, prefix = _BLOCK_META[tok.type]
            if rendered := _MD.renderer.render(group, _MD.options, md_env).strip():
                canonical = tok.content.rstrip("\n") if kind == "code" else raw_src
                append_row(prefix, canonical, line, rendered, kind=kind)
    return rows


_BRIEF_FIELD_LABELS = (
    ("summary", "现状"),
    ("next", "下一步"),
    ("eta", "预计"),
    ("paths", "路径"),
)


def decision_sha(decision: dict) -> str:
    """决策题目与选项的确定性摘要（用于判断会话是否修改了题目或选项）。"""
    payload = {
        "question": decision.get("question") or "",
        "type": decision.get("type") or "single",
        "options": decision.get("options") or [],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def render_field(text: str, resolver=None) -> str:
    """含链接时渲染行内 Markdown。无链接的旧字段保留原样。"""
    if "](" not in text:
        return html.escape(text)
    return _MD.renderInline(text, {"resolver": resolver, "field": True})


def render_field_rows(brief: dict, filename: str = "brief.json", *, resolver=None) -> list[dict]:
    """将 summary / next / eta / paths 生成为可批注的字段行（位于正文之前）。"""
    rows: list[dict] = []
    for key, label in _BRIEF_FIELD_LABELS:
        if key == "paths":
            vals = brief.get("paths")
            if not isinstance(vals, list) or not vals:
                continue
            canonical = "\n".join(vals)
            body_html = '<div class="bf-paths">' + "".join(f"<code>{html.escape(p)}</code>" for p in vals) + "</div>"
        else:
            val = brief.get(key)
            if not isinstance(val, str) or not val.strip():
                continue
            canonical = val
            body_html = f"<p>{render_field(val, resolver)}</p>"
        pid = f"field-{key}"
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        zh = {"html": body_html, "file": filename, "line": 0, "sha": sha, "labels": [], "visible": True}
        rows.append({
            "key": f"b:{pid}", "id": pid, "type": "block", "kind": "field",
            "field": key, "field_label": label, "cells": {"zh": zh}, "changed": {},
        })
    return rows


def render_decision_rows(brief: dict, filename: str = "brief.json") -> list[dict]:
    """将 decisions 生成为决策卡行（位于字段行之后、正文之前）。"""
    rows: list[dict] = []
    for dec in brief.get("decisions") or []:
        if not isinstance(dec, dict) or not dec.get("id"):
            continue
        pid = f"dec-{dec['id']}"
        sha = decision_sha(dec)
        zh = {"html": "", "file": filename, "line": 0, "sha": sha, "labels": [], "visible": True}
        rows.append({
            "key": f"b:{pid}", "id": pid, "type": "block", "kind": "decision",
            "decision": dec, "cells": {"zh": zh}, "changed": {},
        })
    return rows


def render_brief_rows(brief: dict, *, filename: str | None = None,
                      resolver: Callable[[str], dict | None] | None = None) -> list[dict]:
    """按固定顺序生成简报全部阅读行：字段行 → 决策卡 → detail Markdown 行。"""
    fname = filename or f"{brief['id']}.json"
    return [
        *render_field_rows(brief, fname, resolver=resolver),
        *render_decision_rows(brief, fname),
        *parse_markdown_rows(brief.get("detail") or "", filename=fname, resolver=resolver),
    ]


def render_brief_document(brief: dict, current_round: dict, *,
                          resolver: Callable[[str], dict | None] | None = None) -> dict:
    """组装与阅读窗口兼容的 /document 响应。"""
    bid = brief["id"]
    rows = render_brief_rows(brief, filename=f"{bid}.json", resolver=resolver)
    outline = [
        {"key": r["key"], "id": r["id"], "level": r["level"], "title": r["cells"]["zh"]["text"], "number": "", "pair": None}
        for r in rows if r["type"] == "heading"
    ]
    meta = {k: brief[k] for k in ("id", "session", "area", "title", "state", "summary", "next", "eta",
                                  "paths", "decisions", "updated", "order", "version", "source") if k in brief}
    return {
        "paper": {"id": BRIEFS_PAPER_ID, "dir": BRIEFS_PAPER_ID, "name": "简报"},
        "document": {"id": bid, "name": brief.get("title") or bid, "kind": "brief", "kind_name": "简报",
                     "langs": ["zh"], "monolingual": "zh"},
        "header": {"base": {"ref": "", "commit": None, "short": "", "note": "", "requested": None, "disabled": True},
                   "brief": meta},
        "rows": rows,
        "toc": outline,
        "toc_langs": {"zh": {"entries": outline}, "en": {"entries": []}},
        "bib": {}, "sync_global": [], "stats": {"render": {}}, "options": {"supp": False},
        "signature": brief_signature(brief),
        "round": current_round,
    }
