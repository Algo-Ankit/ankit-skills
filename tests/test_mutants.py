import dataclasses
import importlib.util
import random
import sys
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "mutants", Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent/mutants.py"
)
mutants = importlib.util.module_from_spec(SPEC)
sys.modules["mutants"] = mutants
SPEC.loader.exec_module(mutants)


def changes(path, text):
    return sorted((m.line, m.original, m.replacement) for m in mutants.sites(path, text))


class PythonSites(unittest.TestCase):
    def test_equality_flips(self):
        self.assertEqual(changes("a.py", "ok = a == b\n"), [(1, "==", "!=")])

    def test_strings_and_comments_are_never_touched(self):
        self.assertEqual(changes("a.py", 'x = "a == b"\ny = 2  # a == b and c\n'), [])

    def test_code_beside_a_string_is_still_mutated(self):
        self.assertEqual(changes("a.py", "s = 'a' + b\n"), [(1, "+", "-")])

    def test_multiline_docstring_is_skipped(self):
        text = 'def f():\n    """Return a == b\n    and 0 or 1.\n    """\n    return a\n'
        self.assertEqual(changes("a.py", text), [(5, "a", "None")])

    def test_logic_and_booleans(self):
        found = changes("a.py", "ok = not a and True\n")
        self.assertIn((1, "not ", ""), found)
        self.assertIn((1, "and", "or"), found)
        self.assertIn((1, "True", "False"), found)

    def test_boundaries_need_spaces(self):
        self.assertEqual(changes("a.py", "ok = age >= 18\n"), [(1, ">=", ">")])
        self.assertEqual(changes("a.py", "def f(x) -> int:\n"), [])
        self.assertEqual(changes("a.py", "x += 2\n"), [])

    def test_small_numbers_only(self):
        self.assertEqual(changes("a.py", "x = 0\n"), [(1, "0", "1")])
        self.assertEqual(changes("a.py", "x = 10\ny = 0.5\nz = 1e3\n"), [])

    def test_return_value(self):
        self.assertEqual(changes("a.py", "    return total\n"), [(1, "total", "None")])
        self.assertEqual(changes("a.py", "    return None\n    return\n"), [])


class CLikeSites(unittest.TestCase):
    def test_logic_bang_and_booleans(self):
        found = changes("a.ts", "if (a && !b) { return true; }\n")
        self.assertIn((1, "&&", "||"), found)
        self.assertIn((1, "!", ""), found)
        self.assertIn((1, "true", "false"), found)

    def test_strict_equality(self):
        self.assertEqual(changes("a.js", "a === b\nc !== d\n"), [(1, "===", "!=="), (2, "!==", "===")])

    def test_bang_equals_is_not_a_negation(self):
        self.assertEqual(changes("a.go", "ok := a != b\n"), [(1, "!=", "==")])

    def test_generics_and_arrows_untouched(self):
        self.assertEqual(changes("a.ts", "const f = (x: Array<number>) => x;\n"), [])

    def test_block_comment_and_template_string(self):
        text = "/* a == b\n   c && d */\nconst s = `x ${a == b}\ny`;\n"
        self.assertEqual(changes("a.ts", text), [(3, "==", "!=")])

    def test_line_comment(self):
        self.assertEqual(changes("a.go", "x := 1 // a == b\n"), [(1, "1", "0")])


class Edges(unittest.TestCase):
    def test_token_at_column_zero(self):
        self.assertEqual(changes("a.py", "True\n"), [(1, "True", "False")])

    def test_escaped_quotes_stay_inside_the_string(self):
        self.assertEqual(changes("a.py", 'x = "a\\" == b"\n'), [])

    def test_code_after_a_closed_block_comment(self):
        self.assertEqual(changes("a.ts", "/* c */ a == b\n"), [(1, "==", "!=")])

    def test_mutants_are_frozen_and_describe_themselves(self):
        m = mutants.sites("a.py", "ok = a == b\n")[0]
        with self.assertRaises(dataclasses.FrozenInstanceError):
            m.line = 2
        self.assertEqual(m.describe(), "a.py:1: equality `==` -> `!=`")
        self.assertEqual(mutants.Mutant("a.ts", 3, 0, "!", "", "negation").describe(), "a.ts:3: negation `!` -> `(removed)`")
        self.assertEqual(mutants.Mutant("a.ts", 3, 0, "", "x", "Op").describe(), "a.ts:3: Op -> `x`")

    def test_apply_refuses_a_changed_source(self):
        m = mutants.sites("a.py", "if a == b:\n")[0]
        with self.assertRaisesRegex(ValueError, "source changed"):
            m.apply("if a != b:\n")


