import dataclasses
import importlib.util
import os
import random
import re
import sys
import tempfile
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
rr = sys.modules["report_runner"]
sp = sys.modules["strength_profile"]
mutants = sys.modules["mutants"]

PROFILE = """runner: builtin
test-command: python3 -m pytest -q
source: src/*
test: tests/*
invariant: src/money/*
boundary: src/api/*
threshold: 80
max-mutants: 5
"""


def mutant(path, line, op="equality"):
    return mutants.Mutant(path, line, 0, "==", "!=", op)


def result(path, line, status, invariant=False):
    return ts.Result(mutant(path, line), invariant, status)


class Profile(unittest.TestCase):
    def test_reads_lists_numbers_and_defaults(self):
        cfg = ts.parse_config(PROFILE)
        self.assertEqual(cfg.runner, "builtin")
        self.assertEqual(cfg.source, ("src/*",))
        self.assertEqual(cfg.invariant, ("src/money/*",))
        self.assertEqual((cfg.threshold, cfg.invariant_threshold, cfg.max_mutants), (80, 100, 5))
        self.assertTrue(cfg.property_markers)

    def test_none_states_an_empty_list(self):
        cfg = ts.parse_config(PROFILE.replace("invariant: src/money/*", "invariant: none"))
        self.assertEqual(cfg.invariant, ())
        self.assertTrue(cfg.stated("invariant"))
        self.assertFalse(ts.parse_config("runner: builtin\ntest-command: x\n").stated("invariant"))

    def test_refuses_unknown_keys_placeholders_and_bad_numbers(self):
        for bad, needle in (("colour: red", "2: unknown key"), ("test-command: <fill in>", "fill in"),
                            ("threshold: 101", "0 to 100"), ("max-mutants: lots", "whole number"),
                            ("runner: magic", "runner"), ("no colon here", "key: value")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ts.ProfileError, needle):
                ts.parse_config("runner: builtin\n" + bad + "\n")

    def test_report_runner_needs_its_command_and_file(self):
        with self.assertRaisesRegex(ts.ProfileError, "report-command"):
            ts.parse_config("runner: report\nreport-file: r.json\n").require_runner()
        with self.assertRaisesRegex(ts.ProfileError, "test-command"):
            ts.parse_config("runner: builtin\n").require_runner()


class ProfileEdges(unittest.TestCase):
    def test_comments_blank_lines_and_limits(self):
        cfg = ts.parse_config("# note\n\nrunner: builtin\nthreshold: 100\njobs: 64\n")
        self.assertEqual((cfg.threshold, cfg.jobs), (100, 64))
        self.assertEqual(ts.parse_config("jobs: 1\n").jobs, 1)
        for bad in ("jobs: 0", "jobs: 65"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ts.ProfileError, "jobs is 1 to 64"):
                ts.parse_config(bad)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            cfg.threshold = 1
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result("a.py", 1, "killed").status = "survived"

    def test_default_jobs(self):
        self.assertEqual([sp.default_jobs(n) for n in (None, 1, 2, 4, 16)], [1, 1, 2, 4, 4])
        self.assertEqual(ts.parse_config("").jobs, sp.default_jobs(os.cpu_count()))

    def test_custom_property_markers_add_to_the_defaults(self):
        cfg = ts.parse_config(r"property-marker: \bmyfuzz\(" + "\n")
        self.assertEqual(cfg.property_markers[-1], r"\bmyfuzz\(")
        self.assertEqual(cfg.property_markers[:-1], ts.parse_config("").property_markers)

    def test_test_for_pairs(self):
        cfg = ts.parse_config("test-for: src/a/* = npm test -- a\ntest-for: src/* = npm test\n")
        self.assertEqual(cfg.test_for, (("src/a/*", "npm test -- a"), ("src/*", "npm test")))
        for bad in ("src/* npm test", " = npm test", "src/* = ", "src/*=npm test"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ts.ProfileError, "test-for is"):
                ts.parse_config(f"test-for: {bad}\n")

    def test_accepted_file_skips_comments_and_counts_lines(self):
        self.assertEqual(ts.parse_accepted("# why\n\na\tb\tc\treason\n"), {("a", "b", "c")})
        with self.assertRaisesRegex(ts.ProfileError, "mutation-accepted:3:"):
            ts.parse_accepted("# why\n\nbroken\n")
        with self.assertRaisesRegex(ts.ProfileError, "4 tab-separated"):
            ts.parse_accepted("a\tb\tc\t \n")

    def test_clean_keeps_text_up_to_the_limit(self):
        self.assertEqual(ts.clean("x" * 160), "x" * 160)
        self.assertEqual(ts.clean("x" * 161), "x" * 157 + "...")


