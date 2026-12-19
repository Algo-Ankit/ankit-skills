"""Supply-chain gate for agent-check (KIT-07).

usage: supply_chain.py   (base from AGENT_BASE, else origin/HEAD, main or master)

Fails when:
- a manifest has no lockfile (package.json, pyproject.toml, go.mod) or a
  requirements file has an entry not pinned with ==;
- a manifest's dependencies changed but its lockfile did not;
- the branch adds a dependency, or points one at a new source (an npm alias,
  git or URL spec, an override, a lockfile entry outside the registry, an
  install script, a pip index, a uv or poetry source, a Go replace, a
  third-party action or container image), with no reason in
  .agent/security/dependency-reasons.tsv;
- the branch adds or changes an action or container image not pinned to a
  full commit SHA or an image digest.
"""
import os
import re
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dep_parsers import (ParseError, is_requirements, non_registry, norm_py, parse_actions, parse_gomod,  # noqa: E402
                         parse_npm, parse_npm_lock, parse_pyproject, parse_requirements, parse_yarn_lock, registry_mismatch,
                         url_hosts, yarn_name)
from scan_base import ScanError, base_ref, git, repo_files, root, touched  # noqa: E402

REASONS = ".agent/security/dependency-reasons.tsv"
NPM_LOCKS = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb")
PY_LOCKS = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock", "pylock.toml")
MANIFEST_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__"}
PUBLIC_HOSTS = {"registry.npmjs.org", "registry.yarnpkg.com", "pypi.org", "files.pythonhosted.org", "proxy.golang.org", "sum.golang.org"}
SOURCE_CONFIGS = {".npmrc", ".yarnrc", ".yarnrc.yml", "bunfig.toml", "uv.toml", "poetry.toml", "pip.conf", "pip.ini"}
HOST_FILES = set(NPM_LOCKS) | set(PY_LOCKS) | SOURCE_CONFIGS
TRUSTED_ACTION_OWNERS = {"actions", "github"}
SHA = re.compile(r"^[0-9a-f]{40}$")
WEAK_REASON = re.compile(r"^(needed|required|dependency|deps?|todo|tbd|fix|update|n/?a|-+|\.+)$", re.IGNORECASE)


def show(rev: str, path: str) -> str:
    return git("show", f"{rev}:{path}", check=False)


def read(path: str) -> str:
    """Never empty for a file that has content: one bad byte must not hide a manifest."""
    try:
        return Path(path).read_bytes().decode("utf-8", "replace")
    except OSError:
        return ""


def sibling(path: str, name: str) -> str:
    parent = PurePosixPath(path).parent
    return name if parent.as_posix() == "." else f"{parent}/{name}"


def lock_upwards(path: str, names: tuple[str, ...], present: set[str]) -> str | None:
    folder = PurePosixPath(path).parent
    for level in [folder, *folder.parents]:
        for lock in names:
            candidate = lock if level.as_posix() == "." else f"{level}/{lock}"
            if candidate in present:
                return candidate
    return None


def py_lock(path: str, present: set[str]) -> str | None:
    folder = PurePosixPath(path).parent.as_posix()
    beside = [p for p in present if PurePosixPath(p).parent.as_posix() == folder and is_requirements(p)]
    return lock_upwards(path, PY_LOCKS, present) or (sorted(beside)[0] if beside else None)


def direct_source(spec: str) -> bool:
    return spec.lstrip().startswith("@") or any(f'"{key}"' in spec for key in ("git", "url", "path"))


def is_workflow(path: str) -> bool:
    p = PurePosixPath(path)
    if p.suffix not in (".yml", ".yaml"):
        return False
    return p.parent.as_posix() == ".github/workflows" or (path.startswith(".github/actions/") and p.stem == "action")


def load_reasons(text: str) -> tuple[dict[tuple[str, str], str], list[str]]:
    reasons, problems = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 3 or not all(p.strip() for p in parts):
            problems.append(f"{REASONS}:{number}: use ecosystem<TAB>name<TAB>reason.")
            continue
        eco, name, reason = (p.strip() for p in parts)
        if len(reason) < 20 or WEAK_REASON.match(reason):
            problems.append(f"{REASONS}:{number}: the reason for {name} is too thin. Say what it does that the code and current packages cannot.")
            continue
        reasons[(eco, norm_py(name) if eco == "pypi" else name)] = reason
    return reasons, problems


