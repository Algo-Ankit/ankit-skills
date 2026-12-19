"""Supply-chain gate for agent-check (KIT-07).

usage: supply_chain.py   (base from AGENT_BASE, else origin/HEAD, main or master)

Fails when:
- a manifest has no lockfile (package.json, pyproject.toml, go.mod) or a
  requirements file has an entry not pinned with ==;
- a manifest's dependencies changed but its lockfile did not;
- the branch adds a dependency (npm, pypi, go, a third-party GitHub Action)
  with no reason in .agent/security/dependency-reasons.tsv;
- the branch adds or changes a third-party action not pinned to a full commit SHA.
"""
import json
import os
import re
import sys
import tomllib
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_base import ScanError, base_commit, changes, git, repo_files, root  # noqa: E402

REASONS = ".agent/security/dependency-reasons.tsv"
NPM_LOCKS = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb")
PY_LOCKS = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock", "pylock.toml")
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
TRUSTED_ACTION_OWNERS = {"actions", "github"}
REQ_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")
PINNED = re.compile(r"^===?\s*[A-Za-z0-9][A-Za-z0-9.+!_-]*$")
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?([^'\"\s#]+)")
SHA = re.compile(r"^[0-9a-f]{40}$")
WEAK_REASON = re.compile(r"^(needed|required|dependency|deps?|todo|tbd|fix|update|n/?a|-+|\.+)$", re.IGNORECASE)


def norm_py(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def is_requirements(path: str) -> bool:
    name = PurePosixPath(path).name
    return name.endswith(".txt") and name.startswith("requirements")


def is_workflow(path: str) -> bool:
    p = PurePosixPath(path)
    in_workflows = p.parent.as_posix() == ".github/workflows" and p.suffix in (".yml", ".yaml")
    return in_workflows or (path.startswith(".github/actions/") and p.name in ("action.yml", "action.yaml"))


def logical_lines(text: str) -> list[str]:
    joined, buf = [], ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        joined.append(buf + line)
        buf = ""
    if buf:
        joined.append(buf)
    return joined


def parse_requirements(text: str) -> tuple[dict[str, str], list[str]]:
    deps, unpinned = {}, []
    for line in logical_lines(text):
        entry = re.sub(r"(^|\s)#.*$", "", line).strip()
        entry = re.sub(r"\s--hash[=\s]\S+", "", entry).strip()
        if not entry or entry.startswith(("-r ", "-c ", "--requirement", "--constraint", "--index-url", "--extra-index-url", "-i ", "--trusted-host")):
            continue
        match = REQ_NAME.match(entry)
        if entry.startswith("-") or not match:
            unpinned.append(entry)
            continue
        spec = match[3].split(";", 1)[0].strip()
        deps[norm_py(match[1])] = spec
        if not PINNED.match(spec):
            unpinned.append(entry)
    return deps, unpinned


def parse_npm(text: str, path: str) -> dict[str, str]:
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ScanError(f"{path} is not valid JSON: {err}") from err
    deps: dict[str, str] = {}
    for section in NPM_SECTIONS:
        deps.update({k: str(v) for k, v in (data.get(section) or {}).items()})
    return deps


def parse_pyproject(text: str, path: str) -> dict[str, str]:
    if not text.strip():
        return {}
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ScanError(f"{path} is not valid TOML: {err}") from err
    specs = list(data.get("project", {}).get("dependencies", []))
    for group in data.get("project", {}).get("optional-dependencies", {}).values():
        specs += group
    for group in data.get("dependency-groups", {}).values():
        specs += [s for s in group if isinstance(s, str)]
    deps = {}
    for spec in specs:
        if match := REQ_NAME.match(spec.strip()):
            deps[norm_py(match[1])] = match[3].strip()
    poetry = data.get("tool", {}).get("poetry", {})
    tables = [poetry.get("dependencies", {})] + [g.get("dependencies", {}) for g in poetry.get("group", {}).values()]
    for table in tables:
        deps.update({norm_py(k): str(v) for k, v in table.items() if k.lower() != "python"})
    return deps


def parse_gomod(text: str) -> dict[str, str]:
    deps, block = {}, False
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip() if "// indirect" not in raw else ""
        if line.startswith("require ("):
            block = True
            continue
        if block and line == ")":
            block = False
            continue
        parts = line.split()
        if block and len(parts) == 2:
            deps[parts[0]] = parts[1]
        elif len(parts) == 3 and parts[0] == "require":
            deps[parts[1]] = parts[2]
    return deps


def parse_actions(text: str) -> set[str]:
    refs = set()
    for line in text.splitlines():
        if (match := USES.match(line)) and not match[1].startswith(("./", "docker://")):
            refs.add(match[1])
    return refs


def show(rev: str, path: str) -> str:
    return git("show", f"{rev}:{path}", check=False)


def read(path: str) -> str:
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        return ""


def manifests(paths: list[str]) -> dict[str, list[str]]:
    kinds: dict[str, list[str]] = {"npm": [], "pyproject": [], "go": [], "requirements": [], "actions": []}
    for path in paths:
        name = PurePosixPath(path).name
        if name == "package.json":
            kinds["npm"].append(path)
        elif name == "pyproject.toml":
            kinds["pyproject"].append(path)
        elif name == "go.mod":
            kinds["go"].append(path)
        elif is_requirements(path):
            kinds["requirements"].append(path)
        elif is_workflow(path):
            kinds["actions"].append(path)
    return kinds


def sibling(path: str, name: str) -> str:
    parent = PurePosixPath(path).parent
    return name if parent.as_posix() == "." else f"{parent}/{name}"


def npm_lock(path: str, present: set[str]) -> str | None:
    folder = PurePosixPath(path).parent
    for level in [folder, *folder.parents]:
        for lock in NPM_LOCKS:
            candidate = lock if level.as_posix() == "." else f"{level}/{lock}"
            if candidate in present:
                return candidate
    return None


def py_lock(path: str, present: set[str]) -> str | None:
    folder = PurePosixPath(path).parent.as_posix()
    for candidate in present:
        if PurePosixPath(candidate).parent.as_posix() == folder:
            if PurePosixPath(candidate).name in PY_LOCKS or is_requirements(candidate):
                return candidate
    return None


def load_reasons(text: str) -> tuple[dict[tuple[str, str], str], list[str]]:
    reasons, problems = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 3 or not all(p.strip() for p in parts):
            problems.append(f"{REASONS}:{number}: use ecosystem<TAB>name<TAB>reason.")
            continue
        ecosystem, name, reason = (p.strip() for p in parts)
        if len(reason) < 20 or WEAK_REASON.match(reason):
            problems.append(f"{REASONS}:{number}: the reason for {name} is too thin. Say what it does that the code and current packages cannot.")
            continue
        key = norm_py(name) if ecosystem == "pypi" else name
        reasons[(ecosystem, key)] = reason
    return reasons, problems


def action_name(ref: str) -> str:
    return "/".join(ref.split("@", 1)[0].split("/")[:2])


def third_party(ref: str) -> bool:
    return ref.split("/", 1)[0].lower() not in TRUSTED_ACTION_OWNERS


def dependency_sets(kind: str, path: str, text: str) -> dict[str, str]:
    if kind == "npm":
        return parse_npm(text, path)
    if kind == "pyproject":
        return parse_pyproject(text, path)
    if kind == "go":
        return parse_gomod(text)
    if kind == "requirements":
        return parse_requirements(text)[0]
    return {ref: ref for ref in parse_actions(text)}


ECOSYSTEM = {"npm": "npm", "pyproject": "pypi", "requirements": "pypi", "go": "go", "actions": "actions"}


def lock_problems(kinds: dict[str, list[str]], present: set[str], waived: set[str]) -> list[str]:
    problems = []
    for path in kinds["npm"]:
        if parse_npm(read(path), path) and not npm_lock(path, present) and path not in waived:
            problems.append(f"{path}: no lockfile. Commit package-lock.json (npm install) and install with npm ci.")
    for path in kinds["pyproject"]:
        if parse_pyproject(read(path), path) and not py_lock(path, present) and path not in waived:
            problems.append(f"{path}: no lockfile. Commit uv.lock, poetry.lock or a pinned requirements.txt.")
    for path in kinds["go"]:
        if parse_gomod(read(path)) and sibling(path, "go.sum") not in present and path not in waived:
            problems.append(f"{path}: no go.sum. Run go mod tidy and commit go.sum.")
    for path in kinds["requirements"]:
        for entry in parse_requirements(read(path))[1]:
            problems.append(f"{path}: '{entry}' is not pinned. Pin it with == to an exact version from the registry.")
    return problems


def lock_for(kind: str, path: str, present: set[str]) -> str | None:
    if kind == "npm":
        return npm_lock(path, present)
    if kind == "pyproject":
        return py_lock(path, present)
    if kind == "go":
        return sibling(path, "go.sum")
    return None


def check(base: str) -> tuple[list[str], list[str]]:
    present = set(repo_files())
    touched = set(changes(base))
    reasons, problems = load_reasons(read(REASONS))
    waived = {name for (eco, name) in reasons if eco == "no-lockfile"}
    kinds = manifests(sorted(present | touched))
    problems += lock_problems(kinds, present, waived)
    accepted = []
    for kind, paths in kinds.items():
        eco = ECOSYSTEM[kind]
        for path in paths:
            before = dependency_sets(kind, path, show(base, path))
            after = dependency_sets(kind, path, read(path)) if path in present else {}
            lock = lock_for(kind, path, present)
            if before != after and lock and lock not in touched and kind != "requirements" and after:
                problems.append(f"{path}: dependencies changed but {lock} did not. Regenerate the lockfile and commit it.")
            new_names = {action_name(r) if kind == "actions" else r for r in after} - {action_name(r) if kind == "actions" else r for r in before}
            if kind == "actions":
                for ref in sorted(set(after) - set(before)):
                    if third_party(ref) and not SHA.match(ref.rsplit("@", 1)[-1]):
                        problems.append(f"{path}: {ref} is not pinned. Pin third-party actions to a full commit SHA (owner/repo@<40 hex> # vX).")
                new_names = {n for n in new_names if third_party(n)}
            for name in sorted(new_names):
                key = (eco, name)
                if key in reasons:
                    accepted.append(f"{eco} {name}: {reasons[key]}")
                else:
                    problems.append(f"{path}: new {eco} dependency {name} has no reason. Add '{eco}<TAB>{name}<TAB>why it is needed' to {REASONS}, or use what the project already has.")
    return problems, accepted


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        os.chdir(root())
        problems, accepted = check(base_commit())
    except ScanError as err:
        print(f"supply-chain: {err}")
        return 1
    for line in accepted:
        print(f"new dependency with a reason: {line}")
    for line in problems:
        print(line)
    if problems:
        print(f"supply-chain: {len(problems)} problem(s)")
        return 1
    print("supply-chain: lockfiles pinned, no unexplained new dependencies")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
