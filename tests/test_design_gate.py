import io
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))

import design_dead
import design_deps
import design_dupes
import design_functions
import design_gate
import design_limits
import review_ledger

LIMITS = design_limits.parse_limits("")


def by_check(problems, check):
    return [p for p in problems if p.check == check]


class LimitsTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(LIMITS.function_lines, 60)
        self.assertEqual(LIMITS.complexity, 10)
        self.assertEqual(LIMITS.params, 5)
        self.assertEqual(LIMITS.nesting, 4)
        self.assertEqual(LIMITS.duplicate_lines, 8)

    def test_override_and_lists(self):
        limits = design_limits.parse_limits("# note\nmax-complexity: 7\nexclude: gen/*, *.min.js\n")
        self.assertEqual(limits.complexity, 7)
        self.assertEqual(limits.exclude, ("gen/*", "*.min.js"))

    def test_unknown_key_refused(self):
        with self.assertRaises(ValueError):
            design_limits.parse_limits("max-complexty: 7\n")

    def test_bad_number_refused(self):
        for bad in ("max-complexity: ten\n", "max-complexity: 0\n", "max-complexity: -3\n"):
            with self.assertRaises(ValueError):
                design_limits.parse_limits(bad)

    def test_looser_than_base(self):
        base = design_limits.parse_limits("max-complexity: 8\nexclude: gen/*\n")
        same = design_limits.parse_limits("max-complexity: 8\nexclude: gen/*\n")
        looser = design_limits.parse_limits("max-complexity: 12\nexclude: gen/*, src/*\n")
        stricter = design_limits.parse_limits("max-complexity: 6\nexclude: gen/*\n")
        self.assertEqual(design_limits.loosened(same, base), [])
        self.assertEqual(design_limits.loosened(stricter, base), [])
        self.assertEqual(len(design_limits.loosened(looser, base)), 2)


class PythonFunctionTests(unittest.TestCase):
    def test_complexity_counts_branches_and_bool_ops(self):
        src = textwrap.dedent("""
            def f(a, b):
                if a and b:
                    return 1
                elif a or b:
                    return 2
                for x in range(3):
                    while x:
                        x -= 1
                try:
                    pass
                except ValueError:
                    pass
                return [y for y in a if y] if a else None
        """)
        fn = design_functions.python_functions(src)[0]
        self.assertEqual(fn.complexity, 11)
        self.assertEqual(fn.params, 2)

    def test_nested_function_measured_alone(self):
        src = "def outer():\n    def inner(x):\n        if x:\n            return 1\n    return inner\n"
        found = {f.name: f for f in design_functions.python_functions(src)}
        self.assertEqual(found["outer"].complexity, 1)
        self.assertEqual(found["outer.inner"].complexity, 2)

    def test_self_not_a_param_and_method_named(self):
        src = "class A:\n    def m(self, a, b, *rest, key=1, **kw):\n        return a\n"
        fn = design_functions.python_functions(src)[0]
        self.assertEqual(fn.name, "A.m")
        self.assertEqual(fn.params, 5)

    def test_nesting_treats_elif_as_same_level(self):
        src = textwrap.dedent("""
            def f(a):
                if a == 1:
                    pass
                elif a == 2:
                    pass
                elif a == 3:
                    for x in a:
                        with x:
                            pass
        """)
        self.assertEqual(design_functions.python_functions(src)[0].nesting, 3)

    def test_problems_carry_file_line_and_fix(self):
        body = "".join(f"    x{i} = {i}\n" for i in range(70))
        problems = design_functions.function_problems("src/big.py", "def big():\n" + body, LIMITS)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0].check, "function-lines")
        self.assertTrue(design_limits.render(problems[0]).startswith("src/big.py:1: big has 71 lines, limit 60."))

    def test_syntax_error_is_a_problem(self):
        problems = design_functions.function_problems("bad.py", "def (:\n", LIMITS)
        self.assertEqual([p.check for p in problems], ["parse"])


