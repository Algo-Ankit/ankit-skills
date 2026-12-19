import contextlib
import importlib.util
import json
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

AGENT = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent"
for name in ("mutants", "strength_profile", "mutation_runner", "report_runner", "test_strength"):
    spec = importlib.util.spec_from_file_location(name, AGENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
ts = sys.modules["test_strength"]
runner = sys.modules["mutation_runner"]

AGE = "def is_adult(age, ok):\n    if age >= 18 and ok:\n        return True\n"
GREP = "grep -q 'age >= 18' src/age.py"
PROFILE = f"runner: builtin\ntest-command: {GREP}\nsource: src/*\ninvariant: none\nboundary: src/api/*\n"


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True, capture_output=True)


TEMPLATE = {}


def setUpModule():
    TEMPLATE["dir"] = tempfile.TemporaryDirectory()
    root = Path(TEMPLATE["dir"].name)
    (root / ".gitignore").write_text("ignored/\nnode_modules/\nshared*/\n.agent/evidence/\n")
    (root / "README.md").write_text("x\n")
    (root / "gone.txt").write_text("a\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    TEMPLATE["base"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()


def tearDownModule():
    TEMPLATE["dir"].cleanup()


class Repo(unittest.TestCase):
    def setUp(self):
        self.base = TEMPLATE["base"]
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        shutil.copytree(TEMPLATE["dir"].name, self.root, symlinks=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, files):
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text)

    def commit(self, files):
        self.write(files)
        git(self.root, "add", "-A")


class ChangedLines(Repo):
    def test_added_lines_untracked_files_and_deletions(self):
        (self.root / "gone.txt").unlink()
        self.commit({"README.md": "x\ny\nz\n", "src/a.py": "a = 1\n"})
        self.write({"new.py": "1\n2\n", "ignored/skip.py": "x\n"})
        os.symlink(self.root / "README.md", self.root / "link.md")
        changed = ts.changed_lines(self.base, self.root)
        self.assertEqual(changed["README.md"], {2, 3})
        self.assertEqual(changed["src/a.py"], {1})
        self.assertEqual(changed["new.py"], {1, 2, 3})
        self.assertNotIn("gone.txt", changed)
        self.assertNotIn("ignored/skip.py", changed)
        self.assertNotIn("link.md", changed)


class Base(Repo):
    def test_order_of_candidates(self):
        self.commit({"a.txt": "1\n"})
        git(self.root, "commit", "-qm", "change")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        git(self.root, "update-ref", "refs/remotes/origin/main", head)
        git(self.root, "update-ref", "refs/remotes/origin/feature", self.base)
        with mock.patch.dict(os.environ, {"AGENT_BASE": "", "GITHUB_BASE_REF": "feature"}):
            self.assertEqual(ts.resolve_base(None, self.root), self.base)
        with mock.patch.dict(os.environ, {"AGENT_BASE": "", "GITHUB_BASE_REF": ""}):
            self.assertEqual(ts.resolve_base(None, self.root), head)
        with mock.patch.dict(os.environ, {"AGENT_BASE": "origin/feature", "GITHUB_BASE_REF": ""}):
            self.assertEqual(ts.resolve_base(None, self.root), self.base)
        self.assertEqual(ts.resolve_base(self.base, self.root), self.base)

    def test_a_wrong_base_never_falls_back(self):
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        with mock.patch.dict(os.environ, {"AGENT_BASE": "nope", "GITHUB_BASE_REF": ""}), \
                self.assertRaisesRegex(ts.ProfileError, "no base branch"):
            ts.resolve_base(None, self.root)
        with self.assertRaisesRegex(ts.ProfileError, "no base branch"):
            ts.resolve_base("nope", self.root)


class Git(Repo):
    def test_git_errors_raise(self):
        with self.assertRaises(subprocess.CalledProcessError):
            ts.git("rev-parse", "--verify", "nope", root=self.root)


