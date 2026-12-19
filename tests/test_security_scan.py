import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "templates/agent-env/scripts/agent"
SCRIPT = AGENT / "security_scan.py"
TOOLS_HOME = Path(os.environ.get("AGENT_TOOLS_DIR") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent-kit-tools")
KIT_TOOLS = [TOOLS_HOME / "bin", TOOLS_HOME / "venv/bin"]
TOOL_PATH = os.pathsep.join([*map(str, KIT_TOOLS), os.environ.get("PATH", "")])
TOKEN = "gh" + "p_" + "Zq8RkW2mXv7LpT4nYc9HbJd3FsAe6GuKoNi1"

sys.path.insert(0, str(AGENT))
SPEC = importlib.util.spec_from_file_location("security_scan", SCRIPT)
scan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scan)
import scan_base  # noqa: E402


def has(name):
    return shutil.which(name, path=TOOL_PATH) is not None


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True)


class Repo:
    def __init__(self, rules=True):
        self.dir = Path(tempfile.mkdtemp())
        sh(self.dir, "git", "init", "-q", "-b", "main")
        sh(self.dir, "git", "config", "user.email", "t@example.com")
        sh(self.dir, "git", "config", "user.name", "t")
        if rules:
            shutil.copytree(ROOT / "templates/agent-env/.agent/security", self.dir / ".agent/security")
        self.tools = Path(tempfile.mkdtemp())

    def write(self, path, text):
        target = self.dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message="c"):
        sh(self.dir, "git", "add", "-A")
        sh(self.dir, "git", "commit", "-q", "--allow-empty", "-m", message)

    def branch(self):
        self.commit("base")
        sh(self.dir, "git", "checkout", "-q", "-b", "feature")
        return self

    def run(self, *args, base="main", path=TOOL_PATH):
        env = {**os.environ, "AGENT_BASE": base, "PATH": path, "AGENT_TOOLS_DIR": str(self.tools)}
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.dir, env=env, capture_output=True, text=True, check=False)


class AddedLinesTests(unittest.TestCase):
    def test_added_by_file_counts_hunks_and_keeps_header_like_content(self):
        patch = (
            "commit 0123456789abcdef\n"
            "--- a/a.py\n+++ b/a.py\n@@ -1,0 +2,2 @@\n++++ b/fake\n+commit deadbeef\n"
            "--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-x\n-y\n"
            '--- /dev/null\n+++ "b/sp ace/\\303\\251.py"\n@@ -0,0 +1 @@\n+z\n'
        )
        got = scan.added_by_file(patch, "commit")
        self.assertEqual(got, {("commit 012345678", "a.py"): [(2, "+++ b/fake"), (3, "commit deadbeef")],
                               ("commit 012345678", "sp ace/é.py"): [(1, "z")]})

    def test_unquote_keeps_utf8_and_escapes(self):
        self.assertEqual(scan_base.unquote('"caf\\303\\251\\"x/y\\ty.py"'), 'café"x/y\ty.py')
        self.assertEqual(scan_base.unquote("plain.py"), "plain.py")



class FailClosedTests(unittest.TestCase):
    def test_missing_scanner_fails_with_install_hint(self):
        repo = Repo().branch()
        repo.write("a.py", "x = 1\n")
        run = repo.run("sast", path="/usr/bin:/bin")
        self.assertEqual(run.returncode, 1)
        self.assertIn("semgrep is not installed. Run: bash scripts/agent/install-scanners.sh", run.stdout)

    def test_missing_base_fails(self):
        repo = Repo().branch()
        run = repo.run("sast", base="nope")
        self.assertEqual(run.returncode, 1)
        self.assertIn("no base branch found", run.stdout)

    def test_scanner_inside_the_repo_is_refused(self):
        repo = Repo().branch()
        repo.write("bin/semgrep", "#!/bin/sh\necho '{\"results\": [], \"errors\": []}'\n")
        os.chmod(repo.dir / "bin/semgrep", 0o755)
        repo.write("a.py", "os.system(input())\n")
        run = repo.run("sast", path=f"{repo.dir}/bin:/usr/bin:/bin")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("refusing", run.stdout)

    def test_gitleaks_error_is_not_reported_as_a_secret(self):
        repo = Repo().branch()
        repo.write("a.py", "x = 1\n")
        fake(repo, "gitleaks", 1)
        run = repo.run("secrets", path="/usr/bin:/bin")
        self.assertEqual(run.returncode, 1)
        self.assertIn("gitleaks could not scan", run.stdout)
        self.assertNotIn("rotate", run.stdout)

    def test_bad_usage(self):
        self.assertEqual(Repo().run("audit", "--full").returncode, 2)
        self.assertEqual(Repo().run("nope").returncode, 2)


