"""Shared reader for .agent/security-profile.json, the tenant key in .agent/project.md and the branch diff.

Used by threat_model.py and auth_matrix.py. Standard library only.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from pathlib import Path

PROFILE_FILE = ".agent/security-profile.json"
PROJECT_FILE = ".agent/project.md"
MAX_PROFILE_BYTES = 64_000
MAX_LIST = 200
MAX_TEXT = 500
DEFAULT_EXEMPT = ("*.md", "docs/*", "LICENSE", ".gitignore", ".agent/*", ".claude/*", "scripts/agent/*",
                  ".github/workflows/agent-*", ".github/actions/agent-setup/*",
                  ".github/pull_request_template.md", ".github/copilot-instructions.md")
TENANT_LINE = re.compile(r"^- Tenant key:\s*(.*)$", re.MULTILINE)
LIST_KEYS = ("roles", "route_files", "guard_files", "public_routes", "cross_tenant_routes", "exempt", "test_files", "not_route_files")
DEFAULT_TEST_FILES = ("*.test.*", "*.spec.*", "*_test.*", "*_spec.*", "test_*", "*/test_*", "tests/*", "*/tests/*", "test/*", "*/test/*",
                      "__tests__/*", "*/__tests__/*", "spec/*", "*/spec/*", "*.tests/*", "*.unittests/*",
                      "*.e2e.*", "*.e2e-spec.*", "*.cy.*", "e2e/*", "*/e2e/*")
TEST_NAMES = ("*.test.*", "*.spec.*", "*_test.*", "*_spec.*", "test_*.py", "*.e2e.*", "*.e2e-spec.*", "*.cy.*")
HTTP_VERBS = "get|post|put|patch|delete|all|options|head|route"
ROUTER = r"\b(?:app|api|r|router|routes|server|fastify|hono|\w+Router|\w+_router)\s*"
DEFAULT_ROUTE_HINT = ROUTER + r"(?:\.\s*(?:" + HTTP_VERBS + r")|\[\s*[`'\"](?:" + HTTP_VERBS + r")[`'\"]\s*\])\s*\(" + r"(?![`'\"][^/`'\"$])"
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=root, capture_output=True, text=True,
                          env={**os.environ, **GIT_ENV}, check=False)
    if done.returncode != 0:
        raise ValueError(f"git {' '.join(args[:2])} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def read_capped(path: Path, limit: int) -> str:
    size = path.stat().st_size
    if size > limit:
        raise ValueError(f"{path.name} is {size} bytes, over the {limit} bytes limit")
    return path.read_text(encoding="utf-8", errors="replace")


def inside(root: Path, rel: str) -> Path | None:
    parts = re.split(r"[/\\]", rel)
    if not rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or ".." in parts:
        return None
    target = root.resolve() / rel
    walked = root.resolve()
    for part in parts:
        walked = walked / part
        if walked.is_symlink():
            return None
    return target


def matches(path: str, globs) -> bool:
    low = path.lower()
    return any(fnmatch.fnmatchcase(low, g.lower()) for g in globs)


def text_list(value: object, field: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_LIST:
        raise ValueError(f"{PROFILE_FILE}: {field} must be a list of at most {MAX_LIST} strings")
    if not all(isinstance(v, str) and 0 < len(v) <= MAX_TEXT for v in value):
        raise ValueError(f"{PROFILE_FILE}: every {field} entry must be a non-empty string up to {MAX_TEXT} characters")
    return value


def load_profile(root: Path) -> dict:
    path = root / PROFILE_FILE
    raw = json.loads(read_capped(path, MAX_PROFILE_BYTES)) if path.is_file() else {"api": None}
    if not isinstance(raw, dict):
        raise ValueError(f"{PROFILE_FILE} must be a JSON object")
    profile = {key: text_list(raw.get(key, []), key) for key in LIST_KEYS}
    profile["exempt"] = profile["exempt"] or list(DEFAULT_EXEMPT)
    profile["test_files"] = profile["test_files"] or list(DEFAULT_TEST_FILES)
    profile["route_hint"] = raw.get("route_hint", DEFAULT_ROUTE_HINT)
    profile["api"] = raw.get("api")
    profile["anonymous_role"] = raw.get("anonymous_role")
    profile["route_pattern"] = raw.get("route_pattern")
    profile["deny"] = raw.get("deny", [])
    if profile["api"] not in (True, False, None):
        raise ValueError(f"{PROFILE_FILE}: api must be true, false or null")
    if profile["anonymous_role"] is not None and profile["anonymous_role"] not in profile["roles"]:
        raise ValueError(f"{PROFILE_FILE}: anonymous_role must be one of roles")
    return profile


def tenant_key(root: Path) -> str | None:
    path = root / PROJECT_FILE
    if not path.is_file():
        return None
    found = TENANT_LINE.search(read_capped(path, MAX_PROFILE_BYTES))
    value = found.group(1).strip() if found else ""
    if not value or "{{" in value:
        raise ValueError(f"{PROJECT_FILE}: fill in 'Tenant key' (the scoping field, or none)")
    return None if value.lower() == "none" else value


def resolve_base(root: Path, explicit: str | None) -> str:
    if explicit:
        candidates = [explicit]
    elif os.environ.get("AGENT_BASE"):
        candidates = [os.environ["AGENT_BASE"]]
    else:
        pr_base = os.environ.get("GITHUB_BASE_REF")
        candidates = ([f"origin/{pr_base}"] if pr_base else []) + ["origin/HEAD", "origin/main", "origin/master"]
    for candidate in candidates:
        try:
            git(root, "rev-parse", "--verify", "-q", f"{candidate}^{{commit}}")
            return candidate
        except ValueError:
            continue
    raise ValueError("no base branch found. Set AGENT_BASE (for example origin/main) or pass --base")


def merge_base(root: Path, base: str) -> str:
    return git(root, "merge-base", "HEAD", base).strip()


def changed_paths(root: Path, base: str) -> list[str]:
    start = merge_base(root, base)
    paths = git(root, "diff", "-z", "--name-only", "--no-renames", start, "--").split("\0")
    paths += git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    return sorted({p for p in paths if p})


def is_test_name(path: str) -> bool:
    return matches(path.rsplit("/", 1)[-1], TEST_NAMES)


def readable_text(path: Path, limit: int) -> str | None:
    if not path.is_file() or path.stat().st_size > limit:
        return None
    data = path.read_bytes()
    return None if b"\0" in data else data.decode("utf-8", errors="replace")


def blob_json(root: Path, commit: str, rel: str, limit: int) -> object:
    try:
        return json.loads(git(root, "show", f"{commit}:{rel}")[:limit])
    except (ValueError, json.JSONDecodeError):
        return None


def deleted(root: Path, paths: list[str]) -> list[str]:
    return [p for p in paths if not (root / p).exists()]


def covers(path: str, surface: str) -> bool:
    folder = surface.rstrip("/")
    return matches(path, [surface]) or path.lower().startswith(folder.lower() + "/")


def branch_name(root: Path, explicit: str | None) -> str:
    name = explicit or os.environ.get("AGENT_BRANCH") or git(root, "branch", "--show-current").strip() or os.environ.get("GITHUB_HEAD_REF")
    if not name:
        raise ValueError("no branch (detached HEAD): pass --branch or set AGENT_BRANCH")
    return name


def safe_branch(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", name)


def option(args: list[str], name: str) -> str | None:
    if name in args:
        index = args.index(name)
        if index + 1 >= len(args):
            raise ValueError(f"{name} needs a value")
        return args[index + 1]
    return None