class Shell(unittest.TestCase):
    def test_exit_code_and_output_tail(self):
        self.assertEqual(ts.run_shell("echo hi; exit 3", Path("."), 5), (3, "hi\n"))
        code, out = ts.run_shell("printf '%05000d' 0", Path("."), 5)
        self.assertEqual((code, len(out)), (0, 4000))
        self.assertEqual(ts.run_shell("echo $AGENT_MUTATION$PYTHONDONTWRITEBYTECODE", Path("."), 5)[1], "11\n")

    def test_timeout_kills_the_whole_group(self):
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            code, _ = ts.run_shell("(sleep 3; touch late) & sleep 3", Path(tmp), 0.3)
            self.assertIsNone(code)
            self.assertLess(time.monotonic() - start, 2)
            time.sleep(0.1)
            self.assertFalse((Path(tmp) / "late").exists())


class Workspace(Repo):
    def test_copy_of_tracked_and_untracked_files_only(self):
        self.write({"untracked.py": "u\n", "ignored/secret.txt": "s\n", "node_modules/x/i.js": "1\n"})
        os.symlink("README.md", self.root / "alias.md")
        with ts.workspace(self.root, ("node_modules", "../escape", "README.md", "ignored")) as ws:
            self.assertEqual((ws / "untracked.py").read_text(), "u\n")
            self.assertEqual((ws / "README.md").read_text(), "x\n")
            self.assertFalse((ws / "README.md").is_symlink())
            self.assertTrue((ws / "alias.md").is_symlink())
            self.assertTrue((ws / "node_modules").is_symlink())
            self.assertTrue((ws / "ignored").is_symlink())
            self.assertFalse((ws / "../escape").exists())
            kept = ws
        self.assertFalse(kept.exists())

    def test_nested_folders_are_created(self):
        self.write({"a/b/c.txt": "1\n", "a/d.txt": "2\n"})
        with ts.workspace(self.root, ()) as ws:
            self.assertEqual(((ws / "a/b/c.txt").read_text(), (ws / "a/d.txt").read_text()), ("1\n", "2\n"))

    def test_share_names_must_be_plain_paths(self):
        self.write({"shared x/c.txt": "1\n", "shared/x.txt": "1\n", "shared2/a/b/c.txt": "1\n", "shared2/a/d/e.txt": "1\n"})
        with ts.workspace(self.root, ("shared x", "shared/../shared", "shared", "shared2/a/b", "shared2/a/d")) as ws:
            self.assertFalse((ws / "shared x").exists())
            self.assertTrue((ws / "shared").is_symlink())
            self.assertEqual((ws / "shared2/a/b/c.txt").read_text(), "1\n")
            self.assertTrue((ws / "shared2/a/d").is_symlink())


