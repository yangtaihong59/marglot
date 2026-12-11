"""用户环境：参数展开、列表标签、计数器与独立导言区。"""

from __future__ import annotations

import pytest

from marglot.ext.latex.auxdata import AuxData
from marglot.ext.latex.macros import parse_definitions, parse_env_aliases, parse_user_envs
from marglot.ext.latex.pipeline import lang_env, render_language
from marglot.ext.latex.render import to_html
from marglot.providers import WorktreeProvider
from test_parser import NoFigures, renderer


def user_renderer(preamble):
    r = renderer(macros={m.name: m for m in parse_definitions(preamble, "<test>")},
                 env_aliases=parse_env_aliases(preamble))
    r.user_envs = parse_user_envs(preamble)
    return r


def test_list_wrappers_keep_arguments_labels_and_nested_items():
    r = user_renderer(
        r"\newenvironment{tagged}[1]{\textbf{#1}\begin{list}{}{\setlength{\leftmargin}{2em}}}{\end{list}}"
        r"\newenvironment{steps}{\begin{enumerate}}{\end{enumerate}}")
    html = to_html(r.render_block(
        r"\begin{tagged}{Conclusions}\item[(i)] First."
        r"\begin{steps}\item Nested.\end{steps}"
        r"\item[\textbf{(ii)}] Second.\end{tagged}", []).nodes)
    assert '<strong>Conclusions</strong>' in html
    assert '<span class="item-label">(i)</span>' in html
    assert '<span class="item-label"><strong>(ii)</strong></span>' in html
    assert html.count('<li') == 3 and '<ol' in html and '<ul' in html
    assert not r.unknown_envs and not r.unknown


def test_list_alias_without_expansion_uses_no_list_layout_arguments():
    aliases = parse_env_aliases(r"\newenvironment{tagged}{\begin{list}{}{\setlength{\leftmargin}{2em}}}{\end{list}}")
    r = renderer(env_aliases=aliases)
    html = to_html(r.render_block(r"\begin{tagged}\item[(i)] First.\end{tagged}", []).nodes)
    assert aliases == {'tagged': 'itemize'}
    assert '<span class="item-label">(i)</span>' in html and 'First.' in html
    assert not r.unknown_envs


def test_optional_and_required_arguments_expand_both_boundaries():
    r = user_renderer(
        r"\newenvironment{note}[2][Default]{\textbf{#1: #2}}{\textit{End #2.}}"
        r"\newenvironment{outer}{\begin{quote}}{\end{quote}}")
    html = to_html(r.render_block(
        r"\begin{outer}\begin{note}{A}Body.\end{note}"
        r"\begin{note}[Chosen]{B}Other.\end{note}\end{outer}", []).nodes)
    for text in ('<strong>Default: A</strong>', '<em>End A.</em>',
                 '<strong>Chosen: B</strong>', '<em>End B.</em>', 'Body.', 'Other.'):
        assert text in html
    assert not r.unknown_envs and not r.unknown
    # 实参中的参数标记是普通文字，不能被再次替换。
    assert parse_user_envs(r"\newenvironment{x}[2]{#1 #2}{#2}")['x'].expand(['A', '#1']) == ('A #1', '#1')


def test_counter_commands_follow_source_order_and_label_current_number():
    r = user_renderer(
        r"\newenvironment{claim}[1]{\refstepcounter{claim}\textbf{Claim~\theclaim\ (#1).}}"
        r"{\stepcounter{claim}\textit{End~\theclaim.}}")
    html = to_html(r.render_block(
        r"\setcounter{claim}{2}\begin{claim}{A}\label{c:a}Body~\theclaim."
        r"\addtocounter{claim}{2}\end{claim}"
        r"\begin{claim}{B}\label{c:b}Next.\end{claim}", []).nodes)
    assert '<strong>Claim\u00a03 (A).</strong>' in html and 'Body\u00a03.' in html
    assert '<em>End\u00a06.</em>' in html
    assert '<strong>Claim\u00a07 (B).</strong>' in html and '<em>End\u00a08.</em>' in html
    assert r.source_labels == {'c:a': ('3', 'claim'), 'c:b': ('7', 'claim')}
    assert not r.unknown_envs and not r.unknown


