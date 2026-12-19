"""A short attack pass against the local running app, on the routes a PR touches.

usage: attack_app.py URL ROUTES_FILE | attack_app.py alive URL
ROUTES_FILE holds one route per line, "METHOD /path" with ":id", "{id}" or "[id]"
parameters, and the word public for a route anyone may call. Each route gets a
call without credentials (it must refuse unless public), hostile path, query and
body values, malformed and oversized bodies. Every answer must be free of 5xx
errors, stack traces, leaked secrets, unescaped reflected markup and hangs, and
each route must exist: a 404 where the call should reach it fails. With
AGENT_ATTACK_AUTH ("Header: value") the hostile calls carry that credential;
without it they are skipped for routes that need sign-in. Only a local app is
ever a target, never through a proxy. Standard library only; exits 1 on any
failure or when no route is in scope.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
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


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
HUNG = -1
STRONG = re.compile(r"(?=.*\d)(?=.*[A-Za-z])\S{16,}")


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


def read_some(answer) -> str:
    chunks, size = [], 0
    try:
        while size < MAX_READ:
            chunk = answer.read1(MAX_READ - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except (TimeoutError, socket.timeout):
        pass
    return b"".join(chunks).decode("utf-8", "replace")


def send(url: str, method: str, body: bytes | None, headers: dict) -> tuple[int, str, str]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with OPENER.open(request, timeout=TIMEOUT) as answer:
            return answer.status, answer.headers.get("Content-Type", ""), read_some(answer)
    except urllib.error.HTTPError as err:
        return err.code, err.headers.get("Content-Type", ""), err.read(MAX_READ).decode("utf-8", "replace")
    except (TimeoutError, socket.timeout):
        return HUNG, "", ""
    except urllib.error.URLError as err:
        return (HUNG if isinstance(err.reason, (TimeoutError, socket.timeout)) else 0), "", f"no answer: {err}"
    except OSError as err:
        return 0, "", f"no answer: {err}"


def env_secrets() -> tuple[str, ...]:
    return tuple(value for value in pg.secret_values(os.environ) if STRONG.fullmatch(value))


def judge(status: int, kind: str, text: str, secrets=(), dropped_ok: bool = False) -> str | None:
    if status == HUNG:
        return f"no answer within {TIMEOUT} s"
    if status == 0 and not dropped_ok:
        return "no answer: nothing is listening at the url"
    if status >= 500:
        return f"server error {status}"
    if LEAKS.search(text):
        return "the answer shows a stack trace or database error"
    if pg.SECRET_VALUE.search(text) or any(secret and secret in text for secret in secrets + env_secrets()):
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
    header, secrets = {}, ()
    if auth:
        name, _, value = auth.partition(":")
        header, secrets = {name.strip(): value.strip()}, (value.strip(),)
    unknown = send(base + "/__agent_no_such_route__", "GET", None, header)

    def missing(status: int, text: str) -> bool:
        return status == 404 and unknown[0] == 404 and text == unknown[2]

    lines = []
    for method, path, public in routes:
        label = f"{method} {path}" + (" (public)" if public else "")
        plain = base + PARAM.sub("1", path)
        body = b"{}" if method != "GET" else None
        status, kind, text = send(plain, method, body, {"Content-Type": "application/json"})
        problem = judge(status, kind, text, secrets)
        if problem is None and (public or not header) and missing(status, text):
            problem = "route not found: the routes list or url does not match the app"
        if not public and problem is None and status not in DENY:
            problem = f"answers without auth ({status})"
        lines.append(f"{'FAIL' if problem else 'ok'} {label} no credentials: {problem or status}")
        if not public and not header:
            lines.append(f"skip {label} hostile values: set AGENT_ATTACK_AUTH to reach past sign-in")
            continue
        if not public:
            status, kind, text = send(plain, method, body, {"Content-Type": "application/json", **header})
            problem = judge(status, kind, text, secrets) or ("route not found: the routes list or url does not match the app"
                                                             if missing(status, text) else None)
            lines.append(f"{'FAIL' if problem else 'ok'} {label} signed in: {problem or status}")
        for name, target, payload in probes(method, path):
            status, kind, text = send(base + target, method, payload, {"Content-Type": "application/json", **header})
            problem = judge(status, kind, text, secrets, dropped_ok=name == "oversized body")
            lines.append(f"{'FAIL' if problem else 'ok'} {label} {name}: {problem or status}")
    return lines


def alive(base: str) -> bool:
    check_target(base)
    return 0 < send(base, "GET", None, {})[0] < 500


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: attack_app.py URL ROUTES_FILE | attack_app.py alive URL", file=sys.stderr)
        return 3
    try:
        if argv[0] == "alive":
            return 0 if alive(argv[1]) else 1
        routes = parse_routes(Path(argv[1]).read_text(encoding="utf-8")[:MAX_READ])
        lines = attack(argv[0], routes, os.environ.get("AGENT_ATTACK_AUTH"))
    except (OSError, ValueError) as err:
        print(f"attack_app: {err}", file=sys.stderr)
        return 3
    if not lines:
        print("attack_app: no route in scope: a served app lists at least one route its PR touches")
        return 1
    print("\n".join(lines))
    failed = sum(line.startswith("FAIL") for line in lines)
    if not any(" hostile value " in line for line in lines):
        print("attack_app: no hostile call reached the app: set AGENT_ATTACK_AUTH or list a public route")
        return 1
    print(f"attack_app: {len(lines) - failed} of {len(lines)} probes passed on {len(routes)} routes")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
