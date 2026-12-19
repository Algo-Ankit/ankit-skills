from __future__ import annotations

import ast
import bisect
import fnmatch
import posixpath
import re
from dataclasses import dataclass

import design_lexer
from design_limits import Problem

JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
IMPORT_WORD = re.compile(r"\b(import|export|require)\b")
IMPORT_FORMS = {
    "import": re.compile(r"^(?:\s*\(\s*|[\s\w$,{}*]*\bfrom\s*|\s*)$"),
    "export": re.compile(r"^[\s\w$,{}*]*\bfrom\s*$"),
    "require": re.compile(r"^\s*\(\s*$"),
}
TYPE_ONLY = re.compile(r"^\s*type\s+(?:\{|\*|[\w$]+\s*(?:,|\bfrom\b))")
MAX_IMPORT_SPAN = 20000
JS_SOURCE_FOR = {".js": (".ts", ".tsx", ".js", ".jsx"), ".jsx": (".tsx", ".jsx"), ".mjs": (".mts", ".mjs"), ".cjs": (".cts", ".cjs")}
SOURCE_ROOTS = ("", "src", "lib")
GO_SINGLE = re.compile(r'^[ \t]*import[ \t]+(?:[\w.]+[ \t]+)?"([^"\n]+)"', re.M)
GO_BLOCK = re.compile(r"^[ \t]*import[ \t]*\(([^)]{0,20000})\)", re.M)
GO_SPEC = re.compile(r'"([^"\n]+)"')


@dataclass(frozen=True)
class Boundary:
    source: str
    target: str
    message: str


@dataclass(frozen=True)
class Edge:
    line: int
    spec: str
    target: str
    type_only: bool = False


def parse_rules(text: str) -> list[Boundary]:
    rules = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 3 or not all(p.strip() for p in parts):
            raise ValueError(f".agent/boundaries:{number}: expected 3 tab-separated fields (from glob, forbidden import glob, message)")
        rules.append(Boundary(parts[0].strip(), parts[1].strip(), parts[2].strip()))
    return rules


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _import_specs(node: ast.Import, package: str) -> list[tuple[int, str, list[str]]]:
    specs = []
    for alias in node.names:
        stem = alias.name.replace(".", "/")
        specs.append((node.lineno, alias.name, [stem, posixpath.join(package, stem)]))
    return specs


def _from_spec(node: ast.ImportFrom, package: str) -> tuple[int, str, list[str]]:
    base = package
    for _ in range(max(node.level - 1, 0)):
        base = posixpath.dirname(base)
    module = (node.module or "").replace(".", "/")
    roots = [posixpath.join(base, module)] if node.level else [module, posixpath.join(package, module)]
    stems = [posixpath.join(root, a.name) for root in roots for a in node.names] + roots
    return (node.lineno, "." * node.level + (node.module or ""), stems)


def _type_checking_nodes(tree: ast.AST) -> set[int]:
    hidden: set[int] = set()
    for node in ast.walk(tree):
        test = getattr(node, "test", None)
        if isinstance(node, ast.If) and getattr(test, "id", getattr(test, "attr", "")) == "TYPE_CHECKING":
            hidden |= {id(inner) for stmt in node.body for inner in ast.walk(stmt)}
    return hidden


def _python_specs(rel: str, text: str) -> list[tuple[int, str, list[str], bool]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    package = posixpath.dirname(rel)
    hidden = _type_checking_nodes(tree)
    specs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            specs += [(*spec, id(node) in hidden) for spec in _import_specs(node, package)]
        elif isinstance(node, ast.ImportFrom):
            specs.append((*_from_spec(node, package), id(node) in hidden))
    return specs


def _resolve_python(candidates: list[str], known: set[str]) -> str:
    for stem in candidates:
        for root in SOURCE_ROOTS:
            full = posixpath.normpath(posixpath.join(root, stem)) if stem else ""
            for path in (full + ".py", posixpath.join(full, "__init__.py")):
                if full and path in known:
                    return path
    return ""


def _js_stem(rel: str, spec: str, aliases: tuple[str, ...]) -> str:
    for alias in aliases:
        prefix, target = alias.split("=", 1)
        if spec.startswith(prefix):
            return posixpath.normpath(target + spec[len(prefix):])
    return posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec)) if spec.startswith(".") else ""


def _resolve_js(rel: str, spec: str, known: set[str], aliases: tuple[str, ...]) -> str:
    stem = _js_stem(rel, spec, aliases)
    if not stem:
        return ""
    base, dot, ext = stem.rpartition(".")
    swaps = [base + s for s in JS_SOURCE_FOR.get(dot + ext, ())] if dot else []
    for path in [stem] + swaps + [stem + s for s in JS_SUFFIXES] + [posixpath.join(stem, "index" + s) for s in JS_SUFFIXES]:
        if path in known:
            return path
    return ""