class HasCode(unittest.TestCase):
    def test_only_code_counts(self):
        self.assertFalse(mutants.has_code("a.py", '"""doc"""\n# note\n\n'))
        self.assertTrue(mutants.has_code("a.py", "x\n"))
        self.assertFalse(mutants.has_code("a.ts", "/* a\n b */\n"))
        self.assertFalse(mutants.has_code("a.rb", "x = 1\n"))


class Unsupported(unittest.TestCase):
    def test_unknown_extension_has_no_sites(self):
        self.assertEqual(changes("a.sh", "[ \"$a\" == 1 ] && exit 0\n"), [])
        self.assertFalse(mutants.supported("run.sh"))
        self.assertTrue(mutants.supported("src/a.tsx"))


TOKENS = ["a", "b", "0", "1", "==", "!=", "<=", " < ", " + ", " - ", "and", "or", "not ",
          "True", "'x == y'", '"p + q"', "(", ")", " ", "f(a)"]


class MutantProperties(unittest.TestCase):
    def test_every_mutant_changes_only_code_and_keeps_lines(self):
        rng = random.Random(8)
        for _ in range(400):
            line = "".join(rng.choice(TOKENS) for _ in range(rng.randint(1, 12)))
            text = "x = 1\n" + line + "\ny = 2\n"
            for m in mutants.sites("p.py", text):
                if m.operator in ("call", "condition", "return"):
                    continue
                out = m.apply(text)
                self.assertNotEqual(out, text, (line, m))
                self.assertEqual(out.count("\n"), text.count("\n"))
                before, after = text.splitlines(), out.splitlines()
                self.assertEqual([i for i in range(len(before)) if before[i] != after[i]], [m.line - 1])
                for quoted in ("'x == y'", '"p + q"'):
                    self.assertEqual(text.count(quoted), out.count(quoted), (line, m))

    def test_string_only_lines_have_no_mutants(self):
        rng = random.Random(9)
        for _ in range(200):
            inner = "".join(rng.choice(["==", "+", "and", "0", "True", " ", "<="]) for _ in range(8))
            self.assertEqual(mutants.sites("p.py", f'x = "{inner}"\n'), [])
            self.assertEqual(mutants.sites("p.ts", f'const x = "{inner}";\n'), [])