class Hunks(unittest.TestCase):
    def test_added_lines_only(self):
        diff = "@@ -1,0 +2,3 @@\n+a\n@@ -9 +12 @@\n@@ -20,4 +30,0 @@\n"
        self.assertEqual(ts.parse_hunks(diff), {2, 3, 4, 12})

    def test_lines_near_each_hunk(self):
        self.assertEqual(ts.near_lines("@@ -9,3 +8,0 @@\n", 2), {6, 7, 8, 9, 10})
        self.assertEqual(ts.near_lines("@@ -1 +1 @@\n@@ -40,2 +40,2 @@\n", 1), {1, 2, 39, 40, 41, 42})
        self.assertEqual(ts.near_lines("@@ -3,2 +3,2 @@\n"), set(range(1, 10)))

    def test_ranges_join_runs(self):
        self.assertEqual(ts.line_ranges({5, 1, 2, 3, 9}), [(1, 3), (5, 5), (9, 9)])

    def test_ranges_property(self):
        rng = random.Random(4)
        for _ in range(300):
            lines = set(rng.sample(range(1, 60), rng.randint(0, 30)))
            ranges = ts.line_ranges(lines)
            self.assertEqual({n for a, b in ranges for n in range(a, b + 1)}, lines)
            self.assertTrue(all(b1 + 1 < a2 for (_, b1), (a2, _) in zip(ranges, ranges[1:], strict=False)))


class Picking(unittest.TestCase):
    def test_invariants_first_then_spread(self):
        cfg = ts.parse_config(PROFILE)
        pool = [mutant("src/a.py", n) for n in range(1, 11)] + [mutant("src/money/m.py", 1), mutant("src/money/m.py", 2)]
        chosen, left = ts.pick(pool, cfg)
        self.assertEqual([m.path for m in chosen[:2]], ["src/money/m.py"] * 2)
        self.assertEqual(len(chosen), 5)
        self.assertEqual(left, 7)
        self.assertEqual(len({m.line for m in chosen[2:]}), 3)

    def test_invariants_may_fill_every_slot(self):
        cfg = ts.parse_config(PROFILE)
        pool = [mutant("src/money/m.py", n) for n in range(1, 6)] + [mutant("src/a.py", 1)]
        chosen, left = ts.pick(pool, cfg)
        self.assertEqual(([m.path for m in chosen], left), (["src/money/m.py"] * 5, 1))

    def test_too_many_invariant_mutants_is_an_error(self):
        cfg = ts.parse_config(PROFILE)
        pool = [mutant("src/money/m.py", n) for n in range(1, 7)]
        with self.assertRaisesRegex(ts.ProfileError, "split the PR or raise max-mutants"):
            ts.pick(pool, cfg)

    def test_accepted_equivalents_are_dropped(self):
        text = "x = a == b\n"
        m = mutants.sites("src/a.py", text)[0]
        accepted = ts.parse_accepted("src/a.py\tx = a == b\tx = a != b\tsame when a and b are bools\n")
        self.assertEqual(ts.drop_accepted([m], {"src/a.py": text}, accepted), ([], []))
        kept, problems = ts.drop_accepted([m], {"src/a.py": text + text}, accepted)
        self.assertEqual(kept, [])
        self.assertEqual(problems, ["FAIL .agent/mutation-accepted: src/a.py has 2 lines `x = a == b`, needs exactly 1: remove or update the entry"])
        self.assertIn("has 0 lines", ts.drop_accepted([], {}, accepted)[1][0])
        with self.assertRaisesRegex(ts.ProfileError, "4 tab-separated"):
            ts.parse_accepted("src/a.py\tx\n")


