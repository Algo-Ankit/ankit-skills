"""Security scans for agent-check (KIT-07). Each command fails closed: a
missing scanner, an unknown base or a scanner error is a failure, not a pass.

usage: security_scan.py secrets [--full]   gitleaks on the branch's commits and uncommitted changes
       security_scan.py sast [--full]      Semgrep rules in .agent/security/semgrep/ on changed lines
       security_scan.py audit              known vulnerabilities in locked dependencies

The base is AGENT_BASE, else origin/HEAD, main or master. --full scans the
whole repo and its history instead of the branch.
"""
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_base import ScanError, base_commit, changes, git, repo_files, root, tool, untracked  # noqa: E402

RULES_DIR = Path(".agent/security/semgrep")
GITLEAKS_CONFIG = Path(".agent/security/gitleaks.toml")
BATCH = 400


def run(cmd: list[str], cwd: str | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "SEMGREP_ENABLE_VERSION_CHECK": "0", "SEMGREP_SEND_METRICS": "off"}
    return subprocess.run(cmd, cwd=cwd, input=stdin, env=env, capture_output=True, text=True, check=False)


def secrets(full: bool) -> int:
    gitleaks = tool("gitleaks")
    common = ["--no-banner", "--redact", "--exit-code", "1"]
    if GITLEAKS_CONFIG.is_file():
        common += ["--config", str(GITLEAKS_CONFIG)]
    history = ["git", *common, "."]
    if not full:
        base = base_commit()
        if git("rev-list", "--count", f"{base}..HEAD").strip() == "0":
            history = []
        else:
            history = ["git", *common, f"--log-opts={base}..HEAD", "."]
    diff = git("diff", "--no-ext-diff", "--no-color", "--no-textconv", "-U0", "HEAD")
    pending = "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
    for path in untracked():
        try:
            pending += f"\n+++ b/{path}\n" + Path(path).read_text(errors="replace")
        except OSError:
            continue
    found = 0
    for name, cmd, stdin in (("commits", history, None), ("uncommitted", ["stdin", *common], pending)):
        if not cmd or (stdin is not None and not stdin.strip()):
            continue
        result = run([gitleaks, *cmd], stdin=stdin)
        if result.returncode == 1:
            print(f"secrets: gitleaks found a secret in {name}. Remove it, rotate it, and load it from the environment.")
            print((result.stdout + result.stderr).strip()[-4000:])
            found = 1
        elif result.returncode != 0:
            raise ScanError(f"gitleaks failed on {name} (exit {result.returncode}): {result.stderr.strip()[-800:]}")
    if not found:
        print("secrets: no secrets in the branch's commits or uncommitted changes")
    return found


def rule_configs() -> list[str]:
    files = sorted(p for p in RULES_DIR.glob("*.y*ml") if p.suffix in (".yml", ".yaml"))
    if not files:
        raise ScanError(f"no Semgrep rules in {RULES_DIR}/. Restore kit-web.yml from the kit.")
    return [arg for p in files for arg in ("--config", str(p))]


def semgrep(targets: list[str]) -> list[dict]:
    exe, configs, results = tool("semgrep"), rule_configs(), []
    for i in range(0, len(targets), BATCH):
        chunk = [f"./{t}" for t in targets[i:i + BATCH]]
        result = run([exe, "scan", "--metrics=off", "--disable-version-check", "--json", "--quiet", *configs, *chunk])
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError as err:
            raise ScanError(f"semgrep failed (exit {result.returncode}): {result.stderr.strip()[-800:]}") from err
        errors = [e.get("message", "") for e in report.get("errors", []) if e.get("level") == "error"]
        if errors or result.returncode not in (0, 1):
            raise ScanError("semgrep could not run the rules: " + " | ".join(errors)[-800:])
        results += report.get("results", [])
    return results


def blocking(results: list[dict], added: dict[str, set[int]] | None) -> tuple[list[dict], int]:
    keep, older = [], 0
    for result in results:
        path = result["path"][2:] if result["path"].startswith("./") else result["path"]
        span = set(range(result["start"]["line"], result["end"]["line"] + 1))
        if added is None or span & added.get(path, set()):
            keep.append({**result, "path": path})
        else:
            older += 1
    return keep, older


def sast(full: bool) -> int:
    added = None if full else changes(base_commit())
    targets = repo_files() if full else sorted(p for p in added if Path(p).is_file())
    if not targets:
        print("sast: no changed files to scan")
        return 0
    keep, older = blocking(semgrep(targets), added)
    for result in keep:
        message = result["extra"]["message"].strip().splitlines()[0]
        print(f"{result['path']}:{result['start']['line']}: {result['check_id'].rsplit('.', 1)[-1]}: {message}")
    if older:
        print(f"sast: {older} older finding(s) in changed files are not on changed lines (not blocking; run --full to list them)")
    if keep:
        print(f"sast: {len(keep)} finding(s) on changed lines")
        return 1
    print(f"sast: {len(targets)} file(s) scanned, nothing on changed lines")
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