class Gate:
    def __init__(self, base: str):
        self.base = base
        self.present = set(repo_files(MANIFEST_SKIP))
        self.touched = touched(base)
        self.reasons, self.problems = load_reasons(read(REASONS))
        self.accepted: list[str] = []

    def before(self, path: str) -> str:
        return show(self.base, path)

    def after(self, path: str) -> str:
        return read(path) if path in self.present else ""

    def need(self, eco: str, name: str, path: str, what: str) -> None:
        if (eco, name) in self.reasons:
            self.accepted.append(f"{eco} {name}: {self.reasons[(eco, name)]}")
        else:
            self.problems.append(f"{path}: {what} {name} has no reason. Add '{eco}<TAB>{name}<TAB>why it is needed' to {REASONS}, or use what the project already has.")

    def new_or_changed(self, eco: str, path: str, old: dict, new: dict, what: str) -> None:
        for name in sorted(k for k in new if old.get(k) != new[k]):
            self.need(eco, name, path, what)

    def lock_follows(self, path: str, old: dict, new: dict, lock: str | None) -> None:
        if old != new and new and lock and lock not in self.touched:
            self.problems.append(f"{path}: dependencies changed but {lock} did not. Regenerate the lockfile and commit it.")

    def registries(self) -> set[str]:
        return {"registry.npmjs.org", "registry.yarnpkg.com"} | {name for (eco, name) in self.reasons if eco == "package-host"}

    def waived(self, path: str) -> bool:
        return ("no-lockfile", path) in self.reasons

    def npm(self, path: str) -> None:
        old, new = parse_npm(self.before(path), path), parse_npm(self.after(path), path)
        lock = lock_upwards(path, NPM_LOCKS, self.present)
        if new["deps"] and not lock and not self.waived(path):
            self.problems.append(f"{path}: no lockfile. Commit package-lock.json (npm install) and install with npm ci.")
        self.lock_follows(path, old, new, lock)
        for name in sorted(set(new["deps"]) - set(old["deps"])):
            self.need("npm", name, path, "new npm dependency")
        for name in sorted(n for n in new["deps"] if n in old["deps"] and old["deps"][n] != new["deps"][n] and non_registry(new["deps"][n])):
            self.need("npm", name, path, f"npm dependency now from outside the registry ({new['deps'][name]})")
        self.new_or_changed("npm-override", path, old["overrides"], new["overrides"], "new or changed npm override")

    def hosts(self, path: str) -> None:
        old = url_hosts(show(self.base, path))
        new = url_hosts(read(path)) if path in self.present else set()
        if PurePosixPath(path).name in ("package-lock.json", "npm-shrinkwrap.json"):
            old = {h for e in parse_npm_lock(show(self.base, path), path).values() for h in url_hosts(e["resolved"])}
            new = {h for e in parse_npm_lock(self.after(path), path).values() for h in url_hosts(e["resolved"])}
        for host in sorted(new - old - PUBLIC_HOSTS):
            self.need("package-host", host, path, "new package host")

    def npm_lock(self, path: str) -> None:
        old, new = parse_npm_lock(self.before(path), path), parse_npm_lock(self.after(path), path)
        for key in sorted(new):
            entry, before, name = new[key], old.get(key, {}), key.rsplit("node_modules/", 1)[-1]
            resolved = entry["resolved"]
            if resolved and resolved != before.get("resolved") and registry_mismatch(entry["name"], resolved, self.registries()):
                self.need("npm-source", name, path, f"lockfile entry now resolved outside the registry or to another package ({resolved.split('?')[0][:120]}) for")
            if before and before.get("version") == entry["version"] and before.get("integrity") and before.get("integrity") != entry["integrity"]:
                self.need("npm-integrity", name, path, f"same version {entry['version']} with a different integrity hash for")
            if entry["script"] and not before.get("script"):
                self.need("npm-install-script", name, path, "new package with an install script")

    def yarn_lock(self, path: str) -> None:
        old, new = parse_yarn_lock(self.before(path)), parse_yarn_lock(self.after(path))
        for key in sorted(new):
            name, resolved = yarn_name(key), new[key]
            if resolved != old.get(key) and registry_mismatch(name, resolved.split("#", 1)[0], self.registries()):
                self.need("npm-source", name, path, f"lockfile entry now resolved outside the registry or to another package ({resolved.split('#')[0][:120]}) for")

    def requirements(self, path: str) -> None:
        old, new = parse_requirements(self.before(path)), parse_requirements(self.after(path))
        p = PurePosixPath(path)
        compiled = p.suffix == ".in" and sibling(path, f"{p.stem}.txt") in self.present
        for entry in [] if compiled else new["unpinned"]:
            self.problems.append(f"{path}: '{entry}' is not pinned. Pin it with == to an exact version from the registry.")
        for name in sorted(set(new["deps"]) - set(old["deps"])):
            self.need("pypi", name, path, "new pypi dependency")
        for source in sorted(new["sources"] - old["sources"]):
            self.need("pypi-index", source, path, "new package index")

    def pyproject(self, path: str) -> None:
        old, new = parse_pyproject(self.before(path), path), parse_pyproject(self.after(path), path)
        lock = py_lock(path, self.present)
        if new["deps"] and not lock and not self.waived(path):
            self.problems.append(f"{path}: no lockfile. Commit uv.lock, poetry.lock or a pinned requirements.txt.")
        self.lock_follows(path, old["deps"], new["deps"], lock)
        for name in sorted(set(new["deps"]) - set(old["deps"])):
            self.need("pypi", name, path, "new pypi dependency")
        for name in sorted(n for n in new["deps"] if n in old["deps"] and old["deps"][n] != new["deps"][n] and direct_source(new["deps"][n])):
            self.need("pypi-source", name, path, f"pypi dependency now from outside the index ({new['deps'][name][:80]})")
        self.new_or_changed("pypi-source", path, old["sources"], new["sources"], "new or changed package source")

    def gomod(self, path: str) -> None:
        old, new = parse_gomod(self.before(path)), parse_gomod(self.after(path))
        go_sum = sibling(path, "go.sum")
        if new["deps"] and go_sum not in self.present and not self.waived(path):
            self.problems.append(f"{path}: no go.sum. Run go mod tidy and commit go.sum.")
        self.lock_follows(path, old["deps"], new["deps"], go_sum if go_sum in self.present else None)
        for name in sorted(set(new["deps"]) - set(old["deps"])):
            self.need("go", name, path, "new go dependency")
        self.new_or_changed("go-replace", path, old["replaces"], new["replaces"], "new or changed go replace of")

    def actions(self, path: str) -> None:
        old, new = parse_actions(self.before(path)), parse_actions(self.after(path))
        for ref in sorted(new - old):
            if ref.startswith("docker://"):
                if "@sha256:" not in ref:
                    self.problems.append(f"{path}: {ref} is not pinned. Pin container images by digest (image@sha256:...).")
                name = ref.split("@", 1)[0].rsplit(":", 1)[0] if ref.count(":") > 1 else ref.split("@", 1)[0]
                if name not in {r.split("@", 1)[0].rsplit(":", 1)[0] for r in old}:
                    self.need("actions", name, path, "new container image")
                continue
            if ref.split("/", 1)[0].lower() in TRUSTED_ACTION_OWNERS:
                continue
            if not SHA.match(ref.rsplit("@", 1)[-1]):
                self.problems.append(f"{path}: {ref} is not pinned. Pin third-party actions to a full commit SHA (owner/repo@<40 hex> # vX).")
            name = "/".join(ref.split("@", 1)[0].split("/")[:2])
            if name not in {"/".join(r.split("@", 1)[0].split("/")[:2]) for r in old}:
                self.need("actions", name, path, "new third-party action")

    def requirement_files(self, paths: list[str]) -> list[str]:
        found, queue = set(), [p for p in paths if is_requirements(p)]
        while queue:
            path = queue.pop()
            if path in found:
                continue
            found.add(path)
            for include in parse_requirements(self.after(path))["includes"] + parse_requirements(self.before(path))["includes"]:
                target = (PurePosixPath(path).parent / include).as_posix()
                queue.append(os.path.normpath(target))
        return sorted(found)

    def run(self) -> None:
        paths = sorted(self.present | {p for p in self.touched if not MANIFEST_SKIP.intersection(PurePosixPath(p).parts[:-1])})
        for path in paths:
            name = PurePosixPath(path).name
            if name == "package.json":
                self.npm(path)
            elif name in ("package-lock.json", "npm-shrinkwrap.json"):
                self.npm_lock(path)
            elif name == "yarn.lock":
                self.yarn_lock(path)
            elif name == "pyproject.toml":
                self.pyproject(path)
            elif name == "go.mod":
                self.gomod(path)
            elif is_workflow(path):
                self.actions(path)
            if name in HOST_FILES:
                self.hosts(path)
        for path in self.requirement_files(paths):
            self.requirements(path)


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        os.chdir(root())
        base, label = base_ref()
        gate = Gate(base)
        gate.run()
    except (ScanError, ParseError) as err:
        print(f"supply-chain: {err}")
        return 1
    for line in dict.fromkeys(gate.accepted):
        print(f"new dependency with a reason: {line}")
    for line in gate.problems:
        print(line)
    if gate.problems:
        print(f"supply-chain: {len(gate.problems)} problem(s) against {label}")
        return 1
    print(f"supply-chain: lockfiles pinned, no unexplained new dependencies against {label}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
