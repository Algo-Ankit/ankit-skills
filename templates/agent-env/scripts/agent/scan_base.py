"""Shared by security_scan.py and supply_chain.py: the base commit, the lines
a branch adds, the repo's files and where the pinned scanners live."""
import os
import re
import shutil
import subprocess
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "vendor", ".agent", "__pycache__", ".next"}
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
PLAIN = ["--no-ext-diff", "--no-color", "--no-textconv", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/"]
INSTALL_HINT = "Run: bash scripts/agent/install-scanners.sh (pinned versions, checksums verified)."


class ScanError(Exception):
    pass


def git(*args: str, check: bool = True) -> str:
    run = subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, text=True, check=False)
    if check and run.returncode != 0:
        raise ScanError(f"git {' '.join(args)} failed: {run.stderr.strip()}")
    return run.stdout


def root() -> Path:
    return Path(git("rev-parse", "--show-toplevel").strip())


def base_commit() -> str:
    wanted = os.environ.get("AGENT_BASE", "").strip()
    candidates = [wanted] if wanted else ["origin/HEAD", "origin/main", "origin/master"]
    for candidate in candidates:
        if git("rev-parse", "--verify", "-q", f"{candidate}^{{commit}}", check=False).strip():
            return git("merge-base", "HEAD", candidate).strip()
    raise ScanError("no base branch found. Set AGENT_BASE (for example origin/main or HEAD~1), or pass --full.")


def unquote(path: str) -> str:
    if not (path.startswith('"') and path.endswith('"')):
        return path
    raw = path[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
    return raw.encode("latin-1").decode("utf-8", "replace")


def added_lines(diff: str) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = unquote(line[4:].rstrip("\t"))
            path = None if target == "/dev/null" else target[2:]
            if path is not None:
                out.setdefault(path, set())
        elif path is not None and (match := HUNK.match(line)):
            start, count = int(match[1]), int(match[2] if match[2] is not None else 1)
            out[path].update(range(start, start + count))
    return out


def untracked() -> list[str]:
    return [p for p in git("ls-files", "--others", "--exclude-standard", "-z").split("\0") if p]


def changes(base: str) -> dict[str, set[int]]:
    """Lines added since base, committed or not, plus every line of new untracked files."""
    out = added_lines(git("diff", *PLAIN, "-U0", base))
    for path in untracked():
        try:
            count = len(Path(path).read_bytes().splitlines())
        except OSError:
            continue
        out[path] = set(range(1, count + 1))
    return out


def repo_files() -> list[str]:
    paths = git("ls-files", "-z", "-co", "--exclude-standard").split("\0")
    return sorted(p for p in paths if p and not SKIP_DIRS.intersection(Path(p).parts[:-1]) and Path(p).is_file())


def tool(name: str) -> str:
    for local in (Path(".agent/tools/bin") / name, Path(".agent/tools/venv/bin") / name):
        if local.is_file() and os.access(local, os.X_OK):
            return str(local.resolve())
    found = shutil.which(name)
    if not found:
        raise ScanError(f"{name} is not installed. {INSTALL_HINT}")
    return found