class Judging(unittest.TestCase):
    def setUp(self):
        self.cfg = ts.parse_config(PROFILE)

    def test_passes_at_threshold_and_lists_survivors(self):
        results = [result("src/a.py", n, "killed") for n in range(4)] + [result("src/a.py", 9, "survived")]
        ok, report = ts.judge(results, self.cfg)
        self.assertTrue(ok, report)
        self.assertEqual(report, ["ok   changed code: 4/5 killed (80%, needs 80%)",
                                  "survived src/a.py:9: equality `==` -> `!=`"])

    def test_fails_below_threshold(self):
        ok, report = ts.judge([result("src/a.py", 1, "killed"), result("src/a.py", 7, "survived")], self.cfg)
        self.assertFalse(ok)
        self.assertEqual(report[0], "FAIL changed code: 1/2 killed (50%, needs 80%)")

    def test_invariants_need_every_mutant_killed(self):
        results = [result("src/money/m.py", 1, "killed", True), result("src/money/m.py", 2, "survived", True),
                   result("src/money/m.py", 5, "killed", True), result("src/a.py", 3, "killed")]
        ok, report = ts.judge(results, self.cfg)
        self.assertFalse(ok)
        self.assertEqual(report[:2], ["FAIL invariants: 2/3 killed (66%, needs 100%)", "ok   changed code: 1/1 killed (100%, needs 80%)"])

    def test_any_mutant_left_unrun_fails(self):
        results = [result("src/a.py", n, "killed") for n in range(5)] + [result("src/a.py", 9, "not run")]
        ok, report = ts.judge(results, self.cfg)
        self.assertFalse(ok)
        self.assertEqual(report[0], "FAIL 1 of 6 mutants did not run within time-budget (300s): raise time-budget, "
                                    "lower max-mutants or speed up the tests")
        self.assertIn("ok   changed code: 5/5 killed (100%, needs 80%)", report)

    def test_nothing_to_mutate_passes(self):
        self.assertEqual(ts.judge([], self.cfg), (True, ["nothing to mutate on the changed lines"]))


class ReportRunner(unittest.TestCase):
    def test_command_is_an_argument_list(self):
        cmd = ts.report_command("npx stryker run --mutate \"{mutate}\"", {"src/$(touch x).ts": {1, 2, 5}, "src/b.ts": set()})
        self.assertEqual(cmd, ["npx", "stryker", "run", "--mutate", "src/$(touch x).ts:1-2,src/$(touch x).ts:5-5,src/b.ts"])
        self.assertEqual(ts.report_command("tool --mutate={mutate}", {"a.ts": {3}}), ["tool", "--mutate=a.ts:3-3"])

    def test_command_without_placeholder_is_refused(self):
        with self.assertRaisesRegex(ts.ProfileError, "{mutate}"):
            ts.report_command("npx stryker run", {"a.ts": {1}})

    def test_reads_mutation_testing_report_on_changed_lines(self):
        cfg = ts.parse_config(PROFILE)
        report = {"files": {"src/money/m.ts": {"mutants": [
            {"mutatorName": "EqualityOperator", "replacement": "!==", "status": "Killed", "location": {"start": {"line": 3, "column": 5}}},
            {"mutatorName": "BooleanLiteral", "replacement": "false", "status": "Survived", "location": {"start": {"line": 4, "column": 1}}},
            {"mutatorName": "X", "replacement": "y", "status": "CompileError", "location": {"start": {"line": 3, "column": 1}}},
            {"mutatorName": "X", "replacement": "y", "status": "Survived", "location": {"start": {"line": 40, "column": 1}}},
            {"mutatorName": "X", "replacement": "y", "status": "Timeout", "location": {"start": {"line": 4, "column": 9}}},
            {"mutatorName": "X", "replacement": "y", "status": "Ignored", "location": {"start": {"line": 3, "column": 9}}},
            {"mutatorName": "X", "replacement": "y", "status": "Pending", "location": {"start": {"line": 3, "column": 2}}}]}}}
        results = ts.parse_report(report, {"src/money/m.ts": {3, 4}}, cfg)
        self.assertEqual(sorted((r.mutant.line, r.status) for r in results), [(3, "killed"), (3, "not run"), (3, "survived"), (4, "killed"), (4, "survived")])
        for junk in ("junk", {"status": "survived"}, {"status": None}):
            with self.subTest(junk=junk), self.assertRaisesRegex(ts.ProfileError, "unknown status"):
                ts.parse_report({"files": {"a.ts": {"mutants": [junk]}}}, {"a.ts": {1}}, cfg)
        self.assertTrue(all(r.invariant for r in results))

    def test_absolute_report_paths_are_made_relative(self):
        cfg = ts.parse_config(PROFILE)
        report = {"files": {"/repo/src/a.ts": {"mutants": [{"status": "Survived", "location": {"start": {"line": 2}}}]}}}
        results = ts.parse_report(report, {"src/a.ts": {2}}, cfg, Path("/repo"))
        self.assertEqual([(r.mutant.path, r.status, r.mutant.operator) for r in results], [("src/a.ts", "survived", "mutant")])
        relative = {"files": {"src/a.ts": report["files"]["/repo/src/a.ts"]}}
        self.assertEqual(ts.parse_report(relative, {"src/a.ts": {2}}, cfg)[0].mutant.path, "src/a.ts")
        self.assertEqual(ts.parse_report(relative, {"src/a.ts": {2}}, cfg, Path("/repo"))[0].mutant.path, "src/a.ts")

    def test_refuses_malformed_reports(self):
        cfg = ts.parse_config(PROFILE)
        for bad in ([], {"files": []}, {"files": {"a.ts": {"mutants": {}}}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ts.ProfileError, "report"):
                ts.parse_report(bad, {"a.ts": {1}}, cfg)

    def test_report_file_must_stay_in_the_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ts.ProfileError, "inside the repository"):
                ts.read_report(Path(tmp), "../outside.json")
            with self.assertRaisesRegex(ts.ProfileError, "missing"):
                ts.read_report(Path(tmp), "none.json")
            (Path(tmp) / "big.json").write_text("{}")
            with mock.patch.object(rr, "MAX_REPORT_BYTES", 2):
                self.assertEqual(ts.read_report(Path(tmp), "big.json"), {})
            with mock.patch.object(rr, "MAX_REPORT_BYTES", 1), self.assertRaisesRegex(ts.ProfileError, "over 1 bytes"):
                ts.read_report(Path(tmp), "big.json")
            (Path(tmp) / "r.json").write_text("{not json")
            with self.assertRaisesRegex(ts.ProfileError, "not valid JSON"):
                ts.read_report(Path(tmp), "r.json")


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.cfg = ts.parse_config(PROFILE)

    def test_changed_boundary_needs_a_property_test_naming_it(self):
        tests = {"tests/test_orders.py": "from src.api import orders\ndef test_x():\n    assert orders.parse('1')\n"}
        self.assertEqual(ts.missing_property_tests(["src/api/orders.py", "src/util.py"], self.cfg, tests), ["src/api/orders.py"])
        tests["tests/test_orders.py"] += "@given(st.text())\ndef test_any(s):\n    orders.parse(s)\n"
        self.assertEqual(ts.missing_property_tests(["src/api/orders.py"], self.cfg, tests), [])

    def test_generic_file_names_use_their_folder(self):
        cfg = ts.parse_config(PROFILE.replace("boundary: src/api/*", "boundary: src/api/**"))
        tests = {"tests/route.test.ts": "fc.assert(fc.property(fc.string(), s => route(s)))\n"}
        self.assertEqual(ts.missing_property_tests(["src/api/orders/route.ts"], cfg, tests), ["src/api/orders/route.ts"])
        tests["tests/orders.test.ts"] = "import { POST } from '../src/api/orders/route'\nfc.assert(fc.property(fc.json(), b => POST(b)))\n"
        self.assertEqual(ts.missing_property_tests(["src/api/orders/route.ts"], cfg, tests), [])

    def test_markers_cover_common_tools(self):
        for snippet in ("fc.assert(", "@given(", "func FuzzParse(f *testing.F)", "proptest! {", "@Property", "fuzz_target!(", "forAll("):
            with self.subTest(snippet=snippet):
                self.assertTrue(any(re.search(m, snippet) for m in self.cfg.property_markers))


