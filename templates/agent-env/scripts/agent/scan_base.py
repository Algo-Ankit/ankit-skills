"""Shared by security_scan.py and supply_chain.py: the base commit, the files
a branch touches, the repo's files, and where the rules and pinned scanners live."""
import os
import re
import shutil
import subprocess
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "vendor", ".agent", "__pycache__", ".next"}
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
INSTALL_HINT = "Run: bash scripts/agent/install-scanners.sh (pinned versions and hashes)."
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def tools_dir() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return Path(os.environ.get("AGENT_TOOLS_DIR") or cache / "agent-kit-tools")


class ScanError(Exception):
    pass


def security_dir() -> Path:
    """Rules and the gitleaks config. CI's trusted job points this at the base branch's copy."""
    return Path(os.environ.get("AGENT_SECURITY_DIR") or ".agent/security")


def git(*args: str, check: bool = True) -> str:
    run = subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, check=False)
    if check and run.returncode != 0:
        raise ScanError(f"git {' '.join(args)} failed: {run.stderr.decode('utf-8', 'replace').strip()}")
    return run.stdout.decode("utf-8", "replace")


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


def untracked() -> list[str]:
    return [p for p in git("ls-files", "--others", "--exclude-standard", "-z").split("\0") if p]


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