class Builtin(Repo):
    def setUp(self):
        super().setUp()
        self.commit({"src/age.py": AGE})
        self.cfg = ts.parse_config(PROFILE)
        self.texts = {"src/age.py": AGE}

    def test_kills_and_survivors_on_a_copy(self):
        pool = ts.mutants.sites("src/age.py", AGE)
        results = {(r.mutant.operator, r.mutant.original): r.status for r in ts.run_builtin(self.cfg, pool, self.texts, self.root)}
        self.assertEqual(results[("boundary", ">=")], "killed")
        self.assertEqual(results[("logic", "and")], "survived")
        self.assertEqual(results[("boolean", "True")], "survived")
        self.assertEqual((self.root / "src/age.py").read_text(), AGE)

    def test_red_baseline_is_refused_with_its_output(self):
        cfg = ts.parse_config(PROFILE.replace(GREP, "echo broken; exit 1"))
        with self.assertRaisesRegex(ts.ProfileError, "no mutant planted(.|\n)*broken"):
            ts.run_builtin(cfg, ts.mutants.sites("src/age.py", AGE), self.texts, self.root)
        self.assertEqual(ts.run_builtin(cfg, [], self.texts, self.root), [])

    def test_hanging_baseline_stops_at_the_budget(self):
        start = time.monotonic()
        cfg = ts.parse_config(PROFILE.replace(GREP, "sleep 0.6") + "time-budget: 0\n")
        with self.assertRaisesRegex(ts.ProfileError, "no mutant planted"):
            ts.run_builtin(cfg, ts.mutants.sites("src/age.py", AGE), self.texts, self.root)
        self.assertLess(time.monotonic() - start, 0.5)

    def test_focused_commands_per_file(self):
        cfg = ts.parse_config(PROFILE + "test-for: src/age.py = grep -q ' and ' src/age.py\ntest-for: src/* = false\n")
        self.assertEqual(runner.command_for(cfg, "src/age.py"), "grep -q ' and ' src/age.py")
        self.assertEqual(runner.command_for(cfg, "src/b.py"), "false")
        self.assertEqual(runner.command_for(cfg, "lib/c.py"), GREP)
        cfg = ts.parse_config(PROFILE + "test-for: src/age.py = grep -q ' and ' src/age.py\n")
        pool = [m for m in ts.mutants.sites("src/age.py", AGE) if m.operator in ("logic", "boundary")]
        statuses = {m.operator: r.status for m, r in zip(pool, ts.run_builtin(cfg, pool, self.texts, self.root), strict=True)}
        self.assertEqual(statuses, {"logic": "killed", "boundary": "survived"})

    def test_budget_marks_the_rest_not_run(self):
        ticks = iter([0, 0, 0, 0, 0, 0])
        pool = [m for m in ts.mutants.sites("src/age.py", AGE) if m.operator in ("boundary", "logic")]
        cfg = ts.parse_config(PROFILE + "jobs: 1\n")
        results = ts.run_builtin(cfg, pool, self.texts, self.root, now=lambda: next(ticks, 299))
        self.assertEqual([r.status for r in results], ["killed", "not run"])

    def test_mutant_and_restore_get_new_mtimes(self):
        target = self.root / "f.py"
        self.assertEqual(ts.write_stamped(target, "a", 1000.0), 1002.0)
        self.assertEqual((target.read_text(), target.stat().st_mtime), ("a", 1000.0))


class Mutate(Repo):
    def run_mutate(self, profile=PROFILE, files=None):
        self.commit(files or {"src/age.py": AGE, "src/age_test.py": AGE, "src/notes.sh": "a == b\n"})
        return ts.mutate(ts.parse_config(profile), self.root, self.base)

    def test_reports_survivors_and_skips(self):
        ok, report = self.run_mutate()
        text = "\n".join(report)
        self.assertFalse(ok)
        self.assertIn("survived src/age.py:2: logic `and` -> `or`", text)
        self.assertNotIn("age_test.py", text)
        self.assertIn("no builtin mutator (use runner: report): src/notes.sh", text)

    def test_invariants_must_be_stated(self):
        with self.assertRaisesRegex(ts.ProfileError, "invariant: none"):
            self.run_mutate(PROFILE.replace("invariant: none\n", ""))

    def test_accepted_equivalents_and_cap(self):
        self.write({".agent/mutation-accepted": "src/age.py\tif age >= 18 and ok:\tif age >= 18 or ok:\tok is always true here\n"})
        ok, report = self.run_mutate(PROFILE + "max-mutants: 1\n")
        text = "\n".join(report)
        self.assertNotIn("`and` -> `or`", text)
        self.assertIn("not mutated: ", text)

    def test_report_runner(self):
        tool = ("import json, pathlib\npathlib.Path('r.json').write_text(json.dumps({'files': {'src/a.ts': {'mutants': ["
                "{'mutatorName': 'M', 'replacement': 'x', 'status': 'Killed', 'location': {'start': {'line': 1}}}]}}}))\n")
        profile = f"runner: report\nreport-command: {sys.executable} tool.py {{mutate}}\nreport-file: r.json\ninvariant: none\nsource: src/*\n"
        ok, report = self.run_mutate(profile, {"tool.py": tool, "src/a.ts": "a === b\n"})
        self.assertTrue(ok, report)
        slow = profile.replace(f"{sys.executable} tool.py {{mutate}}", f"{sys.executable} -c 'import time; time.sleep(5)' {{mutate}}") + "time-budget: 0\n"
        ok, report = ts.mutate(ts.parse_config(slow), self.root, self.base)
        self.assertEqual((ok, report), (False, ["FAIL report-command ran past time-budget (0s)"]))

    def test_report_runner_with_nothing_changed(self):
        profile = "runner: report\nreport-command: exit 1 {mutate}\nreport-file: r.json\ninvariant: none\nsource: lib/*\n"
        self.assertEqual(self.run_mutate(profile), (True, ["nothing to mutate on the changed lines"]))