class Workspace(unittest.TestCase):
    def test_symlinked_source_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            outside = root / "outside.py"
            outside.write_text("x = 1\n")
            os.symlink(outside, root / "src/a.py")
            with self.assertRaisesRegex(ts.ProfileError, "symlink"):
                ts.read_source(root, "src/a.py")
            (root / "src/b.py").write_text("y = 0\n")
            self.assertEqual(ts.read_source(root, "src/b.py"), "y = 0\n")
            with mock.patch.object(ts, "MAX_FILE_BYTES", 6):
                self.assertEqual(ts.read_source(root, "src/b.py"), "y = 0\n")
            with mock.patch.object(ts, "MAX_FILE_BYTES", 5), self.assertRaisesRegex(ts.ProfileError, "over 5 bytes"):
                ts.read_source(root, "src/b.py")


class Evidence(unittest.TestCase):
    def test_lines_are_single_and_bounded(self):
        text = ts.clean("a\nb\x1b[31m" + "z" * 500)
        self.assertNotIn("\n", text)
        self.assertNotIn("\x1b", text)
        self.assertLessEqual(len(text), 160)


class TemplateProfile(unittest.TestCase):
    def test_template_profile_covers_common_test_files(self):
        text = (AGENT.parent.parent / ".agent/test-strength").read_text().replace("<fill in>", "x")
        cfg = ts.parse_config(text)
        for path in ("src/a.spec.ts", "src/__tests__/a.ts", "src/a.test.js", "pkg/a_test.go", "tests/x.py", "pkg/test_x.py"):
            with self.subTest(path=path):
                self.assertTrue(ts.matches(path, cfg.test))
        self.assertFalse(ts.matches("src/a.ts", cfg.test))


