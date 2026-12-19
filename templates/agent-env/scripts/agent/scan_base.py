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
INSTALL_HINT = "Run: bash scripts/agent/install-scanners.sh (pinned versions and hashes)."
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def tools_dir() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return Path(os.environ.get("AGENT_TOOLS_DIR") or cache / "agent-kit-tools")


class ScanError(Exception):
    pass


def git(*args: str, check: bool = True) -> str:
    run = subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, text=True, check=False)
    if check and run.returncode != 0:
        raise ScanError(f"git {' '.join(args)} failed: {run.stderr.strip()}")
    return run.stdout


def root() -> Path:
    return Path(git("rev-parse", "--show-toplevel").strip())


def base_ref() -> tuple[str, str]:
    """The merge-base commit and a label naming the ref it came from, for messages."""
    wanted = os.environ.get("AGENT_BASE", "").strip()
    candidates = [wanted] if wanted else ["origin/HEAD", "origin/main", "origin/master"]
    for candidate in candidates:
        if git("rev-parse", "--verify", "-q", f"{candidate}^{{commit}}", check=False).strip():
            sha = git("merge-base", "HEAD", candidate).strip()
            return sha, f"{candidate} ({sha[:9]})"
    raise ScanError("no base branch found. Set AGENT_BASE (for example origin/main or HEAD~1), or pass --full.")


def base_commit() -> str:
    return base_ref()[0]


def unquote(path: str) -> str:
    """Undo git's C-style quoting: octal escapes are UTF-8 bytes."""
    if not (len(path) >= 2 and path.startswith('"') and path.endswith('"')):
        return path
    body, out, i = path[1:-1], bytearray(), 0
    while i < len(body):
        char = body[i]
        if char != "\\" or i + 1 >= len(body):
            out += char.encode("utf-8")
            i += 1
        elif body[i + 1] in "01234567":
            out.append(int(body[i + 1:i + 4], 8))
            i += 4
        else:
            out.append(ESCAPES.get(body[i + 1], ord(body[i + 1])))
            i += 2
    return out.decode("utf-8", "replace")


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


def touched(base: str) -> set[str]:
    """Every path the branch changes since base, binary files included, plus new untracked files."""
    named = git("diff", "--no-renames", "--name-only", "-z", base).split("\0")
    return {p for p in named if p} | set(untracked())


def repo_files(skip: set[str] = SKIP_DIRS) -> list[str]:
    paths = git("ls-files", "-z", "-co", "--exclude-standard").split("\0")
    return sorted(p for p in paths if p and not skip.intersection(Path(p).parts[:-1]) and Path(p).is_file())


def tool(name: str) -> str:
    """A scanner from the pinned install, else PATH; never one inside the repo, which a branch could replace."""
    home = tools_dir()
    search = os.pathsep.join([str(home / "bin"), str(home / "venv" / "bin"), os.environ.get("PATH", "")])
    found = shutil.which(name, path=search)
    if not found:
        raise ScanError(f"{name} is not installed. {INSTALL_HINT}")
    real, top = Path(found).resolve(), root().resolve()
    if real == top or top in real.parents:
        raise ScanError(f"refusing {found}: a scanner inside the repo could be replaced by the branch it checks. {INSTALL_HINT}")
    return found
