from __future__ import annotations

import ast
import bisect
import re
from dataclasses import dataclass

import design_lexer
from design_limits import Limits, Problem

SFC_LANGS = {".vue", ".svelte"}
NO_SEMICOLON_LANGS = {".go", ".swift", ".kt", ".scala"}
MAX_NAME_PARTS = 3
BRACE_LANGS = {".vue", ".svelte", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rs", ".java", ".kt", ".swift",
               ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".cs", ".scala", ".dart", ".php"}
TYPE_NAME = re.compile(r"\b(?:class|interface|struct|enum|impl|trait|object|record)\s+([\w$]+)")
TYPE_POSITION = re.compile(r"(?:[:<|&,=]|\bextends)\s*$")
FIRST_ARG = re.compile(r"\s*(['\"])([^'\"\x00-\x1f\x7f]{0,40})\1")
SCALA_DEF = re.compile(r"\bdef\s+[\w$]+")
OPENERS, CLOSERS = "([{<", ")]}>"
PY_BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.match_case)
PY_BLOCKS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.Match)
PY_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
NOT_PARAMS = {"self", "cls", "&self", "&mut self", "mut self", "this"}
TOKEN = re.compile(r"[A-Za-z_$][\w$]*|&&|\|\||\?\?|(?<=\s)\?(?=\s)|.|\n", re.S)
DECISIONS = {"if", "for", "while", "case", "catch", "&&", "||", "??", "?"}
CONTROL = re.compile(r"^\s*(?:else|if|for|while|switch|catch|with|when|match|loop|do|try|finally|select|unsafe)\b")
TYPE_DECL = re.compile(r"^\s*(?:(?:export|public|private|protected|internal|abstract|data|sealed|final|static|default|declare|unsafe|pub(?:\([^()]*\))?)\s+)*(?:class|interface|struct|enum|impl|trait|namespace|object|record|module)\b")
KEYWORD_FN = re.compile(r"\b(?:function\b\s*\*?\s*([\w$]*)|func\b\s*(?:\([^()]*\)\s*)?([\w$]*)|(?:fn|fun|def)\s+(?:<[^()]*?>\s*)?([\w$]+))\s*(?:<[^()]*?>|\[[^()]*?\])?\s*\(")
METHOD = re.compile(r"(?:^|[^\w$.])([\w$]+)\s*(?:<[^()]*>)?\s*\($")
ARROW_NAME = re.compile(r"(?<![\w$])([\w$]+)\s*(?::\s*[^=()]+)?\s*(?:=(?![=>])|:)\s*(?:async\b\s*)?(?:\(|[\w$]+\s*=>|function\b)")
SUFFIX = re.compile(r"^[\w$<>\[\]{},.?&*|:;\-\s]*$")
SEG_LIMIT = 400


@dataclass(frozen=True)
class Function:
    name: str
    line: int
    lines: int
    complexity: int
    params: int
    nesting: int


def _own_nodes(node: ast.AST):
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        yield child
        if not isinstance(child, PY_SCOPES):
            stack.extend(ast.iter_child_nodes(child))


def _py_complexity(node: ast.AST) -> int:
    total = 1
    for child in _own_nodes(node):
        if isinstance(child, PY_BRANCHES):
            total += 1
        elif isinstance(child, ast.BoolOp):
            total += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            total += 1 + len(child.ifs)
    return total


def _inner_bodies(stmt: ast.stmt) -> list[list[ast.stmt]]:
    bodies = [getattr(stmt, "body", []), getattr(stmt, "finalbody", [])]
    return bodies + [h.body for h in getattr(stmt, "handlers", [])] + [c.body for c in getattr(stmt, "cases", [])]


def _is_elif(stmt: ast.stmt) -> bool:
    orelse = getattr(stmt, "orelse", [])
    return isinstance(stmt, ast.If) and len(orelse) == 1 and isinstance(orelse[0], ast.If)


def _py_nesting(statements: list[ast.stmt], depth: int = 0) -> int:
    deepest = depth
    for stmt in statements:
        if not isinstance(stmt, PY_BLOCKS):
            continue
        inner = [_py_nesting(body, depth + 1) for body in _inner_bodies(stmt)]
        orelse = _py_nesting(getattr(stmt, "orelse", []), depth if _is_elif(stmt) else depth + 1)
        deepest = max(deepest, depth + 1, orelse, *inner)
    return deepest


def _py_params(args: ast.arguments) -> int:
    names = [a.arg for a in args.posonlyargs + args.args]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    return len(names) + len(args.kwonlyargs) + (args.vararg is not None) + (args.kwarg is not None)


def python_functions(source: str) -> list[Function]:
    found: list[Function] = []
    stack: list[tuple[ast.AST, str]] = [(ast.parse(source), "")]
    while stack:
        node, prefix = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                found.append(Function(name, child.lineno, child.end_lineno - child.lineno + 1, _py_complexity(child),
                                      _py_params(child.args), _py_nesting(child.body)))
                stack.append((child, name + "."))
            elif isinstance(child, ast.ClassDef):
                stack.append((child, prefix + child.name + "."))
            elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                stack.append((child, prefix))
    return sorted(found, key=lambda f: (f.line, f.name))