class Fuzz(unittest.TestCase):
    def test_profile_parser_only_raises_profile_errors(self):
        rng = random.Random(21)
        parts = ["runner", "test", "jobs", "threshold", "test-for", "invariant", ":", " = ", "none", "<fill in>", "999", "0",
                 "\n", "#", " ", "src/*", "builtin", "report", "x", "\t", "-", "\u2028"]
        for _ in range(500):
            text = "".join(rng.choice(parts) for _ in range(rng.randint(0, 25)))
            try:
                cfg = ts.parse_config(text)
            except ts.ProfileError:
                continue
            self.assertIn(cfg.runner, ("builtin", "report"))
            self.assertTrue(0 <= cfg.threshold <= 100 and 1 <= cfg.jobs <= 64, text)

    def test_accepted_parser_only_raises_profile_errors(self):
        rng = random.Random(22)
        for _ in range(500):
            text = "".join(rng.choice(["a", "\t", "\n", "#", " ", "x = 1"]) for _ in range(rng.randint(0, 20)))
            try:
                entries = ts.parse_accepted(text)
            except ts.ProfileError:
                continue
            self.assertTrue(all(len(e) == 3 for e in entries))

    def test_report_reader_only_raises_profile_errors(self):
        rng = random.Random(23)
        leaves = [None, 1, "x", [], {}, "Killed", "Survived", {"line": 2}, {"start": {"line": 1}}]

        def shape(depth):
            if depth > 3 or rng.random() < 0.3:
                return rng.choice(leaves)
            keys = ["files", "mutants", "status", "location", "start", "line", "src/a.ts"]
            return {rng.choice(keys): shape(depth + 1) for _ in range(rng.randint(0, 3))} if rng.random() < 0.7 \
                else [shape(depth + 1) for _ in range(rng.randint(0, 3))]

        cfg = ts.parse_config(PROFILE)
        for _ in range(500):
            data = shape(0)
            try:
                results = ts.parse_report(data, {"src/a.ts": {1, 2}}, cfg)
            except ts.ProfileError:
                continue
            self.assertTrue(all(r.status in ("killed", "survived", "not run") for r in results))


class ModuleReferences(unittest.TestCase):
    def test_a_word_is_not_a_reference(self):
        cfg = ts.parse_config(PROFILE.replace("boundary: src/api/*", "boundary: src/*"))
        for text in ("const user = 1\nfc.assert(fc.property(fc.string(), s => s))\n", "@given(x)\ndef t(x):\n    'orders are later'\n"):
            with self.subTest(text=text):
                self.assertEqual(ts.missing_property_tests(["src/user.ts", "src/orders.py"], cfg, {"tests/t.py": text}),
                                 ["src/user.ts", "src/orders.py"])
        for text in ("import { parse } from '../src/user'\nfc.assert(\n", "from src.orders import parse\n@given(x)\n",
                     'load("orders")\n@given(x)\n'):
            with self.subTest(text=text):
                self.assertEqual(ts.missing_property_tests(["src/user.ts", "src/orders.py"], cfg, {"tests/t.py": text}),
                                 [p for p in ["src/user.ts", "src/orders.py"] if not ("user" in text and "user" in p or "orders" in text and "orders" in p)])


class Compiling(unittest.TestCase):
    def test_python_mutants_that_do_not_compile_are_dropped(self):
        text = "p = (\n    str(a)\n)\nq = a == b\n"
        self.assertEqual([(m.line, m.operator) for m in ts.compiling("a.py", text, {1, 2, 3, 4})], [(4, "equality")])
        self.assertEqual(ts.compiling("a.py", text, {2}), [])
        self.assertEqual(len(ts.compiling("a.py", "def (\n    f(a)\n", {2})), len(ts.mutants.sites("a.py", "def (\n    f(a)\n")))
        self.assertEqual(ts.compiling("a.ts", "f(a);\n", {1}), ts.mutants.sites("a.ts", "f(a);\n"))

    def test_only_candidate_lines_are_compiled(self):
        text = "x = a == b\n" * 300
        with mock.patch("builtins.compile", wraps=compile) as spy:
            self.assertEqual(len(ts.compiling("a.py", text, {5})), 1)
        self.assertEqual(spy.call_count, 2)


class Hunks2(unittest.TestCase):
    def test_shrinking_hunks_only(self):
        self.assertEqual(ts.hunks("@@ -3,2 +3 @@\n@@ -9 +8,0 @@\n"), [(3, 1, 2), (8, 0, 1)])
        self.assertEqual(ts.near_lines("@@ -3,2 +3 @@\n@@ -20 +20 @@\n", 1, shrinking=True), {2, 3, 4})


if __name__ == "__main__":
    unittest.main()
