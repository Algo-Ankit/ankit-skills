#!/usr/bin/env python3
"""Requires an authorization test for every changed route against every role and tenant.

usage: auth_matrix.py run [--base REF] [--out FILE] [--root DIR] -- TEST COMMAND...
       auth_matrix.py verify [--base REF] [--out FILE] [--root DIR]
Routes in scope: every route declared in a changed route file, or every route
when a guard file changed (.agent/security-profile.json says which files are
which). run deletes old results, runs the auth tests with AUTH_MATRIX_OUT and
AGENT_HEAD set, then verifies. Each test appends one JSON line per request:
{"commit", "route": "POST /stock", "role", "tenant": "own"|"other",
 "expect": "allow"|"deny", "got": "allow"|"deny", "test"}.
Every cell needs a row from this commit with got equal to expect, and the
profile's rules hold whatever the test expects: another tenant is denied unless
the route is cross-tenant, the anonymous role is denied unless the route is
public, and deny rules are denied. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import security_profile as sp

RESULTS = ".agent/evidence/auth-matrix.jsonl"
SUMMARY = ".agent/evidence/auth-matrix.md"
MAX_RESULTS_BYTES = 5_000_000
MAX_ROWS = 50_000
MAX_ROUTE_FILE_BYTES = 1_000_000
MAX_SHOWN = 40
VERDICTS = ("allow", "deny")
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
FIELDS = ("commit", "route", "role", "tenant", "expect", "got", "test")


def tenants(tenant: str | None) -> tuple[str, ...]:
    return ("own", "other") if tenant else ("own",)


def route_pattern(profile: dict) -> re.Pattern:
    raw = profile["route_pattern"]
    if not isinstance(raw, str) or not raw or len(raw) > sp.MAX_TEXT:
        raise ValueError(f"{sp.PROFILE_FILE}: route_pattern must be a regex with named groups method and path")
    try:
        pattern = re.compile(raw)
    except re.error as error:
        raise ValueError(f"{sp.PROFILE_FILE}: route_pattern is not a valid regex: {error}") from None
    if not {"method", "path"} <= set(pattern.groupindex):
        raise ValueError(f"{sp.PROFILE_FILE}: route_pattern needs named groups (?P<method>...) and (?P<path>...)")
    return pattern


def routes_in(root: Path, rel: str, pattern: re.Pattern, hint: re.Pattern) -> set[str]:
    source = sp.read_capped(root / rel, MAX_ROUTE_FILE_BYTES)
    found, spans = set(), []
    for hit in pattern.finditer(source):
        method = hit.group("method").upper()
        if method not in METHODS:
            raise ValueError(f"{rel}: route method {method!r} is not an HTTP method")
        route = f"{method} {hit.group('path')}"
        if route in found:
            raise ValueError(f"{route} is declared twice in {rel}: one route, one handler")
        found.add(route)
        spans.append((hit.start(), hit.start("path")))
    for hit in hint.finditer(source):
        if not any(start <= hit.start() < end for start, end in spans):
            line = source.count("\n", 0, hit.start()) + 1
            raise ValueError(f"{rel}:{line} looks like a route that route_pattern in {sp.PROFILE_FILE} misses: widen the pattern")
    return found


def stray_routes(root: Path, paths: list[str], profile: dict, hint: re.Pattern) -> list[str]:
    skip = profile["route_files"] + profile["exempt"] + profile["not_route_files"]
    found = []
    for rel in paths:
        if sp.matches(rel, skip) or sp.is_test_name(rel):
            continue
        source = sp.readable_text(root / rel, MAX_ROUTE_FILE_BYTES)
        if source is not None and hint.search(source):
            found.append(rel)
    return found


def all_routes(root: Path, route_files: list[str], pattern: re.Pattern, hint: re.Pattern, profile: dict) -> dict[str, set[str]]:
    by_file = {rel: routes_in(root, rel, pattern, hint) for rel in route_files}
    seen: dict[str, str] = {}
    special = set(profile["public_routes"] + profile["cross_tenant_routes"])
    for rel, routes in by_file.items():
        for route in routes & special:
            if route in seen:
                raise ValueError(f"{route} is public or cross-tenant but declared in {seen[route]} and {rel}: keep it in one file")
            seen[route] = rel
    return by_file


def hint_pattern(profile: dict) -> re.Pattern:
    raw = profile["route_hint"]
    if not isinstance(raw, str) or not raw or len(raw) > sp.MAX_TEXT:
        raise ValueError(f"{sp.PROFILE_FILE}: route_hint must be a regex")
    try:
        return re.compile(raw)
    except re.error as error:
        raise ValueError(f"{sp.PROFILE_FILE}: route_hint is not a valid regex: {error}") from None


def deny_rules(profile: dict) -> list[dict]:
    rules = profile["deny"]
    if not isinstance(rules, list) or len(rules) > sp.MAX_LIST:
        raise ValueError(f"{sp.PROFILE_FILE}: deny must be a list")
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("role") not in profile["roles"]:
            raise ValueError(f"{sp.PROFILE_FILE}: each deny rule needs a role from roles")
        sp.text_list(rule.get("methods"), "deny methods")
        sp.text_list(rule.get("paths"), "deny paths")
    return rules


def scope(root: Path, base: str | None) -> tuple[dict, list[str]]:
    root = root.resolve()
    profile, tenant = sp.load_profile(root), sp.tenant_key(root)
    context = {"profile": profile, "tenant": tenant}
    if profile["api"] is None:
        raise ValueError(f"{sp.PROFILE_FILE}: set api to true and fill in roles, route_files and guard_files, or false for a project with no HTTP API")
    if profile["api"] is False:
        return context, []
    if not profile["roles"] or not profile["route_files"]:
        raise ValueError(f"{sp.PROFILE_FILE}: api is true, so roles and route_files must be filled in")
    pattern, hint = route_pattern(profile), hint_pattern(profile)
    deny_rules(profile)
    tracked = [p for p in sp.git(root, "ls-files", "-z").split("\0") if p and (root / p).is_file()]
    route_files = [p for p in tracked if sp.matches(p, profile["route_files"])]
    if not route_files:
        raise ValueError(f"{sp.PROFILE_FILE}: route_files match no file in the repo")
    changed = sp.changed_paths(root, sp.resolve_base(root, base))
    stray = stray_routes(root, changed, profile, hint)
    if stray:
        raise ValueError(f"{', '.join(stray)} declares routes outside route_files: move them, or a human adds the file to route_files or not_route_files")
    by_file = all_routes(root, route_files, pattern, hint, profile)
    gone = sp.deleted(root, changed)
    widen = any(sp.matches(p, profile["guard_files"]) for p in changed) or any(sp.matches(p, profile["route_files"]) for p in gone)
    in_scope = route_files if widen else [p for p in changed if p in by_file]
    return context, sorted(set().union(*(by_file[p] for p in in_scope)))


def read_rows(path: Path, roles: list[str]) -> tuple[list[dict], list[str]]:
    if not path.is_file():
        return [], [f"no results in {RESULTS}: run the auth tests through 'auth_matrix.py run -- <test command>'"]
    lines = sp.read_capped(path, MAX_RESULTS_BYTES).splitlines()
    if len(lines) > MAX_ROWS:
        return [], [f"{RESULTS} has {len(lines)} rows, over the {MAX_ROWS} limit"]
    rows, problems = [], []
    for number, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"line {number}: not JSON")
            continue
        if not isinstance(row, dict) or not all(isinstance(row.get(f), str) and 0 < len(row[f]) <= sp.MAX_TEXT for f in FIELDS):
            problems.append(f"line {number}: needs string fields {', '.join(FIELDS)}")
        elif row["role"] not in roles:
            problems.append(f"line {number}: role {row['role']!r} is not in the profile's roles")
        elif row["tenant"] not in ("own", "other") or row["expect"] not in VERDICTS or row["got"] not in VERDICTS:
            problems.append(f"line {number}: tenant must be own or other; expect and got must be allow or deny")
        else:
            rows.append(dict(row, line=number))
    return rows, problems


def forced_deny(route: str, role: str, tenant: str, profile: dict) -> str | None:
    method, _, path = route.partition(" ")
    if tenant == "other" and route not in profile["cross_tenant_routes"] + profile["public_routes"]:
        return "another tenant must be denied unless the route is in cross_tenant_routes or public_routes"
    if role == profile["anonymous_role"] and route not in profile["public_routes"]:
        return "anonymous must be denied unless the route is in public_routes"
    for rule in profile["deny"]:
        if rule["role"] == role and method in [m.upper() for m in rule["methods"]] and sp.matches(path, rule["paths"]):
            return "a deny rule in the security profile requires deny"
    return None


def cell_problems(route: str, role: str, tenant: str, found: list[dict], profile: dict) -> list[str]:
    label = f"{route} as {role}, {tenant} tenant"
    if not found:
        return [f"missing cell {label}: add an auth test for it"]
    problems = []
    if len({r["expect"] for r in found}) > 1:
        problems.append(f"rows disagree on expect for {label}")
    for row in found:
        if row["got"] != row["expect"]:
            problems.append(f"{label}: expected {row['expect']}, got {row['got']} ({row['test']})")
        reason = forced_deny(route, role, tenant, profile) if row["expect"] == "allow" else None
        if reason:
            problems.append(f"{label}: {reason} ({row['test']})")
    return problems


def verify(root: Path, base: str | None, out: str | None = None) -> tuple[list[str], list[str]]:
    root = root.resolve()
    try:
        context, routes = scope(root, base)
        head = sp.git(root, "rev-parse", "HEAD").strip()
        if not routes:
            return [], ["no routes in scope"]
        profile = context["profile"]
        rows, problems = read_rows(root / (out or RESULTS), profile["roles"])
    except ValueError as error:
        return [str(error)], []
    problems += [f"line {r['line']} is from commit {r['commit'][:12]}, not HEAD {head[:12]}: rerun the auth tests"
                 for r in rows if r["commit"] != head]
    by_cell: dict[tuple[str, str, str], list[dict]] = {}
    for row in rows:
        by_cell.setdefault((row["route"], row["role"], row["tenant"]), []).append(row)
    cells = [(route, role, tenant) for route in routes for role in profile["roles"] for tenant in tenants(context["tenant"])]
    for cell in cells:
        problems += cell_problems(*cell, by_cell.get(cell, []), profile)
    summary = [f"head: {head}", f"routes: {len(routes)}, roles: {len(profile['roles'])}, tenants: {len(tenants(context['tenant']))}, cells: {len(cells)}"]
    summary += [f"- {route}" for route in routes]
    return problems, summary


def write_summary(root: Path, problems: list[str], summary: list[str]) -> None:
    path = root / SUMMARY
    path.parent.mkdir(parents=True, exist_ok=True)
    verdict = "all pass" if not problems else f"{len(problems)} problems"
    path.write_text("# Auth matrix\n\n" + "\n".join(summary) + f"\n\nresult: {verdict}\n", encoding="utf-8")


def report(root: Path, problems: list[str], summary: list[str]) -> int:
    write_summary(root, problems, summary)
    for problem in problems[:MAX_SHOWN]:
        print(f"auth-matrix: {problem}")
    if len(problems) > MAX_SHOWN:
        print(f"auth-matrix: and {len(problems) - MAX_SHOWN} more")
    if not problems:
        print(f"auth-matrix: ok ({summary[1] if len(summary) > 1 else summary[0]})")
    return 1 if problems else 0


def run(root: Path, base: str | None, out: str | None, command: list[str]) -> int:
    results = root / (out or RESULTS)
    results.unlink(missing_ok=True)
    try:
        _, routes = scope(root, base)
        head = sp.git(root, "rev-parse", "HEAD").strip()
    except ValueError as error:
        return report(root, [str(error)], [])
    if not routes:
        return report(root, [], ["no routes in scope"])
    if not command:
        return report(root, ["give the auth test command after --"], [])
    results.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "AUTH_MATRIX_OUT": str(results), "AGENT_HEAD": head}
    if subprocess.run(command, cwd=root, env=env, check=False).returncode != 0:
        return report(root, ["the auth test command failed"], [])
    return report(root, *verify(root, base, out))


def main(argv: list[str]) -> int:
    own, command = (argv[:argv.index("--")], argv[argv.index("--") + 1:]) if "--" in argv else (argv, [])
    if not own or own[0] not in ("run", "verify"):
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    try:
        root = Path(sp.option(own, "--root") or ".").resolve()
        base, out = sp.option(own, "--base"), sp.option(own, "--out")
    except ValueError as error:
        print(f"auth-matrix: {error}")
        return 2
    if out and sp.inside(root, out) is None:
        print("auth-matrix: --out must be a relative path inside the repo")
        return 2
    if own[0] == "run":
        return run(root, base, out, command)
    return report(root, *verify(root, base, out))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