class LineAndScannerEdges(unittest.TestCase):
    def test_multiline_returns_get_no_return_mutant(self):
        for text in ("    return (\n        a\n    )\n", "    return {\n", "  return [a,\n", "    return f(a,\n"):
            with self.subTest(text=text):
                self.assertEqual([m for m in mutants.sites("a.py", text) if m.operator == "return"], [])
        self.assertEqual([m.replacement for m in mutants.sites("a.ts", "return (a);\n") if m.operator == "return"], ["undefined"])

    def test_postfix_bang_is_not_a_negation(self):
        for text in ("println!(\"x\");\n", "const n = el!.value;\n", "val y = x!!\n", "f()!\n"):
            with self.subTest(text=text):
                self.assertEqual([m for m in mutants.sites("a.ts", text) if m.operator == "negation"], [])
        self.assertEqual([(m.original, m.replacement) for m in mutants.sites("a.ts", "if (!!ok) go();\n") if m.operator == "negation"],
                         [("!", "")])

    def test_lines_are_counted_by_newline_only(self):
        text = "# a\x0cb \u2028 c\r\nx = 0\r\n"
        self.assertEqual([(m.line, m.original) for m in mutants.sites("a.py", text)], [(2, "0")])
        m = mutants.sites("a.py", text)[0]
        self.assertEqual(m.apply(text), "# a\x0cb \u2028 c\r\nx = 1\r\n")

    def test_regex_literals_do_not_open_comments(self):
        text = "const r = /^\\/*/;\nconst s = x.replace(/a\\/[/*]b/g, '');\nif (a == b) go();\n"
        self.assertEqual([(m.line, m.original) for m in mutants.sites("a.ts", text) if m.operator == "equality"], [(3, "==")])
        self.assertEqual([(m.line, m.original) for m in mutants.sites("a.ts", "x = a / b / c == d\n") if m.operator == "equality"], [(1, "==")])

    def test_regex_edges(self):
        self.assertEqual([m.line for m in mutants.sites("a.ts", "const r = /abc\nif (a == b) go();\n") if m.operator == "equality"], [2])
        self.assertEqual([m for m in mutants.sites("a.ts", "const r = /[/]=== /;\n") if m.operator == "equality"], [])
        self.assertEqual([m.original for m in mutants.sites("a.ts", "x = b == c / d\n") if m.operator == "equality"], ["=="])
        self.assertEqual([m.original for m in mutants.sites("a.ts", "if (a == b) r = /x/;\n") if m.operator == "equality"], ["=="])

    def test_keywords_before_a_regex(self):
        self.assertEqual([m for m in mutants.sites("a.ts", "return /a==b/.test(s);\n") if m.operator == "equality"], [])

    def test_code_before_a_string_keeps_its_mutants(self):
        self.assertEqual([m.original for m in mutants.sites("a.ts", "if (a == b) s = \"q\";\n") if m.operator == "equality"], ["=="])
        self.assertIn("condition", {m.operator for m in mutants.sites("a.py", '    if name == "x":\n')})
        self.assertEqual([m.replacement for m in mutants.sites("a.py", '    return "x"\n') if m.operator == "return"], ["None"])
        self.assertEqual(mutants.sites("a.py", 'x = """\nif a:\n    return b\n"""\n'), [])

    def test_balanced(self):
        self.assertEqual([mutants.balanced(c) for c in ("f(a[1])", ")(", "(]", "((", "")], [True, False, False, False, True])

    def test_conditions_are_negated(self):
        found = {(m.operator, m.replacement) for m in mutants.sites("a.py", "    if user.can_edit(doc):\n")}
        self.assertIn(("condition", "not (user.can_edit(doc))"), found)
        found = {(m.operator, m.replacement) for m in mutants.sites("a.ts", "  if (user.canEdit(doc)) {\n")}
        self.assertIn(("condition", "!(user.canEdit(doc))"), found)
        self.assertEqual([m for m in mutants.sites("a.py", "if x: y = 1\n") if m.operator == "condition"], [])

    def test_bare_calls_are_removed(self):
        self.assertIn(("call", "pass"), {(m.operator, m.replacement) for m in mutants.sites("a.py", "    audit.log(event)\n")})
        self.assertIn(("call", "void 0;"), {(m.operator, m.replacement) for m in mutants.sites("a.ts", "  audit.log(event);\n")})
        for text in ("    x = f(a)\n", "    return f(a)\n", "    f(a,\n"):
            with self.subTest(text=text):
                self.assertEqual([m for m in mutants.sites("a.py", text) if m.operator == "call"], [])


class Interpolation(unittest.TestCase):
    def test_fstring_and_template_expressions_are_code(self):
        self.assertEqual(changes("a.py", 'x = f"{a == b} {{c == d}}"\n'), [(1, "==", "!=")])
        self.assertEqual(changes("a.py", 'x = "{a == b}"\n'), [])
        self.assertEqual(changes("a.ts", "s = `${a && b} {c && d}`;\n"), [(1, "&&", "||")])


class NoUncompilableLineMutants(unittest.TestCase):
    def test_continued_returns_and_special_conditions_are_skipped(self):
        for path, text in (("a.py", "    return a + \\\n        b\n"), ("a.py", "    return a and\n"),
                           ("a.go", "if v, err := f(); err != nil {\n"), ("a.java", "if (o instanceof Foo f) {\n"),
                           ("a.rs", "if let Some(x) = y {\n")):
            with self.subTest(text=text):
                self.assertEqual([m for m in mutants.sites(path, text) if m.operator in ("return", "condition")], [])


class RegexContext(unittest.TestCase):
    def test_division_and_jsx_are_not_regex(self):
        self.assertEqual([m.original for m in mutants.sites("a.ts", "    / n > 100 && a !== 7;\n") if m.operator == "logic"], ["&&"])
        self.assertEqual([m.original for m in mutants.sites("a.ts", "i++ / 2 && x / 3\n") if m.operator == "logic"], ["&&"])
        self.assertEqual([m.original for m in mutants.sites("a.tsx", "const p = <p>x</p>; if (a === b) go();\n") if m.operator == "equality"], ["==="])

    def test_regexes_between_code(self):
        found = [m.original for m in mutants.sites("a.ts", "const r = /=/; if (a == b) go(); const s = /x/;\n") if m.operator == "equality"]
        self.assertEqual(found, ["=="])

    def test_return_before_a_trailing_comment(self):
        self.assertEqual([m.apply('    return "a"# c\n') for m in mutants.sites("a.py", '    return "a"# c\n') if m.operator == "return"],
                         ['    return None# c\n'])


if __name__ == "__main__":
    unittest.main()