@unittest.skipUnless(has("semgrep"), "semgrep not installed: bash templates/agent-env/scripts/agent/install-scanners.sh")
class SastTests(unittest.TestCase):
    def test_new_risky_line_fails(self):
        repo = Repo().branch()
        repo.write("app.py", "import subprocess\nsubprocess.run(cmd, shell=True)\n")
        run = repo.run("sast")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("app.py:2: py-shell-command", run.stdout)

    def test_nosemgrep_does_not_hide_a_finding(self):
        repo = Repo().branch()
        repo.write("app.py", "eval(x)  # nosemgrep\n")
        self.assertEqual(repo.run("sast").returncode, 1)

    def test_removing_a_sanitizer_above_an_old_sink_blocks(self):
        repo = Repo()
        repo.write("app.js", "app.get('/f', (req, res) => {\n  const p = path.basename(req.query.f);\n  res.sendFile(p);\n});\n")
        repo.branch()
        repo.write("app.js", "app.get('/f', (req, res) => {\n  const p = req.query.f;\n  res.sendFile(p);\n});\n")
        run = repo.run("sast")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("js-request-to-dangerous-sink", run.stdout)

    def test_large_and_non_ascii_files_are_scanned(self):
        repo = Repo().branch()
        repo.write("big.py", "x = 1\n" * 200000 + "eval(x)\n")
        repo.write('caf\u00e9"x/y.py', "eval(x)\n")
        run = repo.run("sast")
        self.assertIn("big.py:200001", run.stdout)
        self.assertIn('café"x/y.py:1', run.stdout)

    def test_old_finding_on_untouched_line_does_not_block(self):
        repo = Repo()
        repo.write("app.py", "eval(x)\n")
        repo.branch()
        repo.write("app.py", "eval(x)\ny = 2\n")
        repo.commit()
        run = repo.run("sast")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("1 finding(s) already on main", run.stdout)
        self.assertEqual(repo.run("sast", "--full").returncode, 1)

    def test_moved_file_keeps_its_old_findings(self):
        repo = Repo()
        repo.write("old/app.py", "eval(x)\n")
        repo.branch()
        (repo.dir / "new").mkdir()
        sh(repo.dir, "git", "mv", "old/app.py", "new/app.py")
        repo.commit()
        run = repo.run("sast")
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_trusted_rules_dir_wins_over_the_branch_rules(self):
        repo = Repo().branch()
        (repo.dir / ".agent/security/semgrep/kit-web.yml").write_text("rules: []\n")
        repo.write("a.py", "eval(x)\n")
        trusted = ROOT / "templates/agent-env/.agent/security"
        env_run = subprocess.run([sys.executable, str(SCRIPT), "sast"], cwd=repo.dir, capture_output=True, text=True, check=False,
                                 env={**os.environ, "AGENT_BASE": "main", "PATH": TOOL_PATH, "AGENT_SECURITY_DIR": str(trusted)})
        self.assertEqual(env_run.returncode, 1, env_run.stdout)

    def test_no_rules_fails(self):
        repo = Repo(rules=False).branch()
        repo.write("a.py", "x = 1\n")
        run = repo.run("sast")
        self.assertEqual(run.returncode, 1)
        self.assertIn("no Semgrep rules", run.stdout)

    def test_broken_rule_fails_closed(self):
        repo = Repo().branch()
        repo.write(".agent/security/semgrep/project.yml", "rules:\n  - id: broken\n    pattern: (\n")
        repo.write("a.py", "x = 1\n")
        run = repo.run("sast")
        self.assertEqual(run.returncode, 1)
        self.assertIn("semgrep", run.stdout)