def strip_code(source: str, suffix: str) -> str:
    return design_lexer.lex(source, suffix).text


def _group(text: str, open_at: int) -> str:
    depth = 0
    for j in range(open_at, len(text)):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                return text[open_at + 1:j]
    return text[open_at + 1:]


def _group_before(text: str) -> tuple[str, int] | None:
    close = text.rfind(")")
    if close < 0:
        return None
    depth = 0
    for j in range(close, -1, -1):
        if text[j] == ")":
            depth += 1
        elif text[j] == "(":
            depth -= 1
            if depth == 0:
                return text[j + 1:close], j
    return None


def _split_top(text: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        depth += (ch in OPENERS) - (ch in CLOSERS and depth > 0)
        if ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return parts + [text[start:]]


def count_params(text: str) -> int:
    names = (p.strip() for p in _split_top(text))
    return sum(1 for p in names if p and p not in NOT_PARAMS and not p.startswith("this:"))


def _arrow_header(text: str) -> tuple[str, int] | None:
    if not text.endswith("=>"):
        return None
    body = text[:-2].rstrip()
    group = _group_before(body)
    simple = group is None or not SUFFIX.match(body[body.rfind(")") + 1:])
    name = ARROW_NAME.search(text)
    return (name.group(1) if name else "", 1 if simple else count_params(group[0]))


def _keyword_header(text: str) -> tuple[str, int] | None:
    keyword = KEYWORD_FN.search(text)
    if not keyword:
        return None
    name = next((g for g in keyword.groups() if g), "")
    if not name:
        alias = ARROW_NAME.search(text[:keyword.start()] + "function(")
        name = alias.group(1) if alias else ""
    return (name, count_params(_group(text, keyword.end() - 1)))


def _method_header(text: str) -> tuple[str, int] | None:
    if CONTROL.match(text) or TYPE_DECL.match(text):
        return None
    group = _group_before(text)
    if not group or not SUFFIX.match(text[text.rfind(")") + 1:]):
        return None
    method = METHOD.search(text[:group[1] + 1])
    if not method or CONTROL.match(method.group(1)) or text[:method.start(1)].rstrip().endswith("new"):
        return None
    return (method.group(1), count_params(group[0]))


def header(seg: str) -> tuple[str, int] | None:
    text = " ".join(seg[-SEG_LIMIT:].split())
    for read in (_arrow_header, _keyword_header, _method_header):
        found = read(text)
        if found is not None:
            return found
    return None


@dataclass
class _Frame:
    kind: str
    saved: list
    saved_parens: list
    inline: bool
    name: str = ""
    line: int = 0
    params: int = 0
    decisions: int = 0
    depth: int = 0
    deepest: int = 0
    fn: "_Frame | None" = None
    owner: str = ""


class _Scanner:
    def __init__(self, source: str, text: str, suffix: str) -> None:
        self.source = source
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.go = suffix == ".go"
        self.newline_ends = suffix in NO_SEMICOLON_LANGS
        self.found: list[Function] = []
        self.stack: list[_Frame] = []
        self.buf: list[str] = []
        self.parens: list[tuple[int, int]] = []
        self.anonymous: dict[str, int] = {}
        self.unbalanced = False

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)

    def innermost(self) -> _Frame | None:
        return self.stack[-1].fn if self.stack else None

    def feed(self, word: str, offset: int) -> None:
        fn = self.innermost()
        if fn and word in DECISIONS:
            fn.decisions += 1
        if word == "{":
            self.open(offset)
        elif word == "}":
            self.close(offset)
        elif self.ends_statement(word):
            self.buf = []
        else:
            self.track(word, offset)

    def ends_statement(self, word: str) -> bool:
        ender = word == ";" or (word == "\n" and self.newline_ends)
        return ender and not self.parens and not self.go_header()

    def go_header(self) -> bool:
        head = next((t for t in self.buf if not t.isspace()), "")
        return self.go and CONTROL.match(head) is not None

    def track(self, word: str, offset: int) -> None:
        if word == "(":
            self.parens.append((len(self.buf), offset))
        elif word == ")" and self.parens:
            self.parens.pop()
        self.buf.append(word)

    def open(self, offset: int) -> None:
        start = self.parens[-1][0] + 1 if self.parens else 0
        seg = "".join(self.buf[max(start, len(self.buf) - SEG_LIMIT):])
        frame = self.frame_for(seg, offset)
        parent = self.stack[-1] if self.stack else None
        frame.fn = frame if frame.kind == "fn" else (parent.fn if parent else None)
        frame.owner = frame.name or (parent.owner if parent else "")
        self.stack.append(frame)
        self.buf, self.parens = [], []

    def frame_for(self, seg: str, offset: int) -> _Frame:
        saved = (self.buf, self.parens, bool(self.parens))
        tail = seg[-SEG_LIMIT:]
        if TYPE_POSITION.search(tail) and not (tail.rstrip().endswith("=") and SCALA_DEF.search(tail)):
            return _Frame("block", self.buf, self.parens, True)
        found = header(seg)
        if found is not None:
            return _Frame("fn", *saved, name=self.name(found[0]), line=self.line(offset), params=found[1])
        if not CONTROL.match(seg):
            type_name = TYPE_NAME.search(seg) if TYPE_DECL.match(" ".join(seg.split())) else None
            return _Frame("block", *saved, name=self.qualify(type_name.group(1)) if type_name else "")
        self.deepen(1)
        return _Frame("control", *saved)

    def owner(self) -> str:
        return self.stack[-1].owner if self.stack else ""

    def qualify(self, name: str) -> str:
        owner = self.owner()
        if not owner:
            return name
        return ".".join(owner.split(".")[-(MAX_NAME_PARTS - 1):] + [name])

    def name(self, raw: str) -> str:
        if raw:
            return self.qualify(raw)
        call = self.call_site()
        if call:
            return self.qualify(call)
        owner = self.owner()
        self.anonymous[owner] = self.anonymous.get(owner, 0) + 1
        return self.qualify(f"<anonymous#{self.anonymous[owner]}>")

    def call_site(self) -> str:
        if not self.parens:
            return ""
        at, offset = self.parens[-1]
        callee = next((t for t in reversed(self.buf[:at]) if not t.isspace()), "")
        if not re.fullmatch(r"[A-Za-z_$][\w$]*", callee):
            return ""
        slot = 1 + sum(1 for t in self._top_level(self.buf[at + 1:]) if t == ",")
        literal = FIRST_ARG.match(self.source, offset + 1)
        label = f"{callee}({literal.group(1)}{literal.group(2)}{literal.group(1)})" if literal else callee
        return f"{label}#arg{slot}"

    @staticmethod
    def _top_level(tokens: list[str]):
        depth = 0
        for t in tokens:
            depth += (t in "([") - (t in ")]")
            if depth == 0:
                yield t

    def deepen(self, step: int) -> None:
        fn = self.innermost()
        if fn:
            fn.depth += step
            fn.deepest = max(fn.deepest, fn.depth)

    def close(self, offset: int) -> None:
        if not self.stack:
            self.unbalanced = True
            self.buf = []
            return
        frame = self.stack.pop()
        if frame.kind == "fn":
            lines = self.line(offset) - frame.line + 1
            self.found.append(Function(frame.name, frame.line, lines, 1 + frame.decisions, frame.params, frame.deepest))
        elif frame.kind == "control":
            self.deepen(-1)
        self.buf, self.parens = (frame.saved + ["{}"], frame.saved_parens) if frame.inline else ([], [])


