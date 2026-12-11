import importlib.util
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
