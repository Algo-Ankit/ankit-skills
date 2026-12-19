"""Security scans for agent-check (KIT-07). Each command fails closed: a
missing scanner, an unknown base or a scanner error is a failure, not a pass.

usage: security_scan.py secrets [--full]   gitleaks on every line the branch adds: commits, merges, binaries, uncommitted
       security_scan.py sast [--full]      Semgrep rules in .agent/security/semgrep/: findings the branch adds
       security_scan.py audit              known vulnerabilities in locked dependencies

The base is AGENT_BASE, else origin/HEAD, main or master. --full scans the
whole repo and its history instead of the branch.
"""
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dep_parsers import LOCAL_EDITABLE, is_requirements, logical_lines, option  # noqa: E402
from scan_base import HUNK, ScanError, base_ref, git, repo_files, root, security_dir, tool, touched, unquote, untracked  # noqa: E402

LEAK_EXIT = 3
COPY = ".agent-scan-copy"
BATCH = 400
ALLOW_MARKER = re.compile("gitleaks" + ":allow", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def run(cmd: list[str], cwd: str | None = None, stdin: str | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "SEMGREP_ENABLE_VERSION_CHECK": "0", "SEMGREP_SEND_METRICS": "off", **(env or {})}
    return subprocess.run(cmd, cwd=cwd, input=stdin, env=env, capture_output=True, text=True, check=False)


def lines_of(text: str) -> list[str]:
    """Split on newline only: str.splitlines() also breaks on form feeds and Unicode separators."""
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return [p[:-1] if p.endswith("\r") else p for p in parts]


def added_by_file(patch: str, origin: str) -> dict[tuple[str, str], list[tuple[int, str]]]:
    """(origin, path) -> [(line number, text)] for lines a -U0 patch adds. Hunk sizes are counted, so a
    line whose own text looks like a header ('+++ x', 'commit x') stays content."""
    out: dict[tuple[str, str], list[tuple[int, str]]] = {}
    commit, path, old_left, new_left, number = origin, None, 0, 0, 0
    for line in lines_of(patch):
        if old_left or new_left:
            if line.startswith("-"):
                old_left -= 1
            elif line.startswith("+"):
                new_left -= 1
                if path is not None:
                    out.setdefault((commit, path), []).append((number, line[1:]))
                number += 1
            continue
        if line.startswith("commit ") and len(line.split()) == 2:
            commit = f"commit {line.split()[1][:9]}"
        elif line.startswith("+++ "):
            target = unquote(line[4:].rstrip("\t"))
            path = None if target == "/dev/null" else target[2:]
        elif match := HUNK.match(line):
            old_left = int(match[1] if match[1] is not None else 1)
            number, new_left = int(match[2]), int(match[3] if match[3] is not None else 1)
    return out


def new_files() -> dict[tuple[str, str], list[tuple[int, str]]]:
    out = {}
    for path in untracked():
        try:
            text = Path(path).read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        out[("new file", path)] = list(enumerate(lines_of(text), 1))
    return out


def allowed_paths(config: Path) -> list[re.Pattern]:
    """The path patterns a human allowed in the kit config's [allowlist] or [[allowlists]]."""
    try:
        data = tomllib.loads(config.read_text())
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise ScanError(f"{config} is not valid TOML: {err}") from err
    lists = [data.get("allowlist", {})] + list(data.get("allowlists", []))
    return [re.compile(p) for item in lists if isinstance(item, dict) for p in item.get("paths", [])]


def gitleaks_dir(gitleaks: str, config: Path, folder: Path, scratch: Path, name: str) -> list[dict]:
    report = scratch / f"{name}.json"
    result = run([gitleaks, "dir", "--no-banner", "--redact", "--exit-code", str(LEAK_EXIT), "--config", str(config.resolve()),
                  "--gitleaks-ignore-path", str(scratch / "no-ignore"), "--report-format", "json", "--report-path", str(report), "."],
                 cwd=str(folder))
    if result.returncode not in (0, LEAK_EXIT):
        raise ScanError(f"gitleaks could not scan (exit {result.returncode}): {result.stderr.strip()[-800:]}")
    findings = json.loads(report.read_text() or "[]") if report.is_file() else []
    if result.returncode == LEAK_EXIT and not findings:
        raise ScanError("gitleaks reported a secret but wrote no report")
    return findings


def scan_mirror(gitleaks: str, config: Path, files: dict[tuple[str, str], list[tuple[int, str]]]) -> list[str]:
    """Scans each origin's added lines twice: at their real paths, so path rules and the kit config's
    allowlist apply, and under neutral names, so no path gitleaks skips by default (vendor folders,
    lockfiles, a branch's own .gitleaksignore) can hide a secret. The kit config's allowlist paths are
    applied to the neutral copies by their real path."""
    allowed, problems = allowed_paths(config), []
    with tempfile.TemporaryDirectory(prefix="agent-secrets-") as raw:
        scratch = Path(raw)
        (scratch / "no-ignore").mkdir()
        for index, origin in enumerate(sorted({o for o, _ in files})):
            tree, neutral, numbers, names = scratch / f"t{index}", scratch / f"n{index}", {}, {}
            neutral.mkdir()
            for (where, path), rows in files.items():
                target = (tree / path).resolve()
                if where != origin or not rows or tree.resolve() not in target.parents:
                    continue
                body = "\n".join(CONTROL.sub(" ", ALLOW_MARKER.sub("", text)) for _, text in rows) + "\n"
                if target.name.lower() == ".gitleaksignore":
                    target = target.with_name(target.name + COPY)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body)
                names[str(target.relative_to(tree.resolve()))] = path
                (neutral / f"f{len(numbers)}").write_text(body)
                names[f"f{len(numbers)}"] = path
                numbers[path] = [n for n, _ in rows]
            if not numbers:
                continue
            hits = [(f, False) for f in gitleaks_dir(gitleaks, config, tree, scratch, f"t{index}")]
            hits += [(f, True) for f in gitleaks_dir(gitleaks, config, neutral, scratch, f"n{index}")]
            for finding, is_copy in hits:
                path = names.get(finding.get("File", "").removeprefix("./"), finding.get("File", ""))
                if is_copy and any(p.search(path) for p in allowed):
                    continue
                rows, line = numbers.get(path, []), finding.get("StartLine", 0)
                real = rows[line - 1] if 0 < line <= len(rows) else line
                problems.append(f"{path}:{real} ({origin}): {finding.get('RuleID')}: a secret is committed. Remove it, rotate it, and load it from the environment.")
    return problems