def brace_functions(source: str, suffix: str) -> list[Function]:
    text = strip_code(source, suffix)
    scanner = _Scanner(source, text, suffix)
    for token in TOKEN.finditer(text):
        scanner.feed(token.group(0), token.start())
    if scanner.unbalanced or scanner.stack:
        raise ValueError("braces do not balance once strings, comments and regexes are set aside")
    return sorted(scanner.found, key=lambda f: (f.line, f.name))


def _problems(rel: str, functions: list[Function], limits: Limits) -> list[Problem]:
    problems = []
    for f in functions:
        checks = (
            ("function-lines", f.lines, limits.function_lines, f"{f.name} has {f.lines} lines, limit {limits.function_lines}. Split it into smaller functions that each do one step."),
            ("complexity", f.complexity, limits.complexity, f"{f.name} has complexity {f.complexity}, limit {limits.complexity}. Pull branches into named functions or a lookup table."),
            ("params", f.params, limits.params, f"{f.name} has {f.params} parameters, limit {limits.params}. Group related ones into one typed object."),
            ("nesting", f.nesting, limits.nesting, f"{f.name} nests {f.nesting} blocks deep, limit {limits.nesting}. Return early or extract the inner block."),
        )
        problems += [Problem(check, rel, f.line, f.name, value, limit, message) for check, value, limit, message in checks if value > limit]
    return problems


def numbered(functions: list[Function]) -> list[Function]:
    seen: dict[str, int] = {}
    out = []
    for f in functions:
        seen[f.name] = seen.get(f.name, 0) + 1
        out.append(f if seen[f.name] == 1 else Function(f"{f.name}#{seen[f.name]}", f.line, f.lines, f.complexity, f.params, f.nesting))
    return out


def _measure(source: str, suffix: str) -> list[Function]:
    if suffix in SFC_LANGS:
        source, suffix = design_lexer.script_view(source)
    if suffix == ".py":
        return python_functions(source)
    return brace_functions(source, suffix) if suffix in BRACE_LANGS else []


def function_problems(rel: str, source: str, limits: Limits) -> list[Problem]:
    suffix = rel[rel.rfind("."):] if "." in rel else ""
    try:
        functions = _measure(source, suffix)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as err:
        line = getattr(err, "lineno", 1) or 1
        reason = str(err) if isinstance(err, ValueError) and not isinstance(err, SyntaxError) else err.__class__.__name__
        return [Problem("parse", rel, line, "parse", 1, 0, f"cannot be measured ({reason}). Simplify it, or a human adds it to exclude.")]
    return _problems(rel, numbered(functions), limits)
