import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "review_gate", Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent/review_gate.py"
)
gate = importlib.util.module_from_spec(SPEC)
sys.modules["review_gate"] = gate
SPEC.loader.exec_module(gate)

HEAD = "a" * 40
GREEN = f"# Checks\n\nhead: {HEAD}\ndirty: no\n\n" + "".join(
    f"- ok: {name} (1s)\n" for name in ("lint", "js-types", "boundaries", "tests", "secrets", "deps-audit", "dead-code", "complexity", "size", "no-new-comments")
)
BODY = "## What changed\nx\n\n## Evidence\n- [x] agent-check green\n- `npm test` tests/cart.test.ts: 12 passed\n"


def finding(**over):
    item = {
        "rating": "High",
        "file": "src/cart.ts",
        "line": 12,
        "problem": "Total trusts the client price",
        "evidence": "POST /cart with price=1 charges 1 paise; see tests/cart.test.ts",
    }
    item.update(over)
    return item


def review(reviewer="quality", round_=1, findings=None):
    return json.dumps({"reviewer": reviewer, "round": round_, "findings": findings if findings is not None else []})


def ledger_with(*reviews):
    ledger = gate.empty_ledger()
    for text in reviews:
        gate.add(ledger, text)
    return ledger


class FormTests(unittest.TestCase):
    def test_valid_finding_is_kept_with_an_id(self):
        ledger = ledger_with(review(findings=[finding()]))
        self.assertEqual([f["id"] for f in ledger["findings"]], ["Q1-1"])
        self.assertEqual(ledger["findings"][0]["status"], "open")

    def test_finding_without_evidence_is_dropped(self):
        ledger = gate.empty_ledger()
        dropped = gate.add(ledger, review(findings=[finding(evidence="  "), finding(evidence="looks off")]))
        self.assertEqual(ledger["findings"], [])
        self.assertEqual(len(dropped), 2)

    def test_failing_test_counts_as_evidence(self):
        ledger = ledger_with(review(findings=[finding(evidence="", failing_test="tests/cart.test.ts::rejects client price")]))
        self.assertEqual(len(ledger["findings"]), 1)

    def test_malformed_review_is_refused(self):
        for text in ("not json", "[]", review(reviewer="me"), review(round_=0), review(round_=4),
                     json.dumps({"reviewer": "quality", "round": 1, "findings": "x"})):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    gate.add(gate.empty_ledger(), text)

    def test_bad_finding_fields_are_refused(self):
        for bad in (finding(rating="Severe"), finding(file="/etc/passwd"), finding(file="../x.ts"),
                    finding(line=0), finding(line="12"), finding(problem=""), finding(problem="x" * 2001)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    gate.add(gate.empty_ledger(), review(findings=[bad]))

    def test_input_is_bounded(self):
        with self.assertRaises(ValueError):
            gate.add(gate.empty_ledger(), review(findings=[finding()] * 51))
        with self.assertRaises(ValueError):
            gate.add(gate.empty_ledger(), " " * (gate.MAX_REVIEW_BYTES + 1))

    def test_same_reviewer_and_round_twice_is_refused(self):
        ledger = ledger_with(review())
        with self.assertRaises(ValueError):
            gate.add(ledger, review())


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.ledger = ledger_with(review(findings=[finding()]))

    def test_fixed_needs_a_check_and_mechanism(self):
        with self.assertRaises(ValueError):
            gate.resolve(self.ledger, "Q1-1", "fixed")
        with self.assertRaises(ValueError):
            gate.resolve(self.ledger, "Q1-1", "fixed", check="tests/cart.test.ts", mechanism="vibes")
        gate.resolve(self.ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects", mechanism="test")
        self.assertEqual(self.ledger["findings"][0]["status"], "fixed")

    def test_rejected_needs_a_reason(self):
        with self.assertRaises(ValueError):
            gate.resolve(self.ledger, "Q1-1", "rejected")
        gate.resolve(self.ledger, "Q1-1", "rejected", reason="price comes from the catalog, line 9")
        self.assertEqual(self.ledger["findings"][0]["status"], "rejected")

    def test_prose_needs_a_reason(self):
        with self.assertRaises(ValueError):
            gate.resolve(self.ledger, "Q1-1", "fixed", mechanism="prose")

    def test_unknown_id_is_refused(self):
        with self.assertRaises(ValueError):
            gate.resolve(self.ledger, "Q9-9", "rejected", reason="x")

    def test_correction_is_an_open_high(self):
        gate.correct(self.ledger, "Never trust a client price")
        added = self.ledger["findings"][-1]
        self.assertEqual((added["id"], added["rating"], added["status"]), ("H-1", "High", "open"))


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")

    def tearDown(self):
        self.tmp.cleanup()

    def decide(self, ledger, checks=GREEN, body=BODY, head=HEAD, required=gate.DEFAULT_REQUIRED):
        return gate.decide(ledger, checks, head, required, body, self.root)

    def clean(self):
        return ledger_with(review("quality"), review("security"))

    def test_ready_when_green_reviewed_and_proven(self):
        self.assertEqual(self.decide(self.clean())[0], "ready")

    def test_light_mode_combined_review_is_enough(self):
        self.assertEqual(self.decide(ledger_with(review("combined")))[0], "ready")

    def test_missing_reviewer_needs_changes(self):
        verdict, reasons = self.decide(ledger_with(review("quality")))
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("security" in r for r in reasons))

    def test_failed_or_missing_checks_need_changes(self):
        for checks in ("", GREEN + "- FAIL: tests\n", GREEN.replace(HEAD, "b" * 40), GREEN.replace("dirty: no", "dirty: yes")):
            with self.subTest(checks=checks[-30:]):
                self.assertEqual(self.decide(self.clean(), checks=checks)[0], "changes")

    def test_required_check_missing_needs_changes(self):
        verdict, reasons = self.decide(self.clean(), checks=GREEN.replace("- ok: dead-code (1s)\n", ""))
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("dead-code" in r for r in reasons))

    def test_required_names_match_whole_words(self):
        self.assertEqual(gate.missing_required(["py-lint", "js-types"], ["lint", "types"]), [])
        self.assertEqual(gate.missing_required(["lint-staged"], ["lint"]), [])
        self.assertEqual(gate.missing_required(["unlinted"], ["lint"]), ["lint"])

    def test_open_medium_needs_changes_open_low_does_not(self):
        ledger = ledger_with(review("quality", findings=[finding(rating="Medium")]), review("security"))
        self.assertEqual(self.decide(ledger)[0], "changes")
        ledger = ledger_with(review("quality", findings=[finding(rating="Low")]), review("security"))
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_open_high_after_three_rounds_is_blocked(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1), review("quality", 2), review("quality", 3))
        self.assertEqual(self.decide(ledger)[0], "blocked")

    def test_fix_must_be_re_reviewed_by_a_fresh_round(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        gate.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        self.assertEqual(self.decide(ledger)[0], "changes")
        gate.add(ledger, review("quality", 2))
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_fix_is_re_reviewed_by_the_same_kind_of_reviewer(self):
        ledger = ledger_with(review("quality", 1), review("security", 1, [finding()]))
        gate.resolve(ledger, "S1-1", "fixed", check="tests/cart.test.ts", mechanism="test")
        gate.add(ledger, review("quality", 2))
        self.assertEqual(self.decide(ledger)[0], "changes")
        gate.add(ledger, review("security", 2))
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_fixed_check_must_exist(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        gate.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::no such test", mechanism="test")
        gate.add(ledger, review("quality", 2))
        verdict, reasons = self.decide(ledger)
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("Q1-1" in r for r in reasons))

    def test_fixed_check_cannot_escape_the_repo(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        with self.assertRaises(ValueError):
            gate.resolve(ledger, "Q1-1", "fixed", check="../outside.ts", mechanism="test")

    def test_open_correction_needs_changes(self):
        ledger = self.clean()
        gate.correct(ledger, "Use integer paise")
        self.assertEqual(self.decide(ledger)[0], "changes")

    def test_missing_proof_needs_changes(self):
        for body in ("", "## Evidence\n- [ ] agent-check green\n", "## Evidence\n- Not run: no browser\n",
                     "## Evidence\n<!-- paste here -->\n## Risk\n- low\n"):
            with self.subTest(body=body):
                self.assertEqual(self.decide(self.clean(), body=body)[0], "changes")


class ScorecardTests(unittest.TestCase):
    def test_block_is_inserted_then_replaced(self):
        ledger = ledger_with(review("quality", findings=[finding(rating="Low")]), review("security"))
        card = gate.scorecard("ready", [], ledger, GREEN)
        body = gate.write_block("## What changed\nx\n", card)
        self.assertIn(gate.START, body)
        again = gate.write_block(body, gate.scorecard("changes", ["checks red"], ledger, GREEN))
        self.assertEqual(again.count(gate.START), 1)
        self.assertIn("needs changes", again)
        self.assertIn("## What changed", again)

    def test_reviewer_text_cannot_break_the_table_or_block(self):
        ledger = ledger_with(review("quality", findings=[finding(rating="Low", problem="a | b\n" + gate.END + " <script>")]), review("security"))
        card = gate.scorecard("ready", [], ledger, GREEN)
        self.assertEqual(card.count(gate.END), 1)
        self.assertNotIn("<script>", card)
        self.assertNotIn("a | b", card)


class CliTests(unittest.TestCase):
    def test_round_trip_through_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_path = root / "findings.json"
            for name in ("quality", "security"):
                (root / f"{name}.json").write_text(review(name))
                self.assertEqual(gate.main(["add", str(root / f"{name}.json")], ledger_path=ledger_path), 0)
            (root / "checks.md").write_text(GREEN)
            (root / "pr.md").write_text(BODY)
            code = gate.main(["verdict", "--head", HEAD, "--checks", str(root / "checks.md"), "--body", str(root / "pr.md"),
                              "--root", str(root), "--write"], ledger_path=ledger_path)
            self.assertEqual(code, 0)
            self.assertIn(gate.START, (root / "pr.md").read_text())

    def test_usage_error_is_not_ready(self):
        self.assertEqual(gate.main([], ledger_path=Path("unused.json")), 3)


if __name__ == "__main__":
    unittest.main()