def secrets(full: bool) -> int:
    """Scans every line the branch adds, in every commit (merges diffed against their first parent),
    uncommitted or new, with inline allow markers removed so no line can opt out."""
    gitleaks, config = tool("gitleaks"), security_dir() / "gitleaks.toml"
    if not config.is_file():
        raise ScanError(f"{config} is missing. Restore it from the kit; without it gitleaks would read a config the branch controls.")
    base, label = (None, "the whole history") if full else base_ref()
    plain = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--text", "-U0", "--src-prefix=a/", "--dst-prefix=b/"]
    log = git("log", "-p", "--diff-merges=first-parent", *plain, "--format=commit %H", "HEAD" if base is None else f"{base}..HEAD")
    files = {**added_by_file(log, "commit"), **added_by_file(git("diff", *plain, "HEAD"), "uncommitted"), **new_files()}
    count = sum(len(rows) for rows in files.values())
    problems = scan_mirror(gitleaks, config, files) if count else []
    problems = list(dict.fromkeys(problems))
    for problem in problems:
        print(f"secrets: {problem}")
    if problems:
        print(f"secrets: {len(problems)} secret(s) against {label}. A false positive is allowed only by a human, in the [allowlist] of {config}.")
        return 1
    print(f"secrets: no secrets in {count} added line(s) against {label}")
    return 0


def rule_configs() -> list[str]:
    rules = security_dir() / "semgrep"
    files = sorted(p.resolve() for p in rules.glob("*.y*ml") if p.suffix in (".yml", ".yaml"))
    if not files:
        raise ScanError(f"no Semgrep rules in {rules}/. Restore kit-web.yml from the kit.")
    return [arg for p in files for arg in ("--config", str(p))]