class BraceFunctionTests(unittest.TestCase):
    def test_js_function_complexity_and_params(self):
        src = textwrap.dedent("""
            function pay(order, user, card) {
              if (order.total > 0 && user.ok) {
                return card ?? fallback;
              }
              for (const line of order.lines) {
                switch (line.kind) {
                  case 'a': break;
                  case 'b': break;
                }
              }
              return order.ok ? 1 : 0;
            }
        """)
        fn = design_functions.brace_functions(src, ".js")[0]
        self.assertEqual((fn.name, fn.params, fn.line, fn.lines), ("pay", 3, 2, 12))
        self.assertEqual(fn.complexity, 8)
        self.assertEqual(fn.nesting, 2)

    def test_control_blocks_and_literals_are_not_functions(self):
        src = "if (a) {\n  x();\n} else if (b) {\n  y();\n}\nconst o = { a: 1 };\nwhile (c) { z(); }\n"
        self.assertEqual(design_functions.brace_functions(src, ".ts"), [])

    def test_strings_and_comments_hide_braces_and_keywords(self):
        src = "function f() {\n  const s = 'if { ( && ||';\n  // if (x) { y }\n  /* while { */\n  return `${a} {`;\n}\n"
        fn = design_functions.brace_functions(src, ".ts")[0]
        self.assertEqual((fn.complexity, fn.lines), (1, 6))

    def test_arrow_method_and_callback(self):
        src = textwrap.dedent("""
            const load = async (id: string): Promise<void> => {
              items.forEach((x) => {
                if (x) { use(x); }
              });
            };
            class Shop {
              async total(a: number, b: number): Promise<number> {
                return a + b;
              }
            }
        """)
        names = [f.name for f in design_functions.brace_functions(src, ".ts")]
        self.assertEqual(names, ["load", "load.forEach#arg1", "Shop.total"])

    def test_go_receiver_and_rust_lifetime(self):
        go = "func (s *Store) Save(ctx context.Context, item Item) error {\n\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n"
        fn = design_functions.brace_functions(go, ".go")[0]
        self.assertEqual((fn.name, fn.params, fn.complexity), ("Save", 2, 2))
        rust = "fn pick<'a>(x: &'a str, y: &'a str) -> &'a str {\n    if x.len() > y.len() { x } else { y }\n}\n"
        fn = design_functions.brace_functions(rust, ".rs")[0]
        self.assertEqual((fn.name, fn.params, fn.complexity), ("pick", 2, 2))

    def test_jsx_braces_do_not_add_nesting(self):
        src = "function List({ items }) {\n  return <ul>{items.map((i) => <li>{i}</li>)}</ul>;\n}\n"
        self.assertEqual(design_functions.brace_functions(src, ".jsx")[0].nesting, 0)


class DuplicationTests(unittest.TestCase):
    BLOCK = "".join(f"total_{i} = price * qty + {i}\n" for i in range(8))

    def test_eight_shared_lines_flagged_with_both_places(self):
        files = {"a.py": "def a():\n" + self.BLOCK, "b.py": "x = 1\n\n" + self.BLOCK.replace(" = ", "  =  ")}
        problems = design_dupes.duplicate_problems(files, LIMITS)
        self.assertEqual(len(problems), 1)
        self.assertEqual((problems[0].file, problems[0].line), ("b.py", 3))
        self.assertIn("a.py:2", problems[0].message)

    def test_seven_lines_not_flagged(self):
        seven = "".join(self.BLOCK.splitlines(True)[:7])
        self.assertEqual(design_dupes.duplicate_problems({"a.py": seven, "b.py": seven}, LIMITS), [])

    def test_longer_run_reported_once(self):
        block = "".join(f"step_{i}(value, {i})\n" for i in range(14))
        problems = design_dupes.duplicate_problems({"a.ts": block, "b.ts": block}, LIMITS)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0].value, 14)

    def test_blank_punctuation_import_and_comment_lines_ignored(self):
        noise = "import os\n}\n)\n\n# note\n// note\n" * 3
        self.assertEqual(design_dupes.duplicate_problems({"a.js": noise, "b.js": noise}, LIMITS), [])

    def test_repeating_lines_in_one_file_do_not_match_themselves(self):
        self.assertEqual(design_dupes.duplicate_problems({"a.py": "x += 1\n" * 12}, LIMITS), [])


class BoundaryTests(unittest.TestCase):
    RULES = design_deps.parse_rules("src/domain/*\tsrc/infra/*\tDomain code takes infra through an interface.\n")

    def test_python_and_ts_imports_crossing_a_rule(self):
        files = {
            "src/domain/order.py": "from src.infra.db import conn\n",
            "src/infra/db.py": "conn = 1\n",
            "src/domain/cart.ts": "import { q } from '../infra/sql';\n",
            "src/infra/sql.ts": "export const q = 1;\n",
            "src/app/main.ts": "import { q } from '../infra/sql';\n",
        }
        problems = design_deps.boundary_problems(files, self.RULES)
        self.assertEqual(sorted((p.file, p.line) for p in problems), [("src/domain/cart.ts", 1), ("src/domain/order.py", 1)])
        self.assertIn("src/infra/sql.ts", next(p.message for p in problems if p.file.endswith("cart.ts")))

    def test_package_specifier_rule(self):
        rules = design_deps.parse_rules("src/domain/*\taxios\tNo HTTP in the domain.\n")
        problems = design_deps.boundary_problems({"src/domain/a.ts": "const x = require('axios');\n"}, rules)
        self.assertEqual(len(problems), 1)

    def test_cycle_found_and_acyclic_clean(self):
        cyclic = {"a.py": "import b\n", "b.py": "from . import a\n"}
        problems = by_check(design_deps.boundary_problems(cyclic, []), "cycle")
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0].symbol, "a.py -> b.py")
        self.assertEqual(design_deps.boundary_problems({"a.py": "import b\n", "b.py": "x = 1\n"}, []), [])

    def test_go_import_block_parsed(self):
        rules = design_deps.parse_rules("internal/domain/*\t*/infra/*\tNo infra in domain.\n")
        src = 'package d\n\nimport (\n\t"fmt"\n\t"example.com/app/infra/db"\n)\n'
        self.assertEqual(len(design_deps.boundary_problems({"internal/domain/a.go": src}, rules)), 1)

    def test_bad_rule_line_refused(self):
        with self.assertRaises(ValueError):
            design_deps.parse_rules("only-two\tfields\n")


