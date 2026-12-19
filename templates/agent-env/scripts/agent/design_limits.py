from __future__ import annotations

import re
from dataclasses import dataclass, fields

NUMBERS = {
    "max-function-lines": ("function_lines", 60),
    "max-complexity": ("complexity", 10),
    "max-params": ("params", 5),
    "max-nesting": ("nesting", 4),
    "min-duplicate-lines": ("duplicate_lines", 8),
}
LISTS = {
    "exclude": ("exclude", ("scripts/agent/*", ".claude/*")),
    "dead-code-entry": ("entry", ("tests/*", "test/*", "*/tests/*", "test_*", "*/test_*", "*_test.*", "*.test.*",
                                   "*.spec.*", "*__init__.py", "*__main__.py", "*conftest.py")),
    "dead-code-keep": ("keep", ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "generateMetadata",
                                 "generateStaticParams", "getServerSideProps", "getStaticProps", "getStaticPaths",
                                 "middleware", "loader", "action", "metadata", "viewport", "revalidate", "dynamic",
                                 "dynamicParams", "runtime", "preferredRegion", "maxDuration", "fetchCache", "config",
                                 "generateViewport", "generateImageMetadata", "generateSitemaps")),
    "import-alias": ("aliases", ()),
}
NOT_RATCHETED = {"aliases"}

KEY_LINE = re.compile(r"^([a-z-]+):(.*)$")
ALIAS = re.compile(r"^[^=\s]+=[^=\s]*$")


@dataclass(frozen=True)
class Limits:
    function_lines: int
    complexity: int
    params: int
    nesting: int
    duplicate_lines: int
    exclude: tuple[str, ...]
    entry: tuple[str, ...]
    keep: tuple[str, ...]
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Problem:
    check: str
    file: str
    line: int
    symbol: str
    value: int
    limit: int
    message: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.check, self.file, self.symbol)


def render(problem: Problem) -> str:
    return f"{problem.file}:{problem.line}: {problem.message}"


def _list_value(number: int, key: str, value: str) -> tuple[str, ...]:
    items = tuple(v.strip() for v in value.split(",") if v.strip())
    if key == "import-alias" and not all(ALIAS.match(i) for i in items):
        raise ValueError(f".agent/design-limits:{number}: import-alias takes prefix=path pairs, like @/=src/")
    return items


def _limit_value(number: int, line: str) -> tuple[str, object]:
    match = KEY_LINE.match(line)
    if not match or (match.group(1) not in NUMBERS and match.group(1) not in LISTS):
        known = ", ".join(sorted(NUMBERS) + sorted(LISTS))
        raise ValueError(f".agent/design-limits:{number}: expected 'key: value' with a key from: {known}")
    key, value = match.group(1), match.group(2).strip()
    if key in LISTS:
        return LISTS[key][0], _list_value(number, key, value)
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f".agent/design-limits:{number}: {key} needs a whole number from 1")
    return NUMBERS[key][0], int(value)


def parse_limits(text: str) -> Limits:
    values: dict[str, object] = {field: default for field, default in [*NUMBERS.values(), *LISTS.values()]}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line and not line.startswith("#"):
            field, value = _limit_value(number, line)
            values[field] = value
    return Limits(**values)


def loosened(current: Limits, base: Limits) -> list[str]:
    keys = {field: key for key, (field, _default) in {**NUMBERS, **LISTS}.items()}
    problems = []
    for field in (f for f in fields(Limits) if f.name not in NOT_RATCHETED):
        now, then = getattr(current, field.name), getattr(base, field.name)
        if isinstance(now, int) and now > then:
            problems.append(f"{keys[field.name]} {then} -> {now}")
        elif isinstance(now, tuple) and set(now) - set(then):
            problems.append(f"{keys[field.name]} adds {', '.join(sorted(set(now) - set(then)))}")
    problems += _alias_changes(current.aliases, base.aliases)
    return [f".agent/design-limits: {p} is looser than the base branch. A human changes limits on the default branch."
            for p in problems]


def _alias_changes(current: tuple[str, ...], base: tuple[str, ...]) -> list[str]:
    removed = [a for a in base if a not in current]
    base_prefixes = [a.split("=", 1)[0] for a in base]
    shadowing = [a for a in current if a not in base and any(a.startswith(p) for p in base_prefixes)]
    return [f"import-alias drops or changes {a}" for a in removed] + [f"import-alias {a} shadows a base alias" for a in shadowing]


def parse_baseline(text: str) -> dict[tuple[str, str, str], int]:
    entries: dict[tuple[str, str, str], int] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 4 or not parts[3].strip().isdigit():
            raise ValueError(f".agent/design-baseline:{number}: expected check, file, symbol and a number, tab-separated")
        entries[(parts[0], parts[1], parts[2])] = int(parts[3])
    return entries


def baseline_text(problems: list[Problem]) -> str:
    rows = sorted({p.key: p.value for p in problems}.items())
    return "".join(f"{check}\t{file}\t{symbol}\t{value}\n" for (check, file, symbol), value in rows)


def apply_baseline(problems: list[Problem], baseline: dict, checks: set[str]) -> tuple[list[Problem], list[str]]:
    left = [p for p in problems if baseline.get(p.key, -1) < p.value]
    current = {p.key: p.value for p in problems}
    stale = []
    for (check, file, symbol), value in sorted(baseline.items()):
        now = current.get((check, file, symbol))
        if check not in checks or (now is not None and now >= value):
            continue
        if now is None:
            stale.append(f".agent/design-baseline: {check} {file} {symbol} is no longer over the limit. Delete that line.")
        else:
            stale.append(f".agent/design-baseline: {check} {file} {symbol} is now {now}, below its line's {value}: lower it to {now}.")
    return left, stale


def baseline_growth(current: dict, base: dict) -> list[str]:
    grown = []
    for (check, file, symbol), value in sorted(current.items()):
        before = base.get((check, file, symbol))
        if before is None or value > before:
            grown.append(f".agent/design-baseline: baseline grew at {check} {file} {symbol} ({before or 'none'} -> {value}). "
                         "Fix the code instead; only a human adds debt on the default branch.")
    return grown