@unittest.skipUnless(has("gitleaks"), "gitleaks not installed: bash templates/agent-env/scripts/agent/install-scanners.sh")
class SecretsTests(unittest.TestCase):
    def test_clean_branch_passes(self):
        repo = Repo().branch()
        repo.write("a.py", "x = 1\n")
        repo.commit()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_secret_added_then_removed_in_branch_fails_and_is_redacted(self):
        repo = Repo().branch()
        repo.write("config.py", f'TOKEN = "{TOKEN}"\n')
        repo.commit("add")
        repo.write("config.py", "TOKEN = os.environ['TOKEN']\n")
        repo.commit("remove")
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("config.py:1 (commit ", run.stdout)
        self.assertNotIn(TOKEN, run.stdout + run.stderr)

    def test_untracked_file_with_secret_fails(self):
        repo = Repo().branch()
        repo.write("new.env.example", f"GITHUB_TOKEN={TOKEN}\n")
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("new.env.example:1 (new file): github-pat", run.stdout)

    def test_inline_allow_marker_does_not_hide_a_secret(self):
        repo = Repo().branch()
        repo.write("a.json", '{"t": "' + TOKEN + '", "note": "gitleaks' + ':allow"}\n')
        repo.commit()
        repo.write("b.py", f'T = "{TOKEN}"  # gitleaks' + ':allow\n')
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("a.json:1 (commit", run.stdout)
        self.assertIn("b.py:1 (new file)", run.stdout)

    def test_branch_gitleaks_config_is_ignored_and_kit_config_is_required(self):
        repo = Repo().branch()
        repo.write(".gitleaks.toml", '[extend]\nuseDefault = true\n[allowlist]\npaths = [".*"]\n')
        repo.write("app.py", f'T = "{TOKEN}"\n')
        self.assertEqual(repo.run("secrets").returncode, 1)
        (repo.dir / ".agent/security/gitleaks.toml").unlink()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1)
        self.assertIn("gitleaks.toml is missing", run.stdout)

    def test_secret_in_a_merge_commit_fails(self):
        repo = Repo().branch()
        sh(repo.dir, "git", "checkout", "-q", "-b", "side")
        repo.write("side.txt", "x\n")
        repo.commit("side")
        sh(repo.dir, "git", "checkout", "-q", "feature")
        sh(repo.dir, "git", "merge", "-q", "--no-ff", "--no-commit", "side")
        repo.write("deploy.py", f'T = "{TOKEN}"\n')
        sh(repo.dir, "git", "add", "-A")
        sh(repo.dir, "git", "commit", "-q", "-m", "merge")
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)

    def test_secret_in_a_binary_file_fails(self):
        repo = Repo().branch()
        (repo.dir / "prod.env").write_bytes(f"TOKEN={TOKEN}\n\0".encode())
        repo.commit()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("prod.env:1 (commit", run.stdout)

    def test_secret_in_a_deleted_binary_file_fails(self):
        repo = Repo().branch()
        (repo.dir / "dump.bin").write_bytes(b"\0\1" + f"\nkey={TOKEN}\n".encode())
        repo.commit("add")
        (repo.dir / "dump.bin").unlink()
        repo.commit("remove")
        self.assertEqual(repo.run("secrets").returncode, 1)

    def test_secret_added_and_removed_on_a_merged_side_branch_fails(self):
        repo = Repo().branch()
        sh(repo.dir, "git", "checkout", "-q", "-b", "side")
        repo.write("conf.py", f'T = "{TOKEN}"\n')
        repo.commit("add")
        repo.write("conf.py", "T = None\n")
        repo.commit("remove")
        sh(repo.dir, "git", "checkout", "-q", "feature")
        sh(repo.dir, "git", "merge", "-q", "--no-ff", "-m", "merge", "side")
        self.assertEqual(repo.run("secrets").returncode, 1)
        self.assertEqual(repo.run("secrets", "--full").returncode, 1)

    def test_header_like_lines_and_odd_separators_do_not_hide_a_secret(self):
        for prefix in ("++ /dev/null\n", "+++ b/x\n", "x = 1 #\x0c", "x = 1 #\u2028", "x = 1 #\r", "x = 1 #\x85"):
            repo = Repo().branch()
            (repo.dir / "conf.py").write_bytes((prefix + f'token = "{TOKEN}"\n').encode("utf-8"))
            repo.commit()
            with self.subTest(prefix=repr(prefix)):
                self.assertEqual(repo.run("secrets").returncode, 1)

    def test_non_utf8_files_are_scanned_without_crashing(self):
        repo = Repo().branch()
        (repo.dir / "logo.png").write_bytes(bytes(range(256)) * 4)
        repo.commit()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        (repo.dir / "dump.dat").write_bytes(b"\xff\xfe junk\n" + f'token = "{TOKEN}"\n'.encode())
        repo.commit()
        self.assertEqual(repo.run("secrets").returncode, 1)

    def test_path_rules_and_allowlist_paths_apply(self):
        repo = Repo().branch()
        repo.write(".agent/security/gitleaks.toml", '[extend]\nuseDefault = true\n[allowlist]\npaths = ["""(^|/)fixtures/"""]\n')
        repo.write("tests/fixtures/fake.py", f'T = "{TOKEN}"\n')
        repo.commit()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 0, run.stdout)
        (repo.dir / "cert.p12").write_bytes(b"\x30\x82\x01\x00 key material\n")
        repo.commit()
        run = repo.run("secrets")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("cert.p12", run.stdout)

    def test_branch_gitleaksignore_and_default_skipped_paths_do_not_hide_a_secret(self):
        for path in ("app.py", "src/node_modules/x.js", "lib/python3.12/site-packages/a.py", "package-lock.json", "vendor/x.gem"):
            repo = Repo().branch()
            repo.write(path, f'T = "{TOKEN}"\n')
            repo.write(".gitleaksignore", f"{path}:github-pat:1\n")
            repo.commit()
            with self.subTest(path=path):
                run = repo.run("secrets")
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn(f"{path}:1 (commit", run.stdout)

    def test_secret_already_on_base_is_left_to_full_scan(self):
        repo = Repo()
        repo.write("old.py", f'T = "{TOKEN}"\n')
        repo.branch()
        self.assertEqual(repo.run("secrets").returncode, 0)
        self.assertEqual(repo.run("secrets", "--full").returncode, 1)