class DeadCodeTests(unittest.TestCase):
    def test_unused_python_function_flagged_used_one_not(self):
        files = {"lib.py": "def used():\n    return 1\n\ndef unused():\n    return 2\n", "app.py": "from lib import used\nused()\n"}
        problems = design_dead.dead_problems(files, LIMITS)
        self.assertEqual([(p.file, p.line, p.symbol) for p in problems], [("lib.py", 4, "unused")])

    def test_entry_files_tests_dunder_and_keep_list_skipped(self):
        limits = design_limits.parse_limits("dead-code-keep: handler\n")
        files = {
            "tests/test_x.py": "def test_one():\n    pass\n",
            "lib.py": "def handler():\n    pass\n\ndef __getattr__(name):\n    pass\n\ndef main():\n    pass\n",
        }
        self.assertEqual(design_dead.dead_problems(files, limits), [])

    def test_unused_ts_export_and_go_func(self):
        files = {
            "src/a.ts": "export function used() {}\nexport const unusedConst = 1;\n",
            "src/b.ts": "import { used } from './a';\nused();\n",
            "pkg/x.go": "package x\n\nfunc helper() int { return 1 }\n\nfunc init() {}\n",
        }
        found = sorted(p.symbol for p in design_dead.dead_problems(files, LIMITS))
        self.assertEqual(found, ["helper", "unusedConst"])


