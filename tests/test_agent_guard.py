import io
import importlib.util
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "agent_guard", Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent/agent_guard.py"
)
guard = importlib.util.module_from_spec(SPEC)
sys.modules["agent_guard"] = guard
SPEC.loader.exec_module(guard)


class BannedPatternTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src/framework").mkdir(parents=True)
        (self.root / "src/app.tsx").write_text("const a = 1;\nuseEffect(() => {}, []);\n")
        (self.root / "src/framework/hooks.tsx").write_text("useEffect(() => {}, []);\n")
        self.rules = guard.parse_rules("useEffect\\(\tsrc/*.tsx,!src/framework/*\tuseEffect is banned.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_flags_line_with_message(self):
        found = guard.find_banned(self.rules, guard.iter_files(self.root, []), self.root)
        self.assertEqual(found, ["src/app.tsx:2: useEffect is banned."])

    def test_exclude_glob_wins(self):
        files = [self.root / "src/framework/hooks.tsx"]
        self.assertEqual(guard.find_banned(self.rules, files, self.root), [])

    def test_bad_rule_line_raises(self):
        with self.assertRaises(ValueError):
            guard.parse_rules("only-one-field\n")

    def test_comments_and_blank_lines_ignored(self):
        self.assertEqual(guard.parse_rules("# note\n\n"), [])


class NewCommentTests(unittest.TestCase):
    DIFF = (
        "+++ b/app.py\n"
        "@@ -1,0 +10,3 @@\n"
        "+x = 1\n"
        "+# explain a workaround\n"
        "+y = 2  # noqa: E501\n"
        "+++ b/web.ts\n"
        "@@ -0,0 +1,2 @@\n"
        "+// eslint-disable-next-line no-console\n"
        "+// why this hack\n"
        "+++ b/README.md\n"
        "@@ -0,0 +1 @@\n"
        "+# Title\n"
    )

    def test_flags_only_new_code_comments(self):
        found = guard.find_new_comments(self.DIFF)
        self.assertEqual(len(found), 2)
        self.assertTrue(found[0].startswith("app.py:11:"))
        self.assertTrue(found[1].startswith("web.ts:2:"))

    def test_pointer_deref_is_not_a_comment(self):
        diff = "+++ b/main.go\n@@ -0,0 +1 @@\n+*p = 5\n"
        self.assertEqual(guard.find_new_comments(diff), [])

    def test_path_with_space_and_quotes(self):
        diff = '+++ b/my file.py\t\n@@ -0,0 +1 @@\n+# note\n+++ "b/caf\\303\\251.py"\n@@ -0,0 +1 @@\n+# note\n'
        found = guard.find_new_comments(diff)
        self.assertEqual([f.split(":")[0] for f in found], ["my file.py", "caf\\303\\251.py"])

    def test_exclude_glob_skips_file(self):
        self.assertEqual(len(guard.find_new_comments(self.DIFF, ("app.py",))), 1)

    def test_empty_diff_is_clean(self):
        self.assertEqual(guard.find_new_comments(""), [])


TEMPLATE_RULES = Path(__file__).resolve().parent.parent / "templates/agent-env/.agent/banned-patterns.tsv"
SECRET_SAMPLES = {
    "-----BEGIN RSA PRIVATE KEY-----": True,
    "-----BEGIN PRIVATE KEY-----": True,
    "-----BEGIN OPENSSH PRIVATE KEY-----": True,
    "-----BEGIN PGP PRIVATE KEY BLOCK-----": True,
    "-----BEGIN PUBLIC KEY-----": False,
    "key = 'AKIA" + "ABCDEFGHIJKLMNOP'": True,
    "AKIA_EXAMPLE_ONLY": False,
    "token = 'ghp_" + "a" * 36 + "'": True,
    "github_pat_" + "B" * 30: True,
    "the ghp_ prefix": False,
    "key = 'sk-ant-" + "x" * 30 + "'": True,
    "key = 'sk-proj-" + "x" * 30 + "'": True,
    "stripe = 'sk_live_" + "Z" * 24 + "'": True,
    "stripe = 'rk_test_" + "Z" * 24 + "'": True,
    "sk-short": False,
    "risk-assessment-for-the-quarterly-board-meeting": False,
}


class SecretRuleTests(unittest.TestCase):
    def setUp(self):
        text = TEMPLATE_RULES.read_text(encoding="utf-8")
        self.rules = [r for r in guard.parse_rules(text) if "committed" in r.message]

    def test_each_sample_is_flagged_or_not(self):
        for sample, expected in SECRET_SAMPLES.items():
            with self.subTest(sample=sample):
                hit = any(r.pattern.search(sample) for r in self.rules)
                self.assertEqual(hit, expected)

    def test_rules_do_not_flag_their_own_file(self):
        root = TEMPLATE_RULES.parent
        self.assertEqual(guard.find_banned(self.rules, [TEMPLATE_RULES], root), [])


class StdinPathTests(unittest.TestCase):
    def test_reads_nul_separated_paths_and_skips_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("x\n")
            paths = guard.paths_from_stdin("a.txt\0gone.txt\0", root)
            self.assertEqual(paths, [root / "a.txt"])

    def test_skips_the_same_folders_as_a_walk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agent").mkdir()
            (root / ".agent/banned-patterns.tsv").write_text("x\n")
            (root / "b.txt").write_text("x\n")
            self.assertEqual(guard.paths_from_stdin(".agent/banned-patterns.tsv\0b.txt", root), [root / "b.txt"])

    def test_empty_stdin_means_no_files(self):
        self.assertEqual(guard.paths_from_stdin("", Path(".")), [])


class SizeTests(unittest.TestCase):
    def test_flags_source_files_over_the_limit_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "big.ts").write_text("x\n" * 401)
            (root / "ok.py").write_text("x\n" * 400)
            (root / "notes.md").write_text("x\n" * 900)
            files = [root / n for n in ("big.ts", "ok.py", "notes.md")]
            found = guard.find_oversized(files, root, 400)
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith("big.ts: 401 lines"))

    def test_exclude_glob_skips_listed_debt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "legacy").mkdir()
            (root / "legacy/old.go").write_text("x\n" * 500)
            self.assertEqual(guard.find_oversized([root / "legacy/old.go"], root, 400, ("legacy/*",)), [])

    def test_covers_web_and_sql_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("a.vue", "b.php", "c.svelte", "d.sql", "e.css"):
                (root / name).write_text("x\n" * 401)
            self.assertEqual(len(guard.find_oversized(sorted(root.iterdir()), root, 400)), 5)

    def test_unknown_flag_or_bad_number_is_a_usage_error(self):
        with mock.patch("sys.stdin", io.StringIO("")):
            self.assertEqual(guard.main(["size", "--max-line", "400"]), 2)
            self.assertEqual(guard.main(["size", "--max-lines", "lots"]), 2)


if __name__ == "__main__":
    unittest.main()