def _js_edges(rel: str, text: str, known: set[str], aliases: tuple[str, ...]) -> list[Edge]:
    suffix = posixpath.splitext(rel)[1]
    if suffix in (".vue", ".svelte"):
        text, suffix = design_lexer.script_view(text)
    try:
        lexed = design_lexer.lex(text, suffix)
    except ValueError:
        return []
    starts = [start for start, _end in lexed.strings]
    found = []
    for m in IMPORT_WORD.finditer(lexed.text):
        k = bisect.bisect_left(starts, m.end())
        if k == len(starts) or starts[k] - m.end() > MAX_IMPORT_SPAN:
            continue
        start, end = lexed.strings[k]
        between = lexed.text[m.end():start]
        if IMPORT_FORMS[m.group(1)].match(between):
            spec = text[start + 1:end - 1]
            typed = m.group(1) != "require" and TYPE_ONLY.match(between) is not None
            found.append(Edge(_line_of(text, start), spec, _resolve_js(rel, spec, known, aliases), typed))
    return found


def edges(rel: str, text: str, known: set[str], aliases: tuple[str, ...] = ()) -> list[Edge]:
    if rel.endswith(".py"):
        return [Edge(line, spec, _resolve_python(stems, known), typed) for line, spec, stems, typed in _python_specs(rel, text)]
    if rel.endswith(JS_SUFFIXES + (".vue", ".svelte")):
        return _js_edges(rel, text, known, aliases)
    if rel.endswith(".go"):
        specs = [(m.start(1), m.group(1)) for m in GO_SINGLE.finditer(text)]
        for block in GO_BLOCK.finditer(text):
            specs += [(block.start(1) + m.start(1), m.group(1)) for m in GO_SPEC.finditer(block.group(1))]
        return [Edge(_line_of(text, offset), spec, "") for offset, spec in sorted(specs)]
    return []


def _rule_problems(rel: str, found: list[Edge], rules: list[Boundary]) -> list[Problem]:
    problems = []
    for rule in rules:
        if not fnmatch.fnmatch(rel, rule.source):
            continue
        for edge in found:
            shown = edge.target or edge.spec
            if fnmatch.fnmatch(edge.spec, rule.target) or (edge.target and fnmatch.fnmatch(edge.target, rule.target)):
                problems.append(Problem("boundary", rel, edge.line, f"{rule.target} {shown}", 1, 0, f"imports {shown}: {rule.message}"))
    return problems


class _Components:
    def __init__(self, graph: dict[str, list[str]]) -> None:
        self.graph = graph
        self.index: dict[str, int] = {}
        self.low: dict[str, int] = {}
        self.stack: list[str] = []
        self.on_stack: set[str] = set()
        self.cycles: list[list[str]] = []

    def run(self) -> list[list[str]]:
        for root in sorted(self.graph):
            if root not in self.index:
                self._walk(root)
        return self.cycles

    def _enter(self, node: str, work: list) -> None:
        self.index[node] = self.low[node] = len(self.index)
        self.stack.append(node)
        self.on_stack.add(node)
        work.append((node, iter(self.graph.get(node, []))))

    def _walk(self, root: str) -> None:
        work: list = []
        self._enter(root, work)
        while work:
            node, children = work[-1]
            child = next(children, None)
            if child is None:
                work.pop()
                self._leave(node, work)
            elif child not in self.index:
                self._enter(child, work)
            elif child in self.on_stack:
                self.low[node] = min(self.low[node], self.index[child])

    def _leave(self, node: str, work: list) -> None:
        if work:
            parent = work[-1][0]
            self.low[parent] = min(self.low[parent], self.low[node])
        if self.low[node] == self.index[node]:
            self._pop_component(node)

    def _pop_component(self, node: str) -> None:
        members: list[str] = []
        while not members or members[-1] != node:
            member = self.stack.pop()
            self.on_stack.discard(member)
            members.append(member)
        if len(members) > 1 or node in self.graph.get(node, []):
            self.cycles.append(sorted(members))


def boundary_problems(files: dict[str, str], rules: list[Boundary], aliases: tuple[str, ...] = ()) -> list[Problem]:
    known = set(files)
    problems: list[Problem] = []
    graph: dict[str, list[str]] = {}
    lines: dict[tuple[str, str], int] = {}
    for rel in sorted(files):
        found = edges(rel, files[rel], known, aliases)
        problems += _rule_problems(rel, found, rules)
        runtime = [e for e in found if e.target and not e.type_only]
        graph[rel] = sorted({e.target for e in runtime})
        for edge in runtime:
            lines.setdefault((rel, edge.target), edge.line)
    for members in _Components(graph).run():
        head = members[0]
        line = min((lines[(head, m)] for m in members if (head, m) in lines), default=1)
        chain = " -> ".join(members)
        problems.append(Problem("cycle", head, line, chain, 1, 0,
                                f"import cycle between {chain}. Move the shared part into a module both import, "
                                "or invert one dependency behind an interface."))
    return problems