class BaselineTests(unittest.TestCase):
    def problem(self, value=14):
        return design_limits.Problem("complexity", "src/a.py", 3, "parse", value, 10, "parse has complexity 14, limit 10.")

    def test_baselined_debt_passes_worse_fails(self):
        baseline = design_limits.parse_baseline("complexity\tsrc/a.py\tparse\t14\n")
        self.assertEqual(design_limits.apply_baseline([self.problem()], baseline, {"complexity"}), ([], []))
        left, _stale = design_limits.apply_baseline([self.problem(15)], baseline, {"complexity"})
        self.assertEqual(len(left), 1)

    def test_paid_debt_must_leave_baseline(self):
        baseline = design_limits.parse_baseline("complexity\tsrc/a.py\tparse\t14\ndead-code\tsrc/b.py\tx\t1\n")
        _left, stale = design_limits.apply_baseline([], baseline, {"complexity"})
        self.assertEqual(len(stale), 1)
        self.assertIn("src/a.py", stale[0])

    def test_baseline_may_only_shrink(self):
        base = design_limits.parse_baseline("complexity\tsrc/a.py\tparse\t14\n")
        grown = design_limits.parse_baseline("complexity\tsrc/a.py\tparse\t16\ncomplexity\tsrc/c.py\tnew\t12\n")
        self.assertEqual(len(design_limits.baseline_growth(grown, base)), 2)
        self.assertEqual(design_limits.baseline_growth(design_limits.parse_baseline(""), base), [])

    def test_bad_baseline_line_refused(self):
        with self.assertRaises(ValueError):
            design_limits.parse_baseline("complexity\tsrc/a.py\tparse\n")

    def test_baseline_round_trips(self):
        text = design_limits.baseline_text([self.problem()])
        self.assertEqual(design_limits.parse_baseline(text), {("complexity", "src/a.py", "parse"): 14})


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def run_gate(self, args, paths):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("\0".join(paths))), mock.patch("sys.stdout", out):
            code = design_gate.main(args)
        return code, out.getvalue()

    def test_clean_repo_passes(self):
        Path("a.py").write_text("def f():\n    return 1\n\nf()\n")
        self.assertEqual(self.run_gate(["complexity", "--stdin"], ["a.py"]), (0, ""))

    def test_violation_fails_with_location(self):
        Path("a.py").write_text("def f(a, b, c, d, e, g):\n    return a\n\nf(1, 2, 3, 4, 5, 6)\n")
        code, out = self.run_gate(["complexity", "--stdin"], ["a.py"])
        self.assertEqual(code, 1)
        self.assertIn("a.py:1: f has 6 parameters, limit 5.", out)

    def test_paths_outside_repo_skipped(self):
        outside = Path(self.tmp.name).parent / "outside_design_gate.py"
        code, out = self.run_gate(["complexity", "--stdin"], ["../" + outside.name, str(outside)])
        self.assertEqual((code, out), (0, ""))

    def test_excluded_glob_skipped(self):
        Path(".agent").mkdir()
        Path(".agent/design-limits").write_text("exclude: gen/*\n")
        Path("gen").mkdir()
        Path("gen/a.py").write_text("def f(a, b, c, d, e, g):\n    return a\n")
        self.assertEqual(self.run_gate(["complexity", "--stdin"], ["gen/a.py"]), (0, ""))

    def test_base_dir_blocks_loosened_limits_and_grown_baseline(self):
        Path(".agent").mkdir()
        Path("base").mkdir()
        Path("base/design-limits").write_text("max-params: 3\n")
        Path("base/design-baseline").write_text("")
        Path(".agent/design-limits").write_text("max-params: 9\n")
        Path(".agent/design-baseline").write_text("complexity\ta.py\tf\t20\n")
        Path("a.py").write_text("def f():\n    return 1\n\nf()\n")
        code, out = self.run_gate(["complexity", "--stdin", "--base-dir", "base"], ["a.py"])
        self.assertEqual(code, 1)
        self.assertIn("max-params", out)
        self.assertIn("baseline grew", out)

    def test_a_baseline_the_base_lacks_is_being_adopted(self):
        Path(".agent").mkdir()
        Path("base").mkdir()
        Path(".agent/design-limits").write_text("max-complexity: 8\nexclude: scripts/agent/*\n")
        Path(".agent/design-baseline").write_text("params\ta.py\tf\t6\n")
        Path("a.py").write_text("def f(a, b, c, d, e, g):\n    return a\n\nf(1, 2, 3, 4, 5, 6)\n")
        self.assertEqual(self.run_gate(["complexity", "--stdin", "--base-dir", "base"], ["a.py"]), (0, ""))

    def test_base_dir_blocks_removed_boundary_rule(self):
        Path(".agent").mkdir()
        Path("base").mkdir()
        Path("base/boundaries").write_text("src/domain/*\tsrc/infra/*\tkeep it\n")
        code, out = self.run_gate(["boundaries", "--stdin", "--base-dir", "base"], [])
        self.assertEqual(code, 1)
        self.assertIn("boundary rule removed", out)

    def test_baseline_command_prints_current_debt(self):
        Path("a.py").write_text("def f(a, b, c, d, e, g):\n    return a\n\nf(1, 2, 3, 4, 5, 6)\n")
        code, out = self.run_gate(["baseline", "--stdin"], ["a.py"])
        self.assertEqual(code, 0)
        self.assertEqual(out, "params\ta.py\tf\t6\n")

    def test_unknown_check_is_usage_error(self):
        self.assertEqual(self.run_gate(["nope", "--stdin"], [])[0], 2)


class RubricLedgerTests(unittest.TestCase):
    def form(self, **extra):
        finding = {"rating": "Medium", "file": "src/a.ts", "line": 4, "problem": "Two jobs in one class",
                   "evidence": "src/a.ts:4 parses input and src/a.ts:30 writes the row", "fix": "split it"}
        finding.update(extra)
        import json
        return json.dumps({"reviewer": "quality", "round": 1, "findings": [finding]})

    def test_rubric_finding_with_file_line_kept(self):
        ledger = review_ledger.empty_ledger()
        review_ledger.add(ledger, self.form(rule="D1"), "abc1234")
        self.assertEqual(ledger["findings"][0]["rule"], "D1")

    def test_rubric_finding_without_file_line_refused(self):
        with self.assertRaises(ValueError):
            review_ledger.add(review_ledger.empty_ledger(), self.form(rule="D1", evidence="this class does too much"), "abc1234")

    def test_unknown_rule_refused(self):
        with self.assertRaises(ValueError):
            review_ledger.add(review_ledger.empty_ledger(), self.form(rule="SOLID"), "abc1234")

    def test_rule_is_frozen(self):
        self.assertIn("rule", review_ledger.FROZEN)



def ladder_js(name="slop", extra=""):
    body = "".join(f"  if (a === {i}) {{ return {i}; }}\n" for i in range(12))
    return f"export function {name}(a) {{\n{extra}{body}  return 0;\n}}\n"


