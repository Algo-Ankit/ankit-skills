from __future__ import annotations

import ast
import fnmatch
import posixpath
import re
from dataclasses import dataclass

from design_limits import Problem

JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
JS_IMPORT = re.compile(
    r"""(?:\bimport\s[^'";]*?\bfrom\s*|\bexport\s[^'";]*?\bfrom\s*|\bimport\s*|\b(?:require|import)\s*\(\s*)['"]([^'"\n]+)['"]""")
GO_SINGLE = re.compile(r'^\s*import\s+(?:[\w.]+\s+)?"([^"\n]+)"', re.M)
GO_BLOCK = re.compile(r"^\s*import\s*\(([^)]*)\)", re.M)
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


def _python_specs(rel: str, text: str) -> list[tuple[int, str, list[str]]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    package = posixpath.dirname(rel)
    specs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            specs += _import_specs(node, package)
        elif isinstance(node, ast.ImportFrom):
            specs.append(_from_spec(node, package))
    return specs


def _resolve_python(candidates: list[str], known: set[str]) -> str:
    for stem in candidates:
        stem = posixpath.normpath(stem) if stem else ""
        for path in (stem + ".py", posixpath.join(stem, "__init__.py")):
            if stem and path in known:
                return path
    return ""


def _resolve_js(rel: str, spec: str, known: set[str]) -> str:
    if not spec.startswith("."):
        return ""
    stem = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
    for path in [stem] + [stem + s for s in JS_SUFFIXES] + [posixpath.join(stem, "index" + s) for s in JS_SUFFIXES]:
        if path in known:
            return path
    return ""


def edges(rel: str, text: str, known: set[str]) -> list[Edge]:
    if rel.endswith(".py"):
        return [Edge(line, spec, _resolve_python(stems, known)) for line, spec, stems in _python_specs(rel, text)]
    if rel.endswith(JS_SUFFIXES):
        return [Edge(_line_of(text, m.start(1)), m.group(1), _resolve_js(rel, m.group(1), known)) for m in JS_IMPORT.finditer(text)]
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


def boundary_problems(files: dict[str, str], rules: list[Boundary]) -> list[Problem]:
    known = set(files)
    problems: list[Problem] = []
    graph: dict[str, list[str]] = {}
    lines: dict[tuple[str, str], int] = {}
    for rel in sorted(files):
        found = edges(rel, files[rel], known)
        problems += _rule_problems(rel, found, rules)
        graph[rel] = sorted({e.target for e in found if e.target})
        for edge in found:
            if edge.target:
                lines.setdefault((rel, edge.target), edge.line)
    for members in _Components(graph).run():
        head = members[0]
        line = min((lines[(head, m)] for m in members if (head, m) in lines), default=1)
        chain = " -> ".join(members)
        problems.append(Problem("cycle", head, line, chain, 1, 0,
                                f"import cycle between {chain}. Move the shared part into a module both import, "
                                "or invert one dependency behind an interface."))
    return problems
