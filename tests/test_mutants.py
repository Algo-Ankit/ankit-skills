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
        self.assertEqual(changes("a.py", "if a == b:\n    pass\n"), [(1, "==", "!=")])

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
        self.assertEqual(changes("a.py", "if age >= 18:\n"), [(1, ">=", ">")])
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
        self.assertEqual(changes("a.go", "if a != b {\n"), [(1, "!=", "==")])

    def test_generics_and_arrows_untouched(self):
        self.assertEqual(changes("a.ts", "const f = (x: Array<number>) => x;\n"), [])

    def test_block_comment_and_template_string(self):
        text = "/* a == b\n   c && d */\nconst s = `x ${a == b}\ny`;\n"
        self.assertEqual(changes("a.ts", text), [])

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
        m = mutants.sites("a.py", "if a == b:\n")[0]
        with self.assertRaises(dataclasses.FrozenInstanceError):
            m.line = 2
        self.assertEqual(m.describe(), "a.py:1: equality `==` -> `!=`")
        self.assertEqual(mutants.Mutant("a.ts", 3, 0, "!", "", "negation").describe(), "a.ts:3: negation `!` -> `(removed)`")
        self.assertEqual(mutants.Mutant("a.ts", 3, 0, "", "x", "Op").describe(), "a.ts:3: Op -> `x`")

    def test_apply_refuses_a_changed_source(self):
        m = mutants.sites("a.py", "if a == b:\n")[0]
        with self.assertRaisesRegex(ValueError, "source changed"):
            m.apply("if a != b:\n")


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


if __name__ == "__main__":
    unittest.main()
