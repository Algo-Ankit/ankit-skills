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
from collections import Counter
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_base import HUNK, ScanError, base_ref, git, repo_files, root, tool, touched, unquote, untracked  # noqa: E402

RULES_DIR = Path(".agent/security/semgrep")
GITLEAKS_CONFIG = Path(".agent/security/gitleaks.toml")
LEAK_EXIT = 3
BATCH = 400
ALLOW_MARKER = re.compile("gitleaks" + ":allow", re.IGNORECASE)


def run(cmd: list[str], cwd: str | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "SEMGREP_ENABLE_VERSION_CHECK": "0", "SEMGREP_SEND_METRICS": "off"}
    return subprocess.run(cmd, cwd=cwd, input=stdin, env=env, capture_output=True, text=True, check=False)


def added_stream(patch: str, origin: str) -> list[tuple[str, str]]:
    """Added lines of a patch, each with where it came from: path:line (origin commit)."""
    out, commit, path, number = [], "", None, 0
    for line in patch.splitlines():
        if line.startswith("commit ") and len(line.split()) >= 2:
            commit = " " + line.split()[1][:9]
        elif line.startswith("+++ "):
            target = unquote(line[4:].rstrip("\t"))
            path = None if target == "/dev/null" else target[2:]
        elif path is not None and (match := HUNK.match(line)):
            number = int(match[1])
        elif path is not None and line.startswith("+"):
            out.append((line[1:], f"{path}:{number} ({origin}{commit})"))
            number += 1
    return out


def new_file_stream() -> list[tuple[str, str]]:
    out = []
    for path in untracked():
        try:
            text = Path(path).read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        out += [(line, f"{path}:{i} (new file)") for i, line in enumerate(text.splitlines(), 1)]
    return out


def secrets(full: bool) -> int:
    """Feeds every added line through gitleaks stdin with inline allow markers removed, so no line can opt out."""
    gitleaks = tool("gitleaks")
    if not GITLEAKS_CONFIG.is_file():
        raise ScanError(f"{GITLEAKS_CONFIG} is missing. Restore it from the kit; without it gitleaks would read a config the branch controls.")
    base, label = (None, "the whole history") if full else base_ref()
    plain = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--text", "-U0", "--src-prefix=a/", "--dst-prefix=b/"]
    log = git("log", "-p", "-m", "--first-parent", *plain, "--format=commit %H", "HEAD" if base is None else f"{base}..HEAD")
    stream = added_stream(log, "commit") + added_stream(git("diff", *plain, "HEAD"), "uncommitted") + new_file_stream()
    if not stream:
        print(f"secrets: nothing added against {label}")
        return 0
    text = "\n".join(ALLOW_MARKER.sub("", line) for line, _ in stream) + "\n"
    with tempfile.TemporaryDirectory(prefix="agent-secrets-") as folder:
        report = Path(folder) / "report.json"
        result = run([gitleaks, "stdin", "--no-banner", "--redact", "--exit-code", str(LEAK_EXIT), "--config", str(GITLEAKS_CONFIG),
                      "--gitleaks-ignore-path", folder, "--report-format", "json", "--report-path", str(report)], stdin=text)
        if result.returncode not in (0, LEAK_EXIT):
            raise ScanError(f"gitleaks could not scan (exit {result.returncode}): {result.stderr.strip()[-800:]}")
        findings = json.loads(report.read_text() or "[]") if report.is_file() else []
    if result.returncode == 0:
        print(f"secrets: no secrets in {len(stream)} added line(s) against {label}")
        return 0
    for finding in findings:
        where = stream[finding["StartLine"] - 1][1] if 0 < finding["StartLine"] <= len(stream) else "unknown line"
        print(f"secrets: {where}: {finding['RuleID']}: a secret is committed. Remove it, rotate it, and load it from the environment.")
    if not findings:
        print("secrets: gitleaks reported a secret but wrote no report")
    print(f"secrets: {max(len(findings), 1)} secret(s) against {label}. A false positive is allowed only by a human, in the [allowlist] of {GITLEAKS_CONFIG}.")
    return 1


def rule_configs() -> list[str]:
    files = sorted(p.resolve() for p in RULES_DIR.glob("*.y*ml") if p.suffix in (".yml", ".yaml"))
    if not files:
        raise ScanError(f"no Semgrep rules in {RULES_DIR}/. Restore kit-web.yml from the kit.")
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


def base_findings(base: str, targets: list[str]) -> tuple[list[dict], Path]:
    folder = Path(tempfile.mkdtemp(prefix="agent-sast-base-"))
    present = []
    for path in targets:
        blob = subprocess.run(["git", "show", f"{base}:{path}"], capture_output=True, check=False)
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


def audit_jobs(paths: list[str]) -> list[tuple[str, list[str], str]]:
    jobs, present = [], set(paths)
    for path in paths:
        folder, name = str(PurePosixPath(path).parent), PurePosixPath(path).name
        if name in ("package-lock.json", "npm-shrinkwrap.json"):
            jobs.append((path, ["npm", "audit", "--audit-level=high"], folder))
        elif name == "pnpm-lock.yaml":
            jobs.append((path, ["pnpm", "audit", "--audit-level", "high"], folder))
        elif name == "yarn.lock":
            berry = f"{folder}/.yarnrc.yml" if folder != "." else ".yarnrc.yml"
            cmd = ["yarn", "npm", "audit", "--severity", "high"] if berry in present else ["yarn", "audit", "--level", "high"]
            jobs.append((path, cmd, folder))
        elif name.startswith("requirements") and name.endswith(".txt"):
            jobs.append((path, ["pip-audit", "--strict", "--progress-spinner", "off", "-r", name], folder))
        elif name == "pylock.toml":
            jobs.append((path, ["pip-audit", "--strict", "--progress-spinner", "off", "--locked", "."], folder))
        elif name == "go.mod":
            jobs.append((path, ["govulncheck", "./..."], folder))
        elif name in ("bun.lock", "bun.lockb", "uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock"):
            jobs.append((path, [], folder))
    return jobs


def audit() -> int:
    jobs = audit_jobs(repo_files())
    if not jobs:
        print("audit: no lockfiles or requirements to audit")
        return 0
    failed = 0
    for path, cmd, folder in jobs:
        if not cmd:
            print(f"audit: {path} has no audit command in the kit. Set deps-audit in .agent/checks to your tool's audit (for example uv export --frozen | pip-audit -r /dev/stdin).")
            failed = 1
            continue
        result = run([tool(cmd[0]), *cmd[1:]], cwd=folder)
        if result.returncode != 0:
            print(f"audit: {path}: {' '.join(cmd)} failed (exit {result.returncode}). Upgrade the vulnerable package, or record why it cannot be reached in the tool's own ignore file with an expiry.")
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