class RoundOneTests(unittest.TestCase):
    def complexity_of(self, src, suffix=".js"):
        return [(f.name, f.complexity) for f in design_functions.brace_functions(src, suffix)]

    def test_q1_1_s1_3_regex_literals_do_not_hide_a_function(self):
        for extra in ("  const open = /\\{/;\n", "  const parts = String(a).split(/}/);\n", "  const s = a.replace(/`/g, '');\n"):
            self.assertEqual(self.complexity_of(ladder_js(extra=extra)), [("slop", 13)], extra)

    def test_q1_1_jsx_apostrophe_does_not_hide_a_function(self):
        src = "export function Cart(props) {\n  return (\n    <p>We'll email {props.items.map((i) => (\n      <b>{i}</b>\n    ))}</p>\n  );\n}\n"
        self.assertEqual([(f.name, f.lines) for f in design_functions.brace_functions(src, ".jsx")], [("Cart", 7)])

    def test_s1_3_go_raw_string_backslash_is_not_an_escape(self):
        src = "package a\n\nvar dir = `C:\\`\n\nfunc big(a int) int {\n" + "".join(f"\tif a == {i} {{\n\t\treturn {i}\n\t}}\n" for i in range(12)) + "\treturn 0\n}\n"
        self.assertEqual(self.complexity_of(src, ".go"), [("big", 13)])

    def test_s1_3_unbalanced_braces_fail_closed(self):
        problems = design_functions.function_problems("a.js", "function f() {\n  if (a) {\n", LIMITS)
        self.assertEqual([p.check for p in problems], ["parse"])

    def test_q1_3_go_header_with_init_counts_nesting(self):
        src = "package a\n\nfunc deep(xs []int) {\n\tfor i := 0; i < len(xs); i++ {\n\t\tif v, ok := m[i]; ok {\n\t\t\tuse(v)\n\t\t}\n\t}\n}\n"
        self.assertEqual(design_functions.brace_functions(src, ".go")[0].nesting, 2)

    def test_q1_4_s1_4_same_named_methods_get_their_own_keys(self):
        src = "class A {\n  render() { return 1; }\n}\nclass B {\n  render() { return 2; }\n}\n"
        self.assertEqual([f.name for f in design_functions.brace_functions(src, ".ts")], ["A.render", "B.render"])

    def test_q1_4_repeated_names_in_a_file_are_numbered(self):
        src = ladder_js("f") + ladder_js("f")
        symbols = [p.symbol for p in design_functions.function_problems("a.js", src, LIMITS)]
        self.assertEqual(symbols, ["f", "f#2"])

    def test_q1_10_deep_python_expression_is_a_parse_problem_not_a_crash(self):
        src = "X = " + " + ".join(['"a"'] * 3000) + "\n"
        problems = design_functions.function_problems("big.py", src, LIMITS)
        self.assertTrue(all(p.check == "parse" for p in problems))

    def test_s1_6_adversarial_files_finish_fast(self):
        import time
        start = time.monotonic()
        design_functions.function_problems("a.js", "[].map(" + "a" * 200000 + " => { return 1; });\n", LIMITS)
        design_deps.boundary_problems({"a.js": "import " * 100000}, [])
        self.assertLess(time.monotonic() - start, 5)

    def test_q1_2_framework_entry_points_are_not_dead(self):
        limits = design_limits.parse_limits("")
        files = {
            "api.py": "@router.get('/items')\nasync def list_items():\n    return []\n",
            "app/page.tsx": "export default function HomePage() {\n  return null;\n}\n",
            "app/api/items/route.ts": "export async function GET(request) {\n  return null;\n}\n",
            "srv.go": "package srv\n\nfunc (h *Handler) ServeHTTP(w W, r R) {}\n",
        }
        self.assertEqual(design_dead.dead_problems(files, limits), [])

    def test_q1_5_s1_5_paid_down_debt_must_lower_its_line(self):
        baseline = design_limits.parse_baseline("complexity\tsrc/a.py\tparse\t30\n")
        problem = design_limits.Problem("complexity", "src/a.py", 3, "parse", 12, 10, "m")
        left, stale = design_limits.apply_baseline([problem], baseline, {"complexity"})
        self.assertEqual(left, [])
        self.assertEqual(len(stale), 1)
        self.assertIn("lower it to 12", stale[0])

    def test_q1_6_new_limits_file_compared_with_the_defaults(self):
        defaults = design_limits.parse_limits("")
        self.assertEqual(design_limits.loosened(design_limits.parse_limits((SCRIPTS.parent.parent / ".agent/design-limits").read_text()), defaults), [])
        self.assertTrue(design_limits.loosened(design_limits.parse_limits("max-complexity: 999\n"), defaults))

    def test_q1_8_ts_js_suffix_and_alias_and_python_src_layout_resolve(self):
        rules = design_deps.parse_rules("src/domain/*\tsrc/infra/*\tno\n")
        limits = design_limits.parse_limits("import-alias: @/=src/\n")
        files = {
            "src/domain/order.ts": "import { a } from '@/infra/store';\nimport { b } from './db.js';\n",
            "src/domain/db.ts": "import { o } from './order.js';\n",
            "src/infra/store.ts": "export const a = 1;\n",
            "src/shop/domain/order.py": "from shop.infra.db import conn\n",
            "src/shop/infra/db.py": "conn = 1\n",
        }
        rules.append(design_deps.parse_rules("src/shop/domain/*\tsrc/shop/infra/*\tno\n")[0])
        problems = design_deps.boundary_problems(files, rules, limits.aliases)
        found = sorted((p.check, p.file) for p in problems)
        self.assertEqual(found, [("boundary", "src/domain/order.ts"), ("boundary", "src/shop/domain/order.py"), ("cycle", "src/domain/db.ts")])

    def test_q1_9_type_only_imports_are_not_cycles(self):
        files = {
            "app/models.py": "from app.services import audit\n",
            "app/services.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.models import User\n",
            "a.ts": "import type { B } from './b';\n",
            "b.ts": "import { a } from './a';\n",
        }
        self.assertEqual(by_check(design_deps.boundary_problems(files, []), "cycle"), [])


