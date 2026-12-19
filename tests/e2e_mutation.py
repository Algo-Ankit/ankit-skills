"""End to end: test_strength.py on throwaway git repos, the way agent-check runs it."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent"
PY = sys.executable
PROFILE = f"""runner: builtin
test-command: {PY} -m unittest discover -s tests -q
source: src/*
test: tests/*
invariant: src/money/*
boundary: src/api/*
time-budget: 60
min-mutants: 1
"""
AGE = "def is_adult(age):\n    return age >= 18\n"
WEAK = "import unittest\nfrom src.age import is_adult\n\nclass T(unittest.TestCase):\n    def test_old(self):\n        self.assertTrue(is_adult(40))\n"
STRONG = WEAK + "\n    def test_edge(self):\n        self.assertTrue(is_adult(18))\n        self.assertFalse(is_adult(17))\n"


def sh(cwd, *args, env=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, env={**os.environ, **(env or {})})


def repo(tmp, profile=PROFILE):
    root = Path(tempfile.mkdtemp(dir=tmp))
    (root / "scripts/agent").mkdir(parents=True)
    for name in ("mutants.py", "strength_profile.py", "mutation_runner.py", "test_strength.py"):
        shutil.copy(KIT / name, root / "scripts/agent" / name)
    (root / ".agent").mkdir()
    (root / ".agent/test-strength").write_text(profile)
    (root / "src").mkdir()
    (root / "src/__init__.py").write_text("")
    (root / "tests").mkdir()
    (root / "tests/__init__.py").write_text("")
    (root / ".gitignore").write_text(".agent/evidence/\n__pycache__/\n")
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "add", "-A")
    sh(root, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    return root


def commit(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    sh(root, "git", "add", "-A")
    sh(root, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "change")


def gate(root, command="mutate"):
    first = sh(root, "git", "rev-list", "--max-parents=0", "HEAD").stdout.strip()
    return sh(root, PY, "scripts/agent/test_strength.py", command, "--base", first)


def expect(result, code, needle, label):
    out = result.stdout + result.stderr
    assert result.returncode == code and needle in out, f"{label}: exit {result.returncode}, wanted {code} and {needle!r}\n{out}"


def main():
    passed = 0
    with tempfile.TemporaryDirectory() as tmp:
        root = repo(tmp)
        commit(root, {"src/age.py": AGE, "tests/test_age.py": WEAK})
        before = (root / "src/age.py").read_text()
        expect(gate(root), 1, "survived src/age.py:2: boundary `>=` -> `>`", "weak tests fail")
        assert (root / "src/age.py").read_text() == before and not sh(root, "git", "status", "--porcelain").stdout.strip(), "working tree touched"
        assert "result: fail" in (root / ".agent/evidence/mutation.md").read_text(), "evidence not written"
        commit(root, {"tests/test_age.py": STRONG})
        expect(gate(root), 0, "ok   changed code", "strong tests pass")
        passed += 2

        root = repo(tmp)
        commit(root, {"src/money/__init__.py": "", "src/money/fee.py": "def fee(paise):\n    return paise * 2 // 100\n",
                      "tests/test_fee.py": "import unittest\nfrom src.money.fee import fee\n\nclass T(unittest.TestCase):\n    def test_fee(self):\n        self.assertEqual(fee(10000), 200)\n"})
        expect(gate(root), 0, "ok   invariants", "killed invariant mutants pass")
        commit(root, {"src/money/fee.py": "def fee(paise):\n    return paise * 2 // 100\n\ndef is_free(paise):\n    return paise == 0\n"})
        expect(gate(root), 1, "FAIL invariants:", "an untested invariant line fails")
        passed += 2

        root = repo(tmp, PROFILE.replace("invariant: src/money/*\n", ""))
        commit(root, {"src/age.py": AGE, "tests/test_age.py": STRONG})
        expect(gate(root), 2, "invariant: none", "unstated invariants refused")
        root = repo(tmp)
        commit(root, {"src/age.py": AGE, "tests/test_age.py": WEAK.replace("is_adult(40)", "is_adult(4)")})
        expect(gate(root), 2, "tests fail with no mutant planted", "red baseline refused")
        passed += 2

        root = repo(tmp)
        loop = "def count(n):\n    i, step = 0, 1\n    while i < n:\n        i += step\n    return i\n"
        commit(root, {"src/loop.py": loop, "tests/test_loop.py": "import unittest\nfrom src.loop import count\n\nclass T(unittest.TestCase):\n    def test_c(self):\n        self.assertEqual(count(3), 3)\n"})
        start = time.monotonic()
        result = gate(root)
        assert time.monotonic() - start < 40, "a hanging mutant was not stopped"
        assert "survived src/loop.py:2: number `1` -> `0`" not in result.stdout, f"hang counted as survived\n{result.stdout}"
        passed += 1

        root = repo(tmp, PROFILE.replace("time-budget: 60", "time-budget: 1"))
        commit(root, {"src/money/__init__.py": "", "src/money/fee.py": "def fee(paise):\n    return paise * 2 // 100 + 0\n",
                      "tests/test_fee.py": "import unittest\nfrom src.money.fee import fee\n\nclass T(unittest.TestCase):\n    def test_fee(self):\n        self.assertEqual(fee(10000), 200)\n"})
        expect(gate(root), 1, "invariant mutants did not run", "budget cut before invariants fails")
        passed += 1

        root = repo(tmp)
        outside = Path(tmp) / "outside.py"
        outside.write_text("x = 1 == 1\n")
        (root / "src/link.py").symlink_to(outside)
        commit(root, {"tests/test_x.py": "import unittest\n"})
        expect(gate(root), 2, "symlink", "symlinked source refused")
        assert outside.read_text() == "x = 1 == 1\n", "file outside the repo changed"
        passed += 1

        root = repo(tmp)
        commit(root, {"src/api/orders.py": "def parse(s):\n    return s.strip()\n", "tests/test_orders.py": "import unittest\n"})
        expect(gate(root, "boundaries"), 1, "src/api/orders.py: add a property or fuzz test", "boundary without property test")
        commit(root, {"tests/test_orders.py": "from hypothesis import given\nfrom src.api.orders import parse\n\n@given(st.text())\ndef test_any(s):\n    parse(s)\n"})
        expect(gate(root, "boundaries"), 0, "every changed input boundary", "boundary with property test")
        passed += 2

        fake = f"{PY} tools/fake_stryker.py {{mutate}}"
        root = repo(tmp, f"runner: report\nreport-command: {fake}\nreport-file: out/report.json\nsource: src/*\ninvariant: none\nmin-mutants: 1\n")
        tool = ("import json, sys, pathlib\npathlib.Path('out').mkdir(exist_ok=True)\npathlib.Path('out/argv.txt').write_text(repr(sys.argv[1:]))\n"
                "m = [{'mutatorName': 'EqualityOperator', 'replacement': '!==', 'status': 'Survived', 'location': {'start': {'line': 1, 'column': 1}}}]\n"
                "pathlib.Path('out/report.json').write_text(json.dumps({'files': {'src/$(touch pwned).ts': {'mutants': m}}}))\n")
        commit(root, {"tools/fake_stryker.py": tool, "src/$(touch pwned).ts": "export const a = (x) => x === 1;\n", ".gitignore": "out/\n.agent/evidence/\n"})
        expect(gate(root), 1, "survived src/$(touch pwned).ts:1: EqualityOperator", "report runner survivor fails")
        assert not (root / "pwned").exists(), "a file name ran as a shell command"
        assert "src/$(touch pwned).ts:1-1" in (root / "out/argv.txt").read_text(), "ranges not passed to the tool"
        passed += 1
    print(f"e2e-mutation: {passed} scenarios pass")


if __name__ == "__main__":
    main()