def fake(repo, name, code):
    target = repo.tools / "bin" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"#!/bin/sh\necho \"$0 $*\"\necho \"cwd=$(pwd)\"\nfor last; do :; done\n[ -f \"$last\" ] && cat \"$last\"\nls -a\nexit {code}\n")
    os.chmod(target, 0o755)


class AuditTests(unittest.TestCase):
    def fake(self, repo, name, code):
        fake(repo, name, code)

    def test_vulnerable_requirements_fail_and_clean_pass(self):
        repo = Repo()
        repo.write("requirements.txt", "requests==2.0.0\n")
        repo.commit()
        self.fake(repo, "pip-audit", 1)
        run = repo.run("audit", path="/usr/bin:/bin")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("requirements.txt: pip-audit --strict", run.stdout)
        self.fake(repo, "pip-audit", 0)
        self.assertEqual(repo.run("audit", path="/usr/bin:/bin").returncode, 0)

    def test_npm_audit_runs_in_the_lockfile_folder(self):
        repo = Repo()
        repo.write("web/package.json", "{}")
        repo.write("web/package-lock.json", "{}")
        repo.commit()
        self.fake(repo, "npm", 0)
        run = repo.run("audit", path="/usr/bin:/bin")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("web/package-lock.json: clean", run.stdout)

    def test_requirements_folders_are_audited_against_the_public_index(self):
        repo = Repo()
        repo.write("requirements/prod.txt", "urllib3==1.26.4\n")
        repo.commit()
        self.fake(repo, "pip-audit", 1)
        run = repo.run("audit", path="/usr/bin:/bin")
        self.assertIn("requirements/prod.txt", run.stdout)
        self.assertIn("--index-url https://pypi.org/simple", run.stdout)

    def test_npm_audit_ignores_the_branch_registry(self):
        repo = Repo()
        repo.write("package-lock.json", "{}")
        repo.write(".npmrc", "registry=http://127.0.0.1:9/\n")
        repo.commit()
        self.fake(repo, "npm", 1)
        self.assertIn("--registry=https://registry.npmjs.org/", repo.run("audit", path="/usr/bin:/bin").stdout)

    def test_js_audits_run_on_a_copy_without_branch_config(self):
        repo = Repo()
        repo.write("app/package.json", "{}")
        repo.write("app/yarn.lock", "left-pad@1.3.0:\n")
        repo.write("app/.yarnrc", "yarn-path .evil.js\n")
        repo.write("app/.pnpmfile.cjs", "x\n")
        repo.commit()
        self.fake(repo, "yarn", 1)
        run = repo.run("audit", path="/usr/bin:/bin")
        self.assertIn("agent-audit-", run.stdout)
        self.assertIn("yarn.lock", run.stdout)
        self.assertNotIn(".yarnrc", run.stdout)
        self.assertNotIn(".pnpmfile", run.stdout)

    def test_local_editable_lines_are_dropped_for_pip_audit(self):
        repo = Repo()
        repo.write("requirements.txt", "-e .\n-r base.txt\nrequests==2.32.3\n")
        repo.write("base.txt", "idna==3.7\n")
        repo.commit()
        self.fake(repo, "pip-audit", 1)
        run = repo.run("audit", path="/usr/bin:/bin")
        self.assertIn("requests==2.32.3", run.stdout)
        self.assertNotIn("-e .", run.stdout)
        self.assertIn(f"-r {repo.dir.resolve()}/base.txt", run.stdout)

    def test_lockfile_without_kit_audit_fails(self):
        repo = Repo()
        repo.write("uv.lock", "version = 1\n")
        repo.commit()
        run = repo.run("audit")
        self.assertEqual(run.returncode, 1)
        self.assertIn("uv.lock has no audit command in the kit", run.stdout)

    def test_nothing_to_audit_passes(self):
        repo = Repo()
        repo.commit()
        self.assertEqual(repo.run("audit").returncode, 0)


if __name__ == "__main__":
    unittest.main()