def semgrep(targets: list[str], cwd: str | None = None) -> list[dict]:
    exe, configs, results = tool("semgrep"), rule_configs(), []
    flags = ["scan", "--metrics=off", "--disable-version-check", "--disable-nosem", "--json", "--quiet",
             "--max-target-bytes=0", "--timeout=0"]
    for i in range(0, len(targets), BATCH):
        chunk = [f"./{t}" for t in targets[i:i + BATCH]]
        result = run([exe, *flags, *configs, *chunk], cwd=cwd)
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError as err:
            raise ScanError(f"semgrep failed (exit {result.returncode}): {result.stderr.strip()[-800:]}") from err
        fatal = [e.get("message", e.get("type", "")) for e in report.get("errors", [])
                 if e.get("level") == "error" or "Timeout" in str(e.get("type")) or "OutOfMemory" in str(e.get("type"))]
        if fatal or result.returncode not in (0, 1):
            raise ScanError("semgrep could not run the rules on every file: " + " | ".join(map(str, fatal))[-800:])
        results += report.get("results", [])
    return results


def fingerprints(results: list[dict], base_dir: Path) -> list[tuple]:
    out = []
    for result in results:
        path = result["path"][2:] if result["path"].startswith("./") else result["path"]
        try:
            data = (base_dir / path).read_bytes()
            snippet = data[result["start"]["offset"]:result["end"]["offset"]].decode("utf-8", "replace")
        except (OSError, KeyError):
            snippet = str(result["start"].get("line"))
        out.append((result["check_id"].rsplit(".", 1)[-1], path, " ".join(snippet.split())))
    return out


def new_findings(head: list[dict], base: list[dict], head_dir: Path, base_dir: Path) -> tuple[list[dict], int]:
    """Findings the branch adds: a head finding blocks unless the same rule matched the same code on the base."""
    seen = Counter(fingerprints(base, base_dir))
    keep, older = [], 0
    for result, key in zip(head, fingerprints(head, head_dir)):
        if seen[key] > 0:
            seen[key] -= 1
            older += 1
        else:
            keep.append({**result, "path": key[1]})
    return keep, older


