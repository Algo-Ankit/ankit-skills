"""A short attack pass against the local running app, on the routes a PR touches.

usage: attack_app.py URL ROUTES_FILE
ROUTES_FILE holds one route per line, "METHOD /path" with ":id", "{id}" or "[id]"
parameters, and the word public for a route anyone may call. Each route gets a
call without credentials (it must refuse unless public), hostile path, query and
body values, malformed and oversized bodies. Every answer must be free of 5xx
errors, stack traces, leaked secrets and unescaped reflected markup. With
AGENT_ATTACK_AUTH ("Header: value") the hostile calls carry that credential;
without it they are skipped for routes that need sign-in. Only a local app is
ever a target. Standard library only; exits 1 on any failure.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_gate as pg

MAX_ROUTES = 50
MAX_READ = 256_000
TIMEOUT = 5
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
ROUTE = re.compile(r"^([A-Za-z]+)\s+(/\S*)(?:\s+(public))?$")
PARAM = re.compile(r":[A-Za-z_]\w*|\{[^/{}]+\}|\[[^/\[\]]+\]")
SCRIPT = "<script>alert(7381)</script>"
VALUES = ("' OR '1'='1", "../../../../etc/passwd", SCRIPT, "{{7*7}}${7*7}", "-1", "99999999999999999999", "%00")
LEAKS = re.compile(r"Traceback \(most recent call last\)|\bat [\w$.<>]+ \([^)\n]*:\d+:\d+\)|Exception in thread"
                   r"|SQLSTATE|ORA-\d{5}|syntax error at or near|java\.lang\.\w+Exception|panic: |goroutine \d+ \[")
DENY = {301, 302, 303, 307, 308, 401, 403, 404}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def check_target(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if parts.scheme not in ("http", "https") or not local:
        raise ValueError(f"the attack pass only targets the local app, not {url[:80]}")


def parse_routes(text: str) -> list[tuple[str, str, bool]]:
    routes = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = ROUTE.match(line)
        if not match or match.group(1).upper() not in METHODS:
            raise ValueError(f"route line is not 'METHOD /path [public]': {line[:80]}")
        routes.append((match.group(1).upper(), match.group(2), bool(match.group(3))))
    if len(routes) > MAX_ROUTES:
        raise ValueError(f"at most {MAX_ROUTES} routes per attack pass; narrow the routes in scope")
    return routes


def fill_params(path: str) -> list[str]:
    if not PARAM.search(path):
        return [path + "?q=" + quote(value, safe="") for value in VALUES]
    return [PARAM.sub(quote(value, safe=""), path) for value in VALUES]


def send(url: str, method: str, body: bytes | None, headers: dict) -> tuple[int, str, str]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with OPENER.open(request, timeout=TIMEOUT) as answer:
            return answer.status, answer.headers.get("Content-Type", ""), answer.read(MAX_READ).decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.headers.get("Content-Type", ""), err.read(MAX_READ).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as err:
        return 0, "", f"no answer: {err}"


def judge(status: int, kind: str, text: str) -> str | None:
    if status >= 500:
        return f"server error {status}"
    if LEAKS.search(text):
        return "the answer shows a stack trace or database error"
    if pg.redact(text) != text:
        return "the answer holds a secret"
    if SCRIPT in text and "html" in kind.lower():
        return "the answer reflects unescaped markup"
    return None


def probes(method: str, path: str) -> list[tuple[str, str, bytes | None]]:
    found = [(f"hostile value {value!r}", target, None) for value, target in zip(VALUES, fill_params(path))]
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        target = PARAM.sub("1", path)
        bodies = {"malformed json": b'{"a": ', "wrong types": json.dumps({"id": [], "price": -1e308, "qty": "NaN", "note": SCRIPT}).encode(),
                  "deep nesting": b"[" * 2000 + b"]" * 2000, "oversized body": b'{"a": "' + b"x" * 2_000_000 + b'"}'}
        found += [(name, target, body) for name, body in bodies.items()]
    return found


def attack(base: str, routes, auth: str | None = None) -> list[str]:
    check_target(base)
    base = base.rstrip("/")
    header = {}
    if auth:
        name, _, value = auth.partition(":")
        header = {name.strip(): value.strip()}
    lines = []
    for method, path, public in routes:
        label = f"{method} {path}"
        status, kind, text = send(base + PARAM.sub("1", path), method, b"{}" if method != "GET" else None,
                                  {"Content-Type": "application/json"})
        problem = judge(status, kind, text)
        if not public and problem is None and status not in DENY:
            problem = f"answers without auth ({status or 'no answer'})"
        lines.append(f"{'FAIL' if problem else 'ok'} {label} no credentials: {problem or status}")
        if not public and not header:
            lines.append(f"ok {label} hostile values: skipped, set AGENT_ATTACK_AUTH to reach past sign-in")
            continue
        for name, target, body in probes(method, path):
            status, kind, text = send(base + target, method, body, {"Content-Type": "application/json", **header})
            problem = judge(status, kind, text)
            lines.append(f"{'FAIL' if problem else 'ok'} {label} {name}: {problem or status}")
    return lines


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: attack_app.py URL ROUTES_FILE", file=sys.stderr)
        return 3
    try:
        routes = parse_routes(Path(argv[1]).read_text(encoding="utf-8")[:MAX_READ])
        lines = attack(argv[0], routes, os.environ.get("AGENT_ATTACK_AUTH"))
    except (OSError, ValueError) as err:
        print(f"attack_app: {err}", file=sys.stderr)
        return 3
    print("\n".join(lines) if lines else "attack_app: no route in scope")
    failed = sum(line.startswith("FAIL") for line in lines)
    print(f"attack_app: {len(lines) - failed} of {len(lines)} probes passed on {len(routes)} routes")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
