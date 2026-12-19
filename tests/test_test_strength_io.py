import contextlib
import importlib.util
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
for name in ("mutants", "strength_profile", "mutation_runner", "test_strength"):
    spec = importlib.util.spec_from_file_location(name, AGENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
ts = sys.modules["test_strength"]
runner = sys.modules["mutation_runner"]

AGE = "def is_adult(age, ok):\n    if age >= 18 and ok:\n        return True\n"
GREP = "grep -q 'age >= 18' src/age.py"
PROFILE = f"runner: builtin\ntest-command: {GREP}\nsource: src/*\ninvariant: none\nboundary: src/api/*\nmin-mutants: 1\n"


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
            ts.run_builtin(cfg, [], self.texts, self.root)

    def test_hanging_baseline_stops_at_the_budget(self):
        start = time.monotonic()
        cfg = ts.parse_config(PROFILE.replace(GREP, "sleep 0.6") + "time-budget: 0\n")
        with self.assertRaisesRegex(ts.ProfileError, "no mutant planted"):
            ts.run_builtin(cfg, [], self.texts, self.root)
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
        ticks = iter([0, 0, 0, 0, 0])
        pool = ts.mutants.sites("src/age.py", AGE)[:2]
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
        profile = f"runner: report\nreport-command: {sys.executable} tool.py {{mutate}}\nreport-file: r.json\ninvariant: none\nsource: src/*\nmin-mutants: 1\n"
        ok, report = self.run_mutate(profile, {"tool.py": tool, "src/a.ts": "a === b\n"})
        self.assertTrue(ok, report)
        slow = profile.replace(f"{sys.executable} tool.py {{mutate}}", "sleep 5; : {mutate}") + "time-budget: 0\n"
        ok, report = ts.mutate(ts.parse_config(slow), self.root, self.base)
        self.assertEqual((ok, report), (False, ["FAIL report-command ran past time-budget (0s)"]))

    def test_report_runner_with_nothing_changed(self):
        profile = "runner: report\nreport-command: exit 1 {mutate}\nreport-file: r.json\ninvariant: none\nsource: lib/*\n"
        self.assertEqual(self.run_mutate(profile), (True, ["nothing to mutate on the changed lines"]))


class BoundariesAndMain(Repo):
    def test_boundaries(self):
        self.commit({"src/api/orders.py": "def parse(s):\n    return s\n", "tests/test_x.py": "import x\n"})
        os.symlink(self.root / "README.md", self.root / "tests/test_link.py")
        self.write({"src/notes.py": "@given(x)\norders\n", "tests/test_big.py": "@given(x)\norders\n"})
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


if __name__ == "__main__":
    unittest.main()