def renamed_from(base: str) -> dict[str, str]:
    """new path -> old path for files the branch moved, so a moved file keeps its old findings."""
    fields = git("diff", "--find-renames", "--name-status", "-z", base).split("\0")
    out, i = {}, 0
    while i < len(fields) and fields[i]:
        if fields[i].startswith("R"):
            out[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            i += 2
    return out


def base_findings(base: str, targets: list[str]) -> tuple[list[dict], Path]:
    folder = Path(tempfile.mkdtemp(prefix="agent-sast-base-"))
    present, moved = [], renamed_from(base)
    for path in targets:
        blob = subprocess.run(["git", "show", f"{base}:{moved.get(path, path)}"], capture_output=True, check=False)
        if blob.returncode == 0:
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(blob.stdout)
            present.append(path)
    return (semgrep(present, cwd=str(folder)) if present else []), folder


def sast(full: bool) -> int:
    rule_configs()
    if full:
        targets, label, base = repo_files(), "the whole repo", None
    else:
        base, label = base_ref()
        targets = sorted(p for p in touched(base) if Path(p).is_file() and PurePosixPath(p).parts[0] != ".git")
    if not targets:
        print(f"sast: no changed files to scan against {label}")
        return 0
    head = semgrep(targets)
    before, base_dir = ([], None) if base is None else base_findings(base, targets)
    try:
        keep, older = new_findings(head, before, Path("."), base_dir or Path("."))
    finally:
        if base_dir is not None:
            shutil.rmtree(base_dir, ignore_errors=True)
    for result in keep:
        message = result["extra"]["message"].strip().splitlines()[0]
        print(f"{result['path']}:{result['start']['line']}: {result['check_id'].rsplit('.', 1)[-1]}: {message}")
    if older:
        print(f"sast: {older} finding(s) already on {label} are not blocking (run --full to list them)")
    if keep:
        print(f"sast: {len(keep)} new finding(s) against {label}")
        return 1
    print(f"sast: {len(targets)} file(s) scanned, no new findings against {label}")
    return 0


NPM_REGISTRY = "https://registry.npmjs.org/"
AUDIT_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__"}


def audit_jobs(paths: list[str]) -> list[tuple[str, list[str], str, str]]:
    """(path, command, folder, isolation). JS audits run on a scratch copy of the manifest and lockfile
    alone, so no .npmrc, .yarnrc, pnpmfile or yarn-path from the branch is read or run."""
    jobs = []
    for path in paths:
        folder, name = str(PurePosixPath(path).parent), PurePosixPath(path).name
        if name in ("package-lock.json", "npm-shrinkwrap.json"):
            jobs.append((path, ["npm", "audit", "--audit-level=high", f"--registry={NPM_REGISTRY}", "--strict-ssl=true"], folder, "js"))
        elif name == "pnpm-lock.yaml":
            jobs.append((path, ["pnpm", "audit", "--audit-level", "high", "--registry", NPM_REGISTRY, "--ignore-pnpmfile"], folder, "js"))
        elif name == "yarn.lock" and "__metadata:" not in Path(path).read_text(errors="replace")[:4000]:
            jobs.append((path, ["yarn", "audit", "--level", "high", "--registry", NPM_REGISTRY], folder, "js"))
        elif is_requirements(path) and name.endswith(".txt"):
            jobs.append((path, ["pip-audit", "--strict", "--progress-spinner", "off", "--disable-pip", "--no-deps",
                                "--index-url", "https://pypi.org/simple", "-r"], folder, "pip"))
        elif name == "pylock.toml":
            jobs.append((path, ["pip-audit", "--strict", "--progress-spinner", "off", "--locked", "."], folder, ""))
        elif name == "go.mod":
            jobs.append((path, ["govulncheck", "./..."], folder, ""))
        elif name in ("yarn.lock", "bun.lock", "bun.lockb", "uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock"):
            jobs.append((path, [], folder, ""))
    return jobs


def audit_requirements(path: str, folder: str, out: Path) -> str:
    """A copy pip-audit can read without pip: local editable installs dropped, includes made absolute."""
    lines = []
    for line in logical_lines(Path(path).read_text(errors="replace")):
        entry = line.strip()
        flag, value = option(entry) if entry.startswith("-") else ("", "")
        if flag in ("-e", "--editable") and LOCAL_EDITABLE.match(value):
            continue
        if flag in ("-r", "--requirement", "-c", "--constraint"):
            entry = f"{flag} {(Path(folder) / value).resolve()}"
        lines.append(entry)
    out.write_text("\n".join(lines) + "\n")
    return str(out)


def audit() -> int:
    jobs = audit_jobs(repo_files(AUDIT_SKIP))
    if not jobs:
        print("audit: no lockfiles or requirements to audit")
        return 0
    failed = 0
    for path, cmd, folder, isolation in jobs:
        if not cmd:
            print(f"audit: {path} has no audit command in the kit. Set deps-audit in .agent/checks to your tool's audit (for example uv export --frozen | pip-audit -r /dev/stdin).")
            failed = 1
            continue
        with tempfile.TemporaryDirectory(prefix="agent-audit-") as raw:
            scratch, cwd, args = Path(raw), folder, list(cmd)
            empty = scratch / "empty.rc"
            empty.write_text("")
            if isolation == "js":
                cwd = str(scratch / "project")
                Path(cwd).mkdir()
                for name in ("package.json", PurePosixPath(path).name):
                    source = Path(folder) / name
                    if source.is_file() and not source.is_symlink():
                        shutil.copyfile(source, Path(cwd) / name)
            elif isolation == "pip":
                args.append(audit_requirements(path, folder, scratch / "requirements.txt"))
            env = {"npm_config_userconfig": str(empty), "npm_config_globalconfig": str(empty), "YARN_IGNORE_PATH": "1",
                   "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly", "CGO_ENABLED": "0"}
            result = run([tool(args[0]), *args[1:]], cwd=cwd, env=env)
        if result.returncode != 0:
            print(f"audit: {path}: {' '.join(cmd)} failed (exit {result.returncode}): a vulnerable package, or the audit could not run. The output below says which.")
            print((result.stdout + result.stderr).strip()[-3000:])
            failed = 1
        else:
            print(f"audit: {path}: clean")
    return failed


def main(argv: list[str]) -> int:
    commands = {"secrets": secrets, "sast": sast, "audit": audit}
    if not argv or argv[0] not in commands or argv[1:] not in ([], ["--full"]) or (argv[0] == "audit" and argv[1:]):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        os.chdir(root())
        command = commands[argv[0]]
        return command() if argv[0] == "audit" else command("--full" in argv)
    except ScanError as err:
        print(f"{argv[0]}: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