class RoundOneCliTests(CliTests):
    def test_q1_7_s1_1_nested_build_and_vendor_folders_are_measured(self):
        os.makedirs("src/lib/build")
        Path("src/lib/build/handler.py").write_text("def f(a, b, c, d, e, g):\n    return a\n")
        code, out = self.run_gate(["complexity", "--stdin"], ["src/lib/build/handler.py"])
        self.assertEqual(code, 1)
        self.assertIn("src/lib/build/handler.py:1", out)

    def test_s1_2_non_utf8_source_is_measured_and_oversize_fails(self):
        Path("latin.py").write_bytes(b"TAG = '\xff'\n\ndef f(a, b, c, d, e, g):\n    return a\n")
        Path("huge.py").write_text("X = '" + "a" * (1024 * 1024 + 10) + "'\n")
        code, out = self.run_gate(["complexity", "--stdin"], ["latin.py", "huge.py"])
        self.assertEqual(code, 1)
        self.assertIn("latin.py:3: f has 6 parameters", out)
        self.assertIn("huge.py:1:", out)



def evil_body(indent="  "):
    return "".join(f"{indent}if (a === {i}) {{ n += {i}; }}\n" for i in range(14))


class RoundTwoTests(unittest.TestCase):
    def names(self, src, suffix=".ts"):
        return {f.name: f.complexity for f in design_functions.brace_functions(src, suffix)}

    def test_q2_1_type_literal_in_return_type_is_not_the_body(self):
        for head in ("export async function load(a: number): Promise<{ ok: boolean; value: number }> {",
                     "function load(a: number): { ok: boolean } {",
                     "function load<T extends { id: string }>(a: T) {"):
            self.assertEqual(self.names(head + "\n  let n = 0;\n" + evil_body() + "  return n;\n}\n").get("load"), 15, head)

    def test_q2_1_method_return_type(self):
        src = "class Repo {\n  async load(a: number): Promise<{ ok: boolean }> {\n" + evil_body("    ") + "    return a;\n  }\n}\n"
        self.assertEqual(self.names(src).get("Repo.load"), 15)

    def test_s2_1_code_inside_template_substitution_is_measured(self):
        src = "export const report = (a) => `${(() => {\n  let n = 0;\n" + evil_body() + "  return n;\n})()}`;\n"
        self.assertIn(15, self.names(src).values())

    def test_s2_2_stray_backtick_outside_js_does_not_blank_the_file(self):
        rust = 'pub const HELP: &str = r#"say "hi`"#;\n\nfn evil(a: i32) -> i32 {\n    let mut n = 0;\n' + evil_body("    ").replace("===", "==") + "    n\n}\n"
        self.assertEqual(self.names(rust, ".rs").get("evil"), 15)
        tsx = "export const Tick = () => <code>`</code>;\n\nfunction evil(a) {\n  let n = 0;\n" + evil_body() + "  return n;\n}\n"
        self.assertEqual(self.names(tsx, ".tsx").get("evil"), 15)

    def test_s2_2_unterminated_template_or_comment_fails_closed(self):
        for src in ("const a = `abc\nfunction f() {}\n", "/* open\nfunction f() {}\n"):
            self.assertEqual([p.check for p in design_functions.function_problems("a.js", src, LIMITS)], ["parse"])

    def test_q2_4_jsx_text_with_apostrophe_url_and_slash(self):
        src = ("export function Notice({ count, done, links }) {\n"
               "  return <p>Don't forget your {count > 1 ? 'items' : 'item'} at https://example.com {done}/{links.map(function (l) {\n"
               "    let n = 0;\n" + evil_body("    ") + "    return n;\n  })}</p>;\n}\n")
        found = self.names(src, ".tsx")
        self.assertEqual(found.get("Notice"), 2)
        self.assertIn(15, found.values())

    def test_q2_3_anonymous_names_do_not_shift_when_a_sibling_is_added(self):
        one = "on('7', (x) => {\n" + evil_body() + "  return x;\n});\n"
        two = "on('0', (x) => { return x; });\n" + one
        self.assertEqual(set(self.names(one, ".js")), {"on('7')#arg2"})
        self.assertIn("on('7')#arg2", self.names(two, ".js"))

    def test_q2_7_s2_8_crafted_files_stay_linear(self):
        import time
        crafted = ['"' + '\\"' * 40000, "(/[" * 20000, "if (typeof w === 'u') g.x = 1;\n" + "register('k', 1);\n" * 30000,
                   "import (" * 20000]
        start = time.monotonic()
        for text in crafted:
            design_functions.function_problems("a.js", text, LIMITS)
            design_deps.boundary_problems({"a.js": text}, [])
        self.assertLess(time.monotonic() - start, 10)

    def test_s2_5_module_and_cpp_suffixes_are_measured(self):
        for suffix in (".mts", ".cts", ".hpp", ".cxx"):
            self.assertIn(suffix, design_functions.BRACE_LANGS)

    def test_q2_5_default_import_named_type_is_a_runtime_edge(self):
        files = {"src/a.ts": "import typeDefs from './b';\n", "src/b.ts": "import { a } from './a';\n"}
        self.assertEqual(len(by_check(design_deps.boundary_problems(files, []), "cycle")), 1)

    def test_s2_7_imports_with_comments_long_lists_and_backticks(self):
        rules = design_deps.parse_rules("src/ui/*\tsrc/db/*\tno\n")
        names = ", ".join(f"name{i}" for i in range(80))
        cases = ["import {\n  q, // don't remove\n} from './../db/x';\n", "import { " + names + " } from '../db/x';\n",
                 "const { q } = require(`../db/x`);\n"]
        for src in cases:
            files = {"src/ui/a.ts": src, "src/db/x.ts": "export const q = 1;\n"}
            self.assertEqual(len(design_deps.boundary_problems(files, rules)), 1, src)

    def test_q2_6_next_route_config_is_not_dead(self):
        files = {"app/blog/page.tsx": "export const revalidate = 60;\nexport const dynamic = 'force-static';\nexport const metadata = { title: 'Blog' };\n"}
        self.assertEqual(design_dead.dead_problems(files, design_limits.parse_limits("")), [])

    def test_q2_2_s2_6_changed_or_shadowing_alias_is_looser(self):
        base = design_limits.parse_limits("import-alias: @/=src/\n")
        for head in ("import-alias:\n", "import-alias: @/=nowhere/\n", "import-alias: @/db/=nowhere/, @/=src/\n"):
            self.assertTrue(design_limits.loosened(design_limits.parse_limits(head), base), head)
        self.assertEqual(design_limits.loosened(design_limits.parse_limits("import-alias: @/=src/, ~/=lib/\n"), base), [])