def test_custom_counter_format_and_five_successive_propositions():
    r = user_renderer(
        r"\renewcommand{\theclaim}{P\Roman{claim}}"
        r"\newenvironment{claim}[1]{\refstepcounter{claim}\textbf{Claim~\theclaim\ (#1).}}{}")
    html = to_html(r.render_block(''.join(
        rf"\begin{{claim}}{{{i}}}\label{{claim:{i}}}Body.\end{{claim}}" for i in range(1, 6)), []).nodes)
    for i, number in enumerate(('I', 'II', 'III', 'IV', 'V'), 1):
        assert f'<strong>Claim\u00a0P{number} ({i}).</strong>' in html
        assert r.source_labels[f'claim:{i}'] == (f'P{number}', 'claim')
    assert not r.unknown_envs and not r.unknown


@pytest.mark.parametrize('definition', [
    r"\newenvironment{opaque}[1]{\iftrue #1\else Hidden\fi}{}",
    r"\newenvironment{opaque}[1]{\begin{list}{}{\def\x{#1}}}{\end{list}}",
    r"\newenvironment{opaque}[1]{#2}{}",
])
def test_unsafe_environment_keeps_arguments_and_body_with_marker(definition):
    r = user_renderer(definition)
    html = to_html(r.render_block(r"\begin{opaque}{Title}Visible body.\end{opaque}", []).nodes)
    assert 'data-unk="opaque"' in html and 'Title' in html and 'Visible body.' in html and r'\end{opaque}' not in html
    assert r.unknown_envs == {'opaque': 1}


def test_cyclic_definition_falls_back_and_nested_same_environment_expands():
    r = user_renderer(r"\newenvironment{cycle}{\begin{cycle}}{\end{cycle}}"
                      r"\newenvironment{plain}{\begin{quote}}{\end{quote}}")
    html = to_html(r.render_block(r"\begin{cycle}Visible.\end{cycle}", []).nodes)
    assert r'\begin{cycle}' in html and 'Visible.' in html and r.unknown_envs['cycle'] == 1
    r.unknown_envs.clear()
    html = to_html(r.render_block(r"\begin{plain}Outer.\begin{plain}Inner.\end{plain}\end{plain}", []).nodes)
    assert 'Outer.' in html and 'Inner.' in html and not r.unknown_envs


def test_block_local_environment_redefinition_replaces_list_alias():
    r = renderer()
    html = to_html(r.render_block(
        r"\newenvironment{wrap}{\begin{enumerate}}{\end{enumerate}}"
        r"\begin{wrap}\item First.\end{wrap}"
        r"\renewenvironment{wrap}[1]{\textbf{#1}}{Done.}"
        r"\begin{wrap}{Title}Body.\end{wrap}", []).nodes)
    assert '<ol' in html and '<strong>Title</strong>' in html and 'Done.' in html
    assert 'wrap' not in r.env_aliases and not r.unknown_envs


@pytest.mark.parametrize('lang', ['zh', 'en'])
@pytest.mark.parametrize('combined', [False, True])
def test_supplement_uses_own_preamble_and_included_definitions(demo_cfg, lang, combined):
    ms = demo_cfg.papers[0].manuscript
    base = ms / 'zh' if lang == 'zh' else ms
    (base / 'main.tex').write_text(
        r"\documentclass{article}\newenvironment{claim}[1]{\textbf{Main #1}}{}" '\n'
        r"\begin{document}" '\n%%¶ main-p\n'
        r"\begin{claim}{Title}Main body.\end{claim}" '\n' r"\end{document}", encoding='utf-8')
    (base / 'local-envs.tex').write_text(
        r"\newenvironment{claim}[1]{\refstepcounter{claim}\textbf{Local~\theclaim\ (#1).}}{Tail.}"
        r"\newenvironment{steps}{\begin{enumerate}}{\end{enumerate}}", encoding='utf-8')
    (base / 'supplementary.tex').write_text(
        r"\documentclass{article}\newcounter{claim}\input{local-envs}" '\n'
        r"\begin{document}" '\n%%¶ supp-heading\n' r"\section{Supplement}" '\n%%¶ supp-a\n'
        r"\begin{claim}{Title}\label{local:a}First." '\n%%¶ supp-b\n'
        r"Second.\end{claim}" '\n%%¶ supp-c\n'
        r"\begin{claim}{Next}\label{local:b}Third.\end{claim}" '\n%%¶ supp-d\n'
        r"\begin{steps}\item One." '\n%%¶ supp-e\n' r"\item Two.\end{steps}" '\n'
        r"\end{document}", encoding='utf-8')
    doc = None if combined else demo_cfg.papers[0].doc('supp')
    env = lang_env(WorktreeProvider(ms), lang, combined, doc)
    rendered = render_language(env, AuxData(), {}, {}, NoFigures(), (AuxData(), {}) if combined else None)
    html = '\n'.join(item.html for item in rendered.items)
    assert html.count('<strong>Local\u00a01 (Title).</strong>') == 1
    assert '<strong>Local\u00a02 (Next).</strong>' in html
    assert html.count('Tail.') == 2 and 'Second.' in html
    assert '<ol class="list list-enumerate" start="2">' in html
    if combined:
        assert '<strong>Main Title</strong>' in html
        assert env.user_envs['claim'].begin == r'\textbf{Main #1}'
        assert rendered.supp_renderer.counters['section'] == 1
        assert rendered.renderer.counters['section'] == 0
    r = rendered.supp_renderer if combined else rendered.renderer
    assert r.source_labels['local:a'] == ('1', 'claim')
    assert r.source_labels['local:b'] == ('2', 'claim')
    assert not r.unknown_envs and not r.unknown


