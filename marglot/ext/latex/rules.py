"""渲染器不认识的宏与环境怎样显示（分三层，前者优先）：

1. 用户指定：论文 paper-review.toml 的 [render] 表，按名字（不带反斜杠，同时作用于同名的宏与环境）给出处理方式；
2. 自动归类：论文目录内被 \\documentclass / \\usepackage 引用、实际存在的 .cls/.sty（及它们读入的 .cfg 等）里的
   \\newcommand / \\newenvironment 定义，按定义体归类，不展开版式代码；
3. 兜底：渲染器只显示宏的文字参数、环境的内容，加一个可点的淡色标记（见 render.Parser.unknown）。

处理方式（Rule.kind）：
- wrap：透明包装，只显示内容（宏：全部参数的文字）；
- text：只留文字（宏：最后一个参数；环境：同 wrap）；
- drop：忽略（宏连同参数，环境连同内容）；
- box：带标签的框；
- heading：当作标题（环境：标题 + 透明包装；标题取配置、环境参数或定义里的标题命令）；
- expand：按给定 LaTeX 展开（只用于宏，可用 #1…#9）；
- meta：自动归类专用，只把参数存进内部宏的封面元数据（\\advisor 等），显示为一行键值。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .macros import Macro, UserEnv, parse_definitions, parse_user_envs
from .texutil import TexError, match_brace, read_arg, read_group, read_optional, uncomment

KINDS = ("wrap", "text", "drop", "box", "heading")
LEVELS = ("part", "chapter", "section", "subsection", "subsubsection")
LOAD = re.compile(
    r"\\(documentclass|LoadClass|usepackage|RequirePackage)\s*(?:\[([^\]]*)\])?\s*\{([^{}]+)\}"
    r"|\\(?:input|InputIfFileExists)\s*\{([^{}]+)\}"
)
HEAD_CMD = re.compile(r"\\(part|chapter|section|subsection|subsubsection)\*?\s*(?:\[[^\]]*\])?\s*(?=\{)")
# 只把参数存进内部宏（\@xxx）或置开关的定义体：封面元数据。
META_BODY = re.compile(
    r"(?:\s+|\\(?:re)?newcommand\*?\s*(?:\{\\@[A-Za-z@]+\}|\\@[A-Za-z@]+)\s*(?:\[\d\])?\s*\{#\d\}"
    r"|\\[gex]?def\s*\\@[A-Za-z@]+\s*\{#\d\}|\\[A-Za-z@]+(?:true|false)(?![A-Za-z@]))+"
)


@dataclass
class Rule:
    kind: str
    user: bool = False          # 来自 [render]：优先于内置渲染与导言区定义
    title: str | None = None    # heading：标题源码（可含 #1…，环境参数代入）；None 时取第一个参数或名字
    level: str | None = None    # heading 的层级（None：沿用类文件定义里的，否则 section）
    body: str = ""              # expand 的替换源码
    nargs: int | None = None    # 宏的参数个数（含可选参数）；None 为未知，按紧随的参数组读取
    default: str | None = None  # 第一个参数可选时的默认值
    signature: str | None = None  # 环境的参数签名（o/m），None 时按通用规则
    tails: dict[int, str] = field(default_factory=dict)  # heading 环境：标题外的参数号 → 标签（结束代码里的 \item[标签]）


@dataclass
class RenderRules:
    macros: dict[str, Rule] = field(default_factory=dict)
    envs: dict[str, Rule] = field(default_factory=dict)
    internal: dict[str, str] = field(default_factory=dict)       # 类文件里内部宏（\@xxx）的定义体，解析标题用
    class_macros: dict[str, Macro] = field(default_factory=dict)  # 类文件里的全部宏定义（内置命令按它读多出的参数）
    class_envs: dict[str, UserEnv] = field(default_factory=dict)  # 类文件里的全部环境定义（参数签名）
    chapter_format: str | None = None  # 章号显示格式，{n} 为数字、{cn} 为中文数字（如 第{cn}章）

    def resolve(self, text: str) -> str:
        """把标题里的 \\@xxx 换成类文件里的定义（几层嵌套为止）。"""
        for _ in range(4):
            new = re.sub(r"\\(@[A-Za-z@]+)", lambda m: self.internal.get(m[1], m[0]), text)
            if new == text:
                break
            text = new
        return text

    def merged(self, user: RenderRules) -> RenderRules:
        """自动归类加上用户指定（用户优先；用户环境沿用类文件里的参数签名）。"""
        envs = dict(self.envs)
        for name, rule in user.envs.items():
            fields = dict(rule.__dict__)
            known = self.class_envs.get(name)
            if known is not None:
                fields.update(signature=known.signature, default=known.default)
            auto = self.envs.get(name)
            if rule.kind == "heading" and auto is not None and auto.kind == "heading":
                fields.update(title=auto.title if rule.title is None else rule.title, level=rule.level or auto.level,
                              tails=auto.tails)
            envs[name] = Rule(**fields)
        macros = dict(self.macros)
        for name, rule in user.macros.items():
            known = self.class_macros.get(name)
            if known is not None and rule.kind != "expand":
                rule = Rule(**{**rule.__dict__, "nargs": known.nargs, "default": known.default})
            macros[name] = rule
        return RenderRules(macros, envs, self.internal, self.class_macros, self.class_envs,
                           user.chapter_format or self.chapter_format)


def user_rules(table: dict) -> RenderRules:
    """paper-review.toml 的 [render] 表 → 用户规则。

    wrap / text / drop / box / heading 为名字数组；heading 也可是表（名字 → 标题字符串，或 {title, level}）；
    expand 为表（名字 → 替换源码）。"""
    rules = RenderRules()

    def put(name: str, rule: Rule, macro: bool = True) -> None:
        name = str(name).lstrip("\\")
        rules.envs[name] = rule
        if macro:
            rules.macros[name] = rule

    for kind in KINDS:
        value = table.get(kind)
        if isinstance(value, list):
            for name in value:
                put(name, Rule(kind, user=True))
        elif kind == "heading" and isinstance(value, dict):
            for name, spec in value.items():
                spec = {"title": spec} if isinstance(spec, str) else dict(spec)
                level = spec.get("level")
                put(name, Rule("heading", user=True, title=spec.get("title") or None,
                               level=level if level in LEVELS else None))
    for name, body in (table.get("expand") or {}).items():
        nargs = max((int(m) for m in re.findall(r"#([1-9])", str(body))), default=0)
        rules.macros[str(name).lstrip("\\")] = Rule("expand", user=True, body=str(body), nargs=nargs)
    if isinstance(table.get("chapter_format"), str):
        rules.chapter_format = table["chapter_format"]
    return rules


# ---------------------------------------------------------------------------
# 自动归类：论文目录内的 .cls / .sty
# ---------------------------------------------------------------------------


def class_sources(provider, preamble: str, lang_root: str = "") -> list[tuple[str, str, list[str]]]:
    r"""导言区引用、在稿件目录里实际存在的类与宏包文件（递归它们读入的本地文件），
    返回 [(相对路径, 文本, 选项)]；选项为加载它时给的选项加上 \documentclass 的全局选项。"""
    found: list[tuple[str, str, list[str]]] = []
    seen: set[str] = set()
    m = re.search(r"\\documentclass\s*\[([^\]]*)\]", uncomment(preamble))
    global_options = split_options(m[1]) if m else []

    def locate(name: str, ext: str) -> str | None:
        name = name.strip()
        candidates = [name] if not ext or name.endswith(ext) else [name + ext]
        for root in dict.fromkeys([lang_root, ""]):
            for candidate in candidates:
                rel = f"{root}/{candidate}" if root else candidate
                if ".." not in rel.split("/") and provider.exists(rel):
                    return rel
        return None

    def visit(text: str, depth: int) -> None:
        for m in LOAD.finditer(uncomment(text)):
            options = list(dict.fromkeys(split_options(m[2] or "") + global_options))
            if m[1]:
                ext = ".cls" if m[1] in ("documentclass", "LoadClass") else ".sty"
                targets = [locate(n, ext) for n in m[3].split(",") if n.strip()]
            else:
                targets = [locate(m[4], "") or locate(m[4], ".tex")]
            for rel in targets:
                if rel is None or rel in seen or depth > 4 or not rel.endswith((".cls", ".sty", ".cfg", ".tex", ".def")):
                    continue
                seen.add(rel)
                body = provider.read(rel)
                found.append((rel, body, options))
                visit(body, depth + 1)

    visit(preamble, 0)
    return found


def split_options(text: str) -> list[str]:
    return [o.strip() for o in text.split(",") if o.strip()]


# ---------------------------------------------------------------------------
# 条件分支：按 \documentclass 的实际选项取分支
# ---------------------------------------------------------------------------

# 带花括号参数、不配 \fi 的条件宏（etoolbox、ifthen 等），不当作 TeX 条件。
BRACE_IFS = {"ifthenelse", "ifdefstring", "ifstrequal", "ifdef", "ifundef", "ifdefempty", "ifdefvoid", "ifbool",
             "iftoggle", "ifboolexpr", "ifstrempty", "ifblank", "ifcsdef", "ifcsundef", "ifcsstring", "ifcsvoid",
             "ifdefmacro", "ifnumcomp", "ifnumequal", "ifdimcomp", "ifnumodd", "iflanguage", "ifpatchable"}
COND = re.compile(r"\\(newif\s*\\if[A-Za-z@]+|if[A-Za-z@]*|else|fi)(?![A-Za-z@])")
TOKEN = re.compile(r"\\([A-Za-z@]+)|\\.|[{}]")
VALUE_DEF = re.compile(r"\\(?:[gex]?def\s*\\([A-Za-z@]+)|(?:re)?newcommand\*?\s*\{?\\([A-Za-z@]+)\}?)\s*\{([^{}]*)\}")


def option_state(sources: list[tuple[str, str, list[str]]]) -> tuple[dict[str, bool], dict[str, str]]:
    """各文件顶层（花括号外，宏体里的不算）的开关与简单定义：\\newif\\ifX 的初值、\\Xtrue / \\Xfalse、\\def\\X{值}，
    以及按实际选项执行的 \\DeclareOption 代码（在 \\ProcessOptions 处按声明顺序；没有 \\ProcessOptions 时在文件末尾）。
    返回 (开关 → 真假, 宏 → 不带参数的定义体)。"""
    flags: dict[str, bool] = {}
    values: dict[str, str] = {}

    def setter(word: str) -> None:
        for suffix, value in (("true", True), ("false", False)):
            if word.endswith(suffix) and word[: -len(suffix)] in flags:
                flags[word[: -len(suffix)]] = value

    def run(code: str) -> None:
        for m in TOKEN.finditer(code):
            setter(m[1] or "")
        for m in VALUE_DEF.finditer(code):
            values[m[1] or m[2]] = m[3]

    for _, text, options in sources:
        text = uncomment(text)
        declared: dict[str, str] = {}
        processed = False
        depth = 0
        i = 0
        while (m := TOKEN.search(text, i)) is not None:
            i = m.end()
            if m[0] == "{":
                depth += 1
            elif m[0] == "}":
                depth = max(depth - 1, 0)
            elif depth or not m[1]:
                continue
            elif m[1] == "newif" and (n := re.match(r"\s*\\if([A-Za-z@]+)", text[i:])):
                flags[n[1]] = False
                i += n.end()
            elif m[1] == "DeclareOption" and not text.startswith("*", i):
                name, j = read_group(text, i)
                code, j = read_group(text, j)
                if name is not None and code is not None:
                    declared[name.strip()] = code
                    i = j
            elif m[1] in ("ProcessOptions", "ExecuteOptions"):
                chosen = options
                if m[1] == "ExecuteOptions":
                    arg, i = read_group(text, i)
                    chosen = split_options(arg or "")
                processed = processed or m[1] == "ProcessOptions"
                for name, code in declared.items():
                    if name in chosen:
                        run(code)
            elif (d := VALUE_DEF.match(text, m.start())) is not None:
                values[d[1] or d[2]] = d[3]
                i = d.end()
            else:
                setter(m[1])
        if not processed:
            for name, code in declared.items():
                if name in options:
                    run(code)
    return flags, values


def resolve_conditionals(text: str, flags: dict[str, bool], values: dict[str, str]) -> str:
    """把已知开关的 \\ifX…\\else…\\fi 换成实际取的分支（\\iftrue / \\iffalse 同样）；\\ifdefstring{\\X}{串}{真}{假}
    在 \\X 的值已知时同样取分支；未知条件原样保留。去掉的部分只留换行（行号不变）。"""
    while True:
        stack: list[list] = []
        for m in COND.finditer(text):
            word = m[1]
            if word.startswith("newif") or word in BRACE_IFS:
                continue
            if word.startswith("if"):
                stack.append([word[2:], m, None])
                continue
            if not stack:
                return text  # 不配对：不动
            if word == "else":
                stack[-1][2] = stack[-1][2] or m
                continue
            name, head, other = stack.pop()
            value = {"true": True, "false": False}.get(name, flags.get(name))
            if value is None:
                continue
            if other is None:
                keep = text[head.end() : m.start()] if value else ""
            else:
                keep = text[head.end() : other.start()] if value else text[other.end() : m.start()]
            lost = text.count("\n", head.start(), m.end()) - keep.count("\n")
            text = text[: head.start()] + keep + "\n" * lost + text[m.end() :]
            break
        else:
            break
    out: list[str] = []
    pos = 0
    for m in re.finditer(r"\\ifdefstring(?![A-Za-z@])", text):
        if m.start() < pos:
            continue
        try:
            args, end = [], m.end()
            for _ in range(4):
                arg, end = read_arg(text, end)
                args.append(arg)
        except TexError:
            continue
        name = args[0].strip().lstrip("\\")
        if name not in values:
            continue
        keep = args[2] if values[name].strip() == args[1].strip() else args[3]
        out.append(text[pos : m.start()] + keep + "\n" * (text.count("\n", m.start(), end) - keep.count("\n")))
        pos = end
    return "".join(out) + text[pos:]


# ---------------------------------------------------------------------------
# 章号格式：\chaptername 里含章号的定义（\CJKnumber{\thechapter} 等）、ctex 的 name/number 设置
# ---------------------------------------------------------------------------

CN_NUMBER = re.compile(r"\\(?:CJKnumber|zhnumber|zhnum|chinese|Chinese)\s*\{\s*(?:\\thechapter|\\arabic\s*\{chapter\}|chapter)\s*\}")
ARABIC_NUMBER = re.compile(r"\\thechapter(?![A-Za-z@])|\\arabic\s*\{chapter\}")
CN_DIGITS = "零一二三四五六七八九"


def number_format(text: str) -> str | None:
    """含章号的源码 → 显示格式（{n} 数字、{cn} 中文数字）；还有别的命令时为 None。"""
    text = ARABIC_NUMBER.sub("{n}", CN_NUMBER.sub("{cn}", text))
    text = re.sub(r"\\(?:quad|qquad|space|enspace)(?![A-Za-z@])\s*|\\[ ,;]|~", " ", text).strip()
    if "{n}" not in text and "{cn}" not in text:
        return None
    return None if re.search(r"\\|[{}]", text.replace("{n}", "").replace("{cn}", "")) else text


def ctex_chapter_format(texts: list[str], ctex_class: bool) -> str | None:
    """\\CTEXsetup[name={第,章},number={\\chinese{chapter}}]{chapter} / \\ctexset{chapter={name=…,number=…}}；
    ctexbook / ctexrep 未设置时默认 第{cn}章。"""
    name, number = ("第,章", r"\chinese{chapter}") if ctex_class else (None, None)
    for text in texts:
        text = uncomment(text)
        for m in re.finditer(r"\\CTEXsetup\s*\[|\\ctexset\s*\{", text):
            try:
                if m[0].endswith("["):
                    body, end = read_optional(text, m.end() - 1)
                    target, _ = read_group(text, end)
                    if (target or "").strip() != "chapter":
                        continue
                else:
                    outer = text[m.end() : match_brace(text, m.end() - 1) - 1]
                    c = re.search(r"(?<![A-Za-z])chapter\s*=\s*\{", outer)
                    if c is None:
                        continue
                    body = outer[c.end() : match_brace(outer, c.end() - 1) - 1]
            except TexError:
                continue
            for key in ("name", "number"):
                k = re.search(rf"(?<![A-Za-z]){key}\s*=\s*", body or "")
                if k is None:
                    continue
                if body.startswith("{", k.end()):
                    value = body[k.end() + 1 : match_brace(body, k.end()) - 1]
                else:
                    value = re.match(r"[^,]*", body[k.end() :])[0]
                if key == "name":
                    name = value
                else:
                    number = value
    if name is None:
        return None
    before, _, after = name.partition(",")
    return number_format(before.strip() + (number or r"\thechapter") + after.strip())


def chinese_number(n: int) -> str:
    if n < 10:
        return CN_DIGITS[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return ("" if tens == 1 else CN_DIGITS[tens]) + "十" + (CN_DIGITS[ones] if ones else "")
    return str(n)


def class_rules(sources: list[tuple[str, str, list[str]]], known_envs: set[str], preamble: str = "") -> RenderRules:
    """按定义体归类类文件里的宏与环境（内置环境与导言区已定义的不在此列，由调用方给 known_envs）。

    先按 \\documentclass 的实际选项取条件分支（见 option_state、resolve_conditionals）。宏只记定义（渲染器遇到
    不认识的宏时再按 macro_kind 归类）；环境在这里归类：定义体里有 \\chapter* 等标题命令的当作该级标题（未知条件里
    有两个时取最后一个），开始与结束代码里没有别的环境的当作透明包装，其余不归类（交给兜底）。
    章号格式取导言区或类文件里含章号的 \\chaptername，其次 ctex 的设置。"""
    flags, values = option_state(sources)
    texts = [resolve_conditionals(uncomment(text), flags, values) for _, text, _ in sources]
    macros: dict[str, Macro] = {}
    envs: dict[str, UserEnv] = {}
    for (rel, _, _), text in zip(sources, texts):
        for macro in parse_definitions(text, rel):
            macros[macro.name] = macro
        envs.update(parse_user_envs(text))
    rules = RenderRules(class_macros=macros, class_envs=envs)
    rules.internal = {name: m.body.strip() for name, m in macros.items() if name.startswith("@") and m.nargs == 0}
    for name, env in envs.items():
        if name in known_envs:
            continue
        heads = list(HEAD_CMD.finditer(env.begin))
        if heads:
            head = heads[-1]
            try:
                end = match_brace(env.begin, head.end())
            except TexError:
                continue
            rules.envs[name] = Rule("heading", title=env.begin[head.end() + 1 : end - 1].strip(), level=head[1],
                                    signature=env.signature, default=env.default, tails=tail_labels(env))
        elif not re.search(r"\\(?:begin|end)\s*\{", env.begin + env.end):
            rules.envs[name] = Rule("wrap", signature=env.signature)
    own = {m.name: m for m in parse_definitions(preamble, "preamble")}.get("chaptername") or macros.get("chaptername")
    ctex = re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{\s*ctex(?:book|rep)\s*\}", uncomment(preamble))
    rules.chapter_format = (number_format(own.body) if own else None) or ctex_chapter_format(
        [*texts, preamble], ctex is not None)
    return rules


def tail_labels(env: UserEnv) -> dict[int, str]:
    """标题环境的参数在结束代码里以 \\item[标签] \\@内部宏 显示的（开始代码里 \\newcommand{\\@内部宏}{#n}），
    返回 参数号 → 标签（如 englishabstract 的关键词：{1: "Keywords"}）。"""
    stored = {m[1]: int(m[2]) for m in re.finditer(
        r"\\(?:(?:re)?newcommand\*?\s*\{?|[gex]?def\s*)\\(@?[A-Za-z@]+)\}?\s*\{\s*#([1-9])\s*\}", env.begin)}
    labels: dict[int, str] = {}
    for m in re.finditer(r"\\item\s*\[([^\]]*)\]\s*\\(@?[A-Za-z@]+)", env.end):
        if m[2] in stored:
            labels[stored[m[2]]] = m[1].strip().rstrip("：:")
    return labels


def macro_kind(macro: Macro, known) -> str:
    """类文件里的宏归哪一类：meta（封面元数据）、expand（定义体只用渲染器认识的命令，照常展开）、
    drop（不带参数的版式命令）、text（其余带参数的：只显示文字）。known(name) 判断渲染器是否认识某命令。"""
    body = macro.body
    if macro.nargs and META_BODY.fullmatch(body):
        return "meta"
    commands = re.findall(r"\\([A-Za-z@]+|.)", body)
    if macro.safe and all(known(name) for name in commands):
        return "expand"
    return "text" if macro.nargs else "drop"


def heading_source(rule: Rule, args: list[str | None], name: str, rules: RenderRules) -> str:
    """环境（或宏）当作标题时的标题源码：\\<层级>*{标题}。"""
    values = [rule.default if value is None else value for value in args]
    if rule.title is not None:
        title = re.sub(r"#([1-9])", lambda m: (values[int(m[1]) - 1] or "") if int(m[1]) <= len(values) else "",
                       rule.title)
    else:
        title = next((v for v in values if v), name)
    return f"\\{rule.level or 'section'}*{{{rules.resolve(title)}}}"


TAIL = "@prtail"  # 标题环境标题外的参数：在环境末尾显示（\@prtail{标签}{文字}，渲染器专用）


def tail_source(rule: Rule, args: list[str | None]) -> str:
    """当作标题的环境里标题没用到的必选参数（及结束代码给了标签的参数），在环境结束处显示的源码。"""
    values = [rule.default if value is None else value for value in args]
    if rule.title is not None:
        used = {int(n) for n in re.findall(r"#([1-9])", rule.title)}
    else:
        used = {next((n for n, v in enumerate(values, 1) if v), 0)}
    signature = rule.signature or ""
    out = []
    for n, value in enumerate(values, 1):
        mandatory = n <= len(signature) and signature[n - 1] == "m"
        if n in used or not (value or "").strip() or not (mandatory or n in rule.tails):
            continue
        out.append(f"\\{TAIL}{{{rule.tails.get(n, '')}}}{{{' '.join(value.split())}}}")
    return "".join(out)


def read_macro_args(src: str, i: int, rule: Rule) -> tuple[list[str | None], int]:
    """读宏的参数：参数个数已知时按定义读（第一个可选），未知时读紧随的至多三组 [..] / {..}。"""
    args: list[str | None] = []
    if rule.nargs is not None:
        count = rule.nargs
        if rule.default is not None:
            value, i = read_optional(src, i)
            args.append(value)
            count -= 1
        for _ in range(count):
            value, i = read_arg(src, i)
            args.append(value)
        return args, i
    for _ in range(3):
        j = i
        while j < len(src) and src[j] in " \t":
            j += 1
        if src.startswith("[", j):
            value, end = read_optional(src, j)
        elif src.startswith("{", j):
            value, end = read_group(src, j)
        else:
            break
        if value is None:
            break
        args.append(value)
        i = end
    return args, i