class BoundariesAndMain(Repo):
    def test_boundaries(self):
        self.commit({"src/api/orders.py": "def parse(s):\n    return s\n", "tests/test_x.py": "import x\n"})
        os.symlink(self.root / "README.md", self.root / "tests/test_link.py")
        self.write({"src/notes.py": "@given(x)\nimport orders\n", "tests/test_big.py": "@given(x)\nimport orders\n"})
        cfg = ts.parse_config(PROFILE)
        with mock.patch.object(ts, "MAX_FILE_BYTES", 5):
            ok, report = ts.boundaries(cfg, self.root, self.base)
        self.assertEqual((ok, len(report)), (False, 1))
        self.assertIn("src/api/orders.py: add a property", report[0])
        self.assertTrue(ts.boundaries(cfg, self.root, self.base)[0])
        size = (self.root / "tests/test_big.py").stat().st_size
        with mock.patch.object(ts, "MAX_FILE_BYTES", size):
            self.assertTrue(ts.boundaries(cfg, self.root, self.base)[0])
        with self.assertRaisesRegex(ts.ProfileError, "boundary: none"):
            ts.boundaries(ts.parse_config("runner: builtin\n"), self.root, self.base)

    def test_main_exit_codes_and_root_evidence(self):
        self.commit({"src/age.py": AGE, ".agent/test-strength": PROFILE, "sub/x.txt": "1\n"})
        out = io.StringIO()
        old = Path.cwd()
        try:
            os.chdir(self.root / "sub")
            with contextlib.redirect_stdout(out):
                self.assertEqual(ts.main(["mutate", "--base", self.base]), 1)
                self.assertEqual(ts.main(["boundaries", "--base", self.base]), 0)
                self.assertEqual(ts.main(["mutate", "--base", "nope"]), 2)
                self.assertEqual(ts.main(["mutate", "--config", "../x", "--base", self.base]), 2)
            os.chdir(self.tmp.name)
            with contextlib.redirect_stdout(out):
                self.assertEqual(ts.main(["mutate"]), 2)
        finally:
            os.chdir(old)
        self.assertIn("result: fail", (self.root / ".agent/evidence/mutation.md").read_text())
        self.assertIn("result: pass", (self.root / ".agent/evidence/property-tests.md").read_text())
        self.assertIn("test-strength: ", out.getvalue())

    def test_evidence_folder_is_made_with_its_parents(self):
        ts.write_evidence(self.root, "boundaries", True, ["ok"])
        self.assertEqual((self.root / ".agent/evidence/property-tests.md").read_text(), "# Test strength: boundaries\n\nresult: pass\n\n- ok\n")
        ts.write_evidence(self.root, "boundaries", False, [])
        self.assertIn("result: fail", (self.root / ".agent/evidence/property-tests.md").read_text())

    def test_help_names_the_tool(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            ts.main(["--help"])
        self.assertIn("Tests that prove themselves, on the lines a PR changes.", out.getvalue())

    def test_long_reports_are_cut_on_screen(self):
        self.commit({".agent/test-strength": PROFILE})
        lines = [f"line {n}" for n in range(ts.SHOWN + 5)]
        out = io.StringIO()
        with mock.patch.object(ts, "mutate", return_value=(True, lines)), contextlib.redirect_stdout(out), \
                mock.patch.object(ts, "git", side_effect=lambda *a, root: str(self.root) if a[0] == "rev-parse" else ""), \
                mock.patch.object(ts, "resolve_base", return_value="x"):
            self.assertEqual(ts.main(["mutate"]), 0)
        self.assertIn(f"line {ts.SHOWN - 1}\n... 5 more lines", out.getvalue())
        self.assertNotIn(f"line {ts.SHOWN}\n", out.getvalue())
        out = io.StringIO()
        with mock.patch.object(ts, "mutate", return_value=(False, lines[: ts.SHOWN])), contextlib.redirect_stdout(out), \
                mock.patch.object(ts, "git", side_effect=lambda *a, root: str(self.root) if a[0] == "rev-parse" else ""), \
                mock.patch.object(ts, "resolve_base", return_value="x"):
            self.assertEqual(ts.main(["mutate"]), 1)
        self.assertNotIn("more lines", out.getvalue())



class FailsClosed(Repo):
    def test_gitattributes_cannot_hide_changes(self):
        self.commit({".gitattributes": "*.py -diff\n", "src/a.py": "x = 1\n"})
        self.assertEqual(ts.changed_lines(self.base, self.root)["src/a.py"], {1})

    def test_report_runner_fails_closed(self):
        report = json.dumps({"files": {"src/a.ts": {"mutants": [{"status": "Killed", "location": {"start": {"line": 1}}}]}}})
        base = "report-file: r.json\ninvariant: none\nsource: src/*\nrunner: report\n"
        self.commit({"src/a.ts": "a === b\n", "r.json": report, "ok.py": "", "bad.py": "import sys\nsys.exit(3)\n",
                     "other.py": "import json, pathlib\npathlib.Path('r.json').write_text(json.dumps({'files': {'lib/a.ts': {'mutants': []}}}))\n"})
        with self.assertRaisesRegex(ts.ProfileError, "missing"):
            ts.mutate(ts.parse_config(base + f"report-command: {sys.executable} ok.py {{mutate}}\n"), self.root, self.base)
        self.commit({"r.json": report})
        ok, lines = ts.mutate(ts.parse_config(base + f"report-command: {sys.executable} bad.py {{mutate}}\n"), self.root, self.base)
        self.assertEqual((ok, lines[0][:32]), (False, "FAIL report-command exited 3: "))
        ok, lines = ts.mutate(ts.parse_config(base + f"report-command: {sys.executable} other.py {{mutate}}\n"), self.root, self.base)
        self.assertFalse(ok)
        self.assertEqual(lines[0], "FAIL the report has no entry for any changed file (src/a.ts): "
                                   "check its paths are relative to the repo root")

    def test_report_runner_ignores_mutants_off_the_changed_lines(self):
        tool = ("import json, pathlib\npathlib.Path('r.json').write_text(json.dumps({'files': {'src/a.ts': {'mutants': ["
                "{'status': 'Survived', 'location': {'start': {'line': 2}}}]}}}))\n")
        self.write({"src/a.ts": "a\nb === c\n", "tool.py": tool})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "a")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        self.write({"src/a.ts": "x\nb === c\n", "src/app.css": "p {}\n"})
        profile = f"runner: report\nreport-command: {sys.executable} tool.py {{mutate}}\nreport-file: r.json\ninvariant: none\nsource: src/*\n"
        self.assertEqual(ts.mutate(ts.parse_config(profile), self.root, head), (True, ["nothing to mutate on the changed lines"]))

    def test_report_runner_judges_untouched_invariant_files_whole(self):
        tool = ("import json, pathlib, sys\npathlib.Path('args').write_text(sys.argv[1])\n"
                "pathlib.Path('r.json').write_text(json.dumps({'files': {'src/money/fee.ts': {'mutants': ["
                "{'status': 'Survived', 'location': {'start': {'line': 1}}}]}}}))\n")
        self.write({"src/money/fee.ts": "export const fee = (p) => p * 2;\nexport const free = (p) => p === 0;\n", "tool.py": tool})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "fee")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        self.write({"src/money/fee.ts": "export const fee = (p) => p * 2;\n"})
        profile = f"runner: report\nreport-command: {sys.executable} tool.py {{mutate}}\nreport-file: r.json\ninvariant: src/money/*\nsource: src/*\n"
        ok, lines = ts.mutate(ts.parse_config(profile), self.root, head)
        self.assertEqual((self.root / "args").read_text(), "src/money/fee.ts")
        self.assertFalse(ok)
        self.assertIn("FAIL invariants: 0/1 killed (0%, needs 100%)", lines)

    def test_invariants_are_never_skipped(self):
        profile = PROFILE.replace("invariant: none", "invariant: src/money/*").replace(GREP, "exit 0")
        self.write({"src/money/fee_test.py": "def fee(p):\n    return p * 2\n", "src/money/rate.rb": "x == 1\n"})
        ok, lines = ts.mutate(ts.parse_config(profile), self.root, self.base)
        self.assertFalse(ok)
        self.assertIn("FAIL invariant file src/money/rate.rb has no builtin mutator: use runner: report", lines)
        self.assertTrue(any(line.startswith("survived src/money/fee_test.py:2") for line in lines), lines)

    def test_deleting_invariant_lines_mutates_the_whole_file(self):
        self.write({"src/money/fee.py": "def fee(p):\n    return p * 2\n\ndef free(p):\n    return p == 0\n"})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "fee")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        self.write({"src/money/fee.py": "def fee(p):\n    return p * 2\n"})
        profile = PROFILE.replace("invariant: none", "invariant: src/money/*").replace(GREP, "exit 0")
        ok, lines = ts.mutate(ts.parse_config(profile), self.root, head)
        self.assertFalse(ok)
        self.assertIn("src/money/fee.py: invariant lost or changed lines, so the lines around them were mutated too", lines)
        self.write({"src/money/fee.py": "def fee(p):\n    p\n"})
        ok, lines = ts.mutate(ts.parse_config(profile), self.root, head)
        self.assertIn("FAIL invariant file src/money/fee.py changed with nothing the gate can mutate: a human must check it", lines)
        self.write({"src/money/fee.py": "\"\"\"x\"\"\"\n"})
        self.assertEqual(ts.mutate(ts.parse_config(profile), self.root, head), (True, ["nothing to mutate on the changed lines"]))

    def test_stale_accepted_entries_fail(self):
        self.write({".agent/mutation-accepted": "src/gone.py\tx = 1\tx = 0\twas equivalent\n", "src/age.py": AGE})
        ok, lines = ts.mutate(ts.parse_config(PROFILE), self.root, self.base)
        self.assertFalse(ok)
        self.assertEqual(lines[0], "FAIL .agent/mutation-accepted: src/gone.py has 0 lines `x = 1`, needs exactly 1: remove or update the entry")
        self.assertFalse(any("accepted as equivalent" in line for line in lines), lines)

    def test_boundaries_need_a_real_reference(self):
        cfg = ts.parse_config(PROFILE)
        changed = ["src/api/orders.py"]
        self.assertEqual(ts.missing_property_tests(changed, cfg, {"tests/test_x.py": "# orders\n@given(x)\ndef t(x): pass\n"}), changed)
        self.assertEqual(ts.missing_property_tests(changed, cfg, {"tests/test_orders.py": "@given(x)\ndef t(x): pass\n"}), [])
        self.assertEqual(ts.missing_property_tests(changed, cfg, {"tests/t.py": "  // orders\n@given(x)\nimport orders\n"}), [])

    def test_runs_as_a_script(self):
        done = subprocess.run([sys.executable, str(AGENT / "test_strength.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("mutate", done.stdout)


class RoundTwo(Repo):
    def test_lone_carriage_returns_keep_git_line_numbers(self):
        text = "y = 0  #\r    z = 0\nok = a > 1000\n"
        self.write({"src/cr.py": text})
        self.assertEqual(ts.read_source(self.root, "src/cr.py"), text)
        ts.write_stamped(self.root / "src/cr.py", text, 1000.0)
        self.assertEqual((self.root / "src/cr.py").read_bytes(), text.encode())
        lines = ts.changed_lines(self.base, self.root)["src/cr.py"]
        self.assertIn(2, lines)
        self.assertEqual({m.line for m in ts.compiling("src/cr.py", text, {1, 2}) if m.operator == "boundary"}, {2})

    def test_a_trivial_edit_cannot_hide_a_deleted_guard(self):
        old = "LIMIT = 10\n\ndef pay(user):\n    if not user.get(\"admin\"):\n        raise PermissionError\n    return LIMIT\n"
        self.write({"src/money/pay.py": old})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "pay")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        self.write({"src/money/pay.py": "LIMIT = 5 + 5\n\ndef pay(user):\n    return LIMIT\n"})
        profile = PROFILE.replace("invariant: none", "invariant: src/money/*").replace(GREP, "exit 0")
        ok, lines = ts.mutate(ts.parse_config(profile), self.root, head)
        self.assertFalse(ok)
        self.assertIn("src/money/pay.py: invariant lost or changed lines, so the lines around them were mutated too", lines)
        self.assertTrue(any(line.startswith("survived src/money/pay.py:4: return") for line in lines), lines)

    def test_a_mutant_runs_when_the_budget_left_equals_its_limit(self):
        self.write({"src/age.py": AGE})
        pool = [m for m in ts.mutants.sites("src/age.py", AGE) if m.operator == "boundary"]
        ticks = iter([0, 0, 0, 0])
        cfg = ts.parse_config(PROFILE + "jobs: 1\n")
        results = ts.run_builtin(cfg, pool, {"src/age.py": AGE}, self.root, now=lambda: next(ticks, 298))
        self.assertEqual([r.status for r in results], ["killed"])

    def test_tests_that_read_the_source_text_are_refused(self):
        self.write({"src/age.py": AGE, "golden.txt": AGE})
        cfg = ts.parse_config(PROFILE.replace(GREP, "cmp -s src/age.py golden.txt"))
        with self.assertRaisesRegex(ts.ProfileError, "blank line is added to src/age.py"):
            ts.run_builtin(cfg, ts.mutants.sites("src/age.py", AGE), {"src/age.py": AGE}, self.root)

    def test_canary_stays_inside_the_budget(self):
        self.write({"src/age.py": AGE})
        ticks = iter([0, 0, 0, 0])
        cfg = ts.parse_config(PROFILE + "jobs: 1\n")
        with self.assertRaisesRegex(ts.ProfileError, "time-budget ran out while checking"):
            ts.run_builtin(cfg, ts.mutants.sites("src/age.py", AGE), {"src/age.py": AGE}, self.root, now=lambda: next(ticks, 299))

    def test_leftover_processes_are_killed_after_a_normal_exit(self):
        code, _ = ts.run_shell("(sleep 0.3; touch late) & exit 0", self.root, 5)
        self.assertEqual(code, 0)
        time.sleep(0.6)
        self.assertFalse((self.root / "late").exists())

    def test_names_that_look_like_pathspecs(self):
        self.write({":fee.py": "x = 1\n"})
        git(self.root, "add", "-A")
        self.assertEqual(ts.changed_lines(self.base, self.root)[":fee.py"], {1})


if __name__ == "__main__":
    unittest.main()
