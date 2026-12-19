from __future__ import annotations

import ast
import fnmatch
import re
from collections import Counter

from design_limits import Limits, Problem

IDENT = re.compile(r"[A-Za-z_$][\w$]*")
JS_DEFS = re.compile(
    r"^(?:export\s+(?:declare\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|abstract\s+class|interface|type|enum)"
    r"|(?:async\s+)?function\*?|(?:const|let)(?=\s+[\w$]+\s*=\s*(?:async\s*)?(?:\([^()\n]*\)|[\w$]+)\s*=>))\s+([\w$]+)", re.M)
GO_DEFS = re.compile(r"^func\s+([\w]+)\s*[\[(]", re.M)
ALWAYS_USED = re.compile(r"^(?:main|init|default|setUp|tearDown|setUpClass|tearDownClass|__\w+__|[Tt]est\w*|Benchmark\w*|Example\w*|Fuzz\w*)$")


def _exported(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        targets = getattr(node, "targets", [])
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(node.value, (ast.List, ast.Tuple)):
            names |= {e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return names


def _python_defs(text: str) -> list[tuple[int, str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    exported = _exported(tree)
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return [(n.lineno, n.name) for n in tree.body
            if isinstance(n, scopes) and not n.decorator_list and n.name not in exported]


def definitions(rel: str, text: str) -> list[tuple[int, str]]:
    if rel.endswith(".py"):
        return _python_defs(text)
    pattern = JS_DEFS if rel.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")) else GO_DEFS if rel.endswith(".go") else None
    if pattern is None:
        return []
    return [(text.count("\n", 0, m.start(1)) + 1, m.group(1)) for m in pattern.finditer(text)]


def dead_problems(files: dict[str, str], limits: Limits, texts: dict[str, str] | None = None) -> list[Problem]:
    counts: Counter[str] = Counter()
    for text in (texts if texts is not None else files).values():
        counts.update(IDENT.findall(text))
    keep = set(limits.keep)
    problems = []
    for rel in sorted(files):
        if any(fnmatch.fnmatch(rel, glob) for glob in limits.entry):
            continue
        for line, name in definitions(rel, files[rel]):
            if counts[name] <= 1 and name not in keep and not ALWAYS_USED.match(name):
                problems.append(Problem("dead-code", rel, line, name, 1, 0,
                                        f"{name} is defined but never used anywhere in the repo. Delete it, or a human adds it to "
                                        "dead-code-keep if a framework calls it by name."))
    return problems