def test_ieee_proof_uses_preamble_name():
    r = user_renderer(r"\def\IEEEproofname{证明}")
    html = to_html(r.render_block(r"\begin{IEEEproof}Body.\end{IEEEproof}", []).nodes)
    assert '证明.' in html and 'Body.' in html and not r.unknown_envs


def test_preamble_redefinition_after_input_wins(demo_cfg):
    """导言区内的重定义按 input 的实际位置生效。"""
    ms = demo_cfg.papers[0].manuscript
    (ms / 'local-envs.tex').write_text(
        r'\newenvironment{wrap}[1]{\textbf{Old #1}}{}', encoding='utf-8')
    (ms / 'main.tex').write_text(
        r'\documentclass{article}\input{local-envs}' '\n'
        r'\renewenvironment{wrap}[1]{\textbf{New #1}}{}' '\n'
        r'\begin{document}' '\n%%¶ p-one\n'
        r'\begin{wrap}{Title}Body.\end{wrap}' '\n' r'\end{document}', encoding='utf-8')
    env = lang_env(WorktreeProvider(ms), 'en', False)
    rendered = render_language(env, AuxData(), {}, {}, NoFigures())
    assert '<strong>New Title</strong>' in '\n'.join(item.html for item in rendered.items)


def test_input_inside_environment_definition_stays_in_definition(demo_cfg):
    """定义体里的 input 不在读导言区时执行，也不切断定义。"""
    from marglot.ext.latex.structure import preamble_sources

    ms = demo_cfg.papers[0].manuscript
    text = r'\newenvironment{later}{\input{local-envs}}{}'
    sources = preamble_sources(WorktreeProvider(ms), 'en', text)
    assert parse_user_envs(''.join(src for _, src in sources))['later'].begin == r'\input{local-envs}'


def test_environment_boundaries_do_not_insert_paragraph_breaks():
    r = user_renderer(r"\newenvironment{claim}{\textbf{Claim.}\quad\ignorespaces}{}")
    html = to_html(r.render_block("\\begin{claim}\nBody.\n\\end{claim}", []).nodes)
    assert html.count('<p>') == 1 and '<strong>Claim.</strong>' in html and 'Body.' in html


def test_unsafe_list_wrapper_still_renders_as_list():
    """用了 @ 内部命令、不能安全展开的列表包装环境（如补充材料的 suppitems）：按包住的列表渲染，条目标号照常。"""
    r = user_renderer(r"\makeatletter\newenvironment{suppitems}{\@beginparpenalty=\@M\begin{list}{}"
                      r"{\setlength{\leftmargin}{2em}}}{\end{list}}\makeatother")
    html = to_html(r.render_block(r"\begin{suppitems}\item[$\bullet$] First.\item[(1)] Second.\end{suppitems}", []).nodes)
    assert html.count("<li") == 2 and '<span class="item-label">(1)</span>' in html
    assert "suppitems" not in html and not r.unknown_envs


def test_layout_only_macros_are_silent():
    r = renderer()
    html = to_html(r.render_block(r"Done.\IEEEQEDhere \begingroup x\endgroup \shortstack[c]{a\\b}", []).nodes)
    assert not r.unknown and "IEEEQEDhere" not in html and "a" in html and "b" in html