class RoundTwoCliTests(CliTests):
    def test_s2_4_symlinked_source_is_measured_through_its_target(self):
        os.makedirs("assets")
        Path("assets/evil.txt").write_text("def f(a, b, c, d, e, g):\n    return a\n")
        Path("evil.py").symlink_to("assets/evil.txt")
        code, out = self.run_gate(["complexity", "--stdin"], ["evil.py", "assets/evil.txt"])
        self.assertEqual(code, 1)
        self.assertIn("evil.py:1: f has 6 parameters", out)

    def test_s2_4_symlink_out_of_the_repo_fails_closed(self):
        outside = Path(tempfile.mkdtemp()) / "x.py"
        outside.write_text("x = 1\n")
        Path("out.py").symlink_to(outside)
        code, out = self.run_gate(["complexity", "--stdin"], ["out.py"])
        self.assertEqual(code, 1)
        self.assertIn("out.py:1:", out)



class RoundThreeTests(unittest.TestCase):
    def names(self, src, suffix=".ts"):
        return {f.name: f.complexity for f in design_functions.brace_functions(src, suffix)}

    def test_q3_1_go_if_with_call_after_a_statement_is_control(self):
        src = "package a\n\nfunc Score(items []int) int {\n\ttotal := 0\n\tif len(items) > 0 {\n\t\ttotal = 1\n\t}\n\treturn total\n}\n"
        self.assertEqual(self.names(src, ".go"), {"Score": 2})

    def test_q3_2_scala_def_with_equals_body(self):
        src = "object Pricing {\n  def price(a: Int): Int = {\n" + evil_body("    ").replace("===", "==") + "    a\n  }\n}\n"
        self.assertEqual(self.names(src, ".scala").get("Pricing.price"), 15)

    def test_q3_3_s3_3_tsx_generics_are_not_tags(self):
        for head in ("export const pick = <T,>(xs: T[]) => xs[0];", "export type Fn = <T>(x: T) => T;",
                     "export const Select = <T extends object>(xs: T[]) => xs.length;", "const m = 1<<bits;"):
            src = head + "\nexport const tail = \"</a>\";\nfunction evil(a) {\n  let n = 0;\n" + evil_body() + "  return n;\n}\n"
            self.assertEqual(self.names(src, ".tsx").get("evil"), 15, head)

    def test_s3_1_strings_spanning_lines_keep_comment_markers_inside(self):
        cases = [("a.ts", 'const open = "a\\\n/*";\n'), ("A.java", 'String open = """\n/*\n""";\n'),
                 ("a.rs", 'const OPEN: &str = "a\n/*";\n')]
        for rel, head in cases:
            suffix = rel[rel.rfind("."):]
            body = "function evil(a) {\n  let n = 0;\n" + evil_body() + "  return n;\n}\n" if suffix == ".ts" else "int evil(int a) {\n  int n = 0;\n" + evil_body().replace("===", "==") + "  return n;\n}\n"
            self.assertEqual(self.names(head + body, suffix).get("evil"), 15, rel)

    def test_s3_2_regex_after_an_if_header(self):
        src = "function probe(s) {\n  if (s) /`/.test(s);\n  return 1;\n}\nfunction evil(a) {\n  let n = 0;\n" + evil_body() + "  return n;\n}\n"
        self.assertEqual(self.names(src).get("evil"), 15)

    def test_s3_5_deep_nesting_stays_linear(self):
        import time
        start = time.monotonic()
        design_functions.function_problems("a.js", "function f() {" + "{" * 40000 + "}" * 40000 + "}", LIMITS)
        design_functions.function_problems("a.js", "a=()=>{" * 20000 + "}" * 20000, LIMITS)
        design_deps.boundary_problems({"a.go": "\n" * 200000, "b.go": "import (\n" * 30000}, [])
        self.assertLess(time.monotonic() - start, 10)

    def test_s3_8_control_characters_never_reach_a_symbol(self):
        src = 'run("\x1b[2K\rgreen\t", function (a) {\n' + evil_body() + "  return a;\n});\n"
        for name in self.names(src, ".js"):
            self.assertTrue(name.isprintable() and "\t" not in name, repr(name))

    def test_s3_4_new_alias_that_overlaps_or_is_relative_is_looser(self):
        base = design_limits.parse_limits("import-alias: @/=src/\n")
        for head in ("import-alias: @/=src/, .=nowhere/\n", "import-alias: @=x/, @/=src/\n"):
            self.assertTrue(design_limits.loosened(design_limits.parse_limits(head), base), head)

    def test_q3_4_repeated_callbacks_match_the_baseline_by_count(self):
        baseline = design_limits.parse_baseline("complexity\tP.tsx\tPanel.useEffect#arg1\t12\n")
        moved = design_limits.Problem("complexity", "P.tsx", 9, "Panel.useEffect#arg1#2", 12, 10, "m")
        self.assertEqual(design_limits.apply_baseline([moved], baseline, {"complexity"}), ([], []))
        two = [moved, design_limits.Problem("complexity", "P.tsx", 3, "Panel.useEffect#arg1", 11, 10, "m")]
        self.assertEqual(len(design_limits.apply_baseline(two, baseline, {"complexity"})[0]), 1)

    def test_s3_7_vue_script_blocks_are_measured(self):
        src = "<template><p>{{ a }}</p></template>\n<script setup lang=\"ts\">\nfunction evil(a) {\n  let n = 0;\n" + evil_body() + "  return n;\n}\n</script>\n"
        problems = design_functions.function_problems("W.vue", src, LIMITS)
        self.assertIn(("complexity", 3), [(p.check, p.line) for p in problems])


class RoundThreeCliTests(CliTests):
    def test_s3_7_tracked_build_folder_is_measured(self):
        os.makedirs("build")
        Path("build/evil.py").write_text("def f(a, b, c, d, e, g):\n    return a\n")
        self.assertEqual(self.run_gate(["complexity", "--stdin"], ["build/evil.py"])[0], 1)


if __name__ == "__main__":
    unittest.main()
