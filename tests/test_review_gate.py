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
led = sys.modules["review_ledger"]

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
        "fix": "In src/cart.ts:12 look the price up from the catalog by product id",
    }
    item.update(over)
    return item


def review(reviewer="quality", round_=1, findings=None, reopens=None):
    doc = {"reviewer": reviewer, "round": round_, "findings": findings if findings is not None else []}
    if reopens is not None:
        doc["reopens"] = reopens
    return json.dumps(doc)


def ledger_with(*reviews, head=HEAD):
    ledger = led.empty_ledger()
    for text in reviews:
        led.add(ledger, text, head)
    return ledger


class FormTests(unittest.TestCase):
    def test_valid_finding_is_kept_with_an_id(self):
        ledger = ledger_with(review(findings=[finding()]))
        self.assertEqual([f["id"] for f in ledger["findings"]], ["Q1-1"])
        self.assertEqual(ledger["findings"][0]["status"], "open")

    def test_finding_without_evidence_is_dropped(self):
        ledger = led.empty_ledger()
        dropped = led.add(ledger, review(findings=[finding(evidence="  "), finding(evidence="looks off")]), HEAD)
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
                    led.add(led.empty_ledger(), text, HEAD)

    def test_bad_finding_fields_are_refused(self):
        for bad in (finding(rating="Severe"), finding(file="/etc/passwd"), finding(file="../x.ts"),
                    finding(line=0), finding(line="12"), finding(problem=""), finding(problem="x" * 2001)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    led.add(led.empty_ledger(), review(findings=[bad]), HEAD)

    def test_input_is_bounded(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review(findings=[finding()] * 51), HEAD)
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), " " * (led.MAX_REVIEW_BYTES + 1), HEAD)

    def test_same_reviewer_and_round_twice_is_refused(self):
        ledger = ledger_with(review())
        with self.assertRaises(ValueError):
            led.add(ledger, review(), HEAD)


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.ledger = ledger_with(review(findings=[finding()]))

    def test_fixed_needs_a_check_and_mechanism(self):
        with self.assertRaises(ValueError):
            led.resolve(self.ledger, "Q1-1", "fixed")
        with self.assertRaises(ValueError):
            led.resolve(self.ledger, "Q1-1", "fixed", check="tests/cart.test.ts", mechanism="vibes")
        led.resolve(self.ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects", mechanism="test")
        self.assertEqual(self.ledger["findings"][0]["status"], "fixed")

    def test_rejected_needs_a_reason(self):
        with self.assertRaises(ValueError):
            led.resolve(self.ledger, "Q1-1", "rejected")
        led.resolve(self.ledger, "Q1-1", "rejected", reason="price comes from the catalog, line 9")
        self.assertEqual(self.ledger["findings"][0]["status"], "rejected")

    def test_prose_needs_a_reason(self):
        with self.assertRaises(ValueError):
            led.resolve(self.ledger, "Q1-1", "fixed", mechanism="prose")

    def test_unknown_id_is_refused(self):
        with self.assertRaises(ValueError):
            led.resolve(self.ledger, "Q9-9", "rejected", reason="x")

    def test_correction_is_an_open_high(self):
        led.correct(self.ledger, "Never trust a client price")
        added = self.ledger["findings"][-1]
        self.assertEqual((added["id"], added["rating"], added["status"]), ("H-1", "High", "open"))


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")
        (self.root / ".agent").mkdir()
        (self.root / ".agent/checks").write_text("".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED))

    def tearDown(self):
        self.tmp.cleanup()

    def decide(self, ledger, checks=GREEN, body=BODY, head=HEAD, required=led.DEFAULT_REQUIRED):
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

    def test_one_step_cannot_stand_in_for_many(self):
        name = "lint-types-boundaries-tests-secrets-deps-audit-dead-code-complexity"
        self.assertEqual(gate.missing_required([name], ["lint", "tests", "deps-audit"]), ["lint", "tests", "deps-audit"])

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
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        self.assertEqual(self.decide(ledger)[0], "changes")
        led.add(ledger, review("quality", 2), HEAD)
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_fix_is_re_reviewed_by_the_same_kind_of_reviewer(self):
        ledger = ledger_with(review("quality", 1), review("security", 1, [finding()]))
        led.resolve(ledger, "S1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(ledger, review("quality", 2), HEAD)
        self.assertEqual(self.decide(ledger)[0], "changes")
        led.add(ledger, review("security", 2), HEAD)
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_fixed_check_must_exist(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::no such test", mechanism="test")
        led.add(ledger, review("quality", 2), HEAD)
        verdict, reasons = self.decide(ledger)
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("Q1-1" in r for r in reasons))

    def test_fixed_check_cannot_escape_the_repo(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        with self.assertRaises(ValueError):
            led.resolve(ledger, "Q1-1", "fixed", check="../outside.ts", mechanism="test")

    def test_open_correction_needs_changes(self):
        ledger = self.clean()
        led.correct(ledger, "Use integer paise")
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


class FixAndRouteTests(unittest.TestCase):
    def test_finding_without_a_fix_is_refused(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review(findings=[finding(fix="")]), HEAD)

    def test_reopen_counts_attempts_and_routes_to_the_large_builder(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        self.assertEqual(led.route_finding(ledger, "Q1-1"), "sonnet")
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(ledger, review("quality", 2, reopens=["Q1-1"]), HEAD)
        self.assertEqual(led.find(ledger, "Q1-1")["status"], "open")
        self.assertEqual(led.route_finding(ledger, "Q1-1"), "sonnet")
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(ledger, review("quality", 3, reopens=["Q1-1"]), HEAD)
        self.assertEqual(led.route_finding(ledger, "Q1-1"), "opus")

    def test_reopen_of_unknown_or_unfixed_finding_is_refused(self):
        ledger = ledger_with(review("quality", 1, [finding()]))
        for reopens in (["Q9-9"], ["Q1-1"], "Q1-1"):
            with self.subTest(reopens=reopens):
                with self.assertRaises(ValueError):
                    led.add(ledger, review("quality", 2, reopens=reopens), HEAD)

    def test_sensitive_paths_route_the_build_to_the_large_model(self):
        globs = ["*auth*", "*payment*", "db/*"]
        self.assertEqual(led.route_paths(["src/ui/button.tsx", "README.md"], globs), "sonnet")
        self.assertEqual(led.route_paths(["src/ui/button.tsx", "src/payments/refund.ts"], globs), "opus")
        self.assertEqual(led.route_paths(["db/migrate/001.sql"], globs), "opus")

    def test_reviewers_always_use_the_large_model(self):
        self.assertEqual(led.REVIEWER_MODEL, "opus")


class CliTests(unittest.TestCase):
    def test_round_trip_through_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_path = root / "findings.json"
            for name in ("quality", "security"):
                (root / f"{name}.json").write_text(review(name))
                self.assertEqual(gate.main(["add", str(root / f"{name}.json"), "--head", HEAD], ledger_path=ledger_path), 0)
            (root / "checks.md").write_text(GREEN)
            (root / "pr.md").write_text(BODY)
            code = gate.main(["verdict", "--head", HEAD, "--checks", str(root / "checks.md"), "--body", str(root / "pr.md"),
                              "--root", str(root), "--write"], ledger_path=ledger_path)
            self.assertEqual(code, 0)
            self.assertIn(gate.START, (root / "pr.md").read_text())

    def test_usage_error_is_not_ready(self):
        self.assertEqual(gate.main([], ledger_path=Path("unused.json")), 3)

class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")
        (self.root / "README.md").write_text("it works\n")
        (self.root / ".agent").mkdir()
        (self.root / ".agent/checks").write_text("".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED) + "lint-extra: true\n")
        (self.root / ".agent/banned-patterns.tsv").write_text("console\\.log\\(\t*\tUse the logger.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def decide(self, ledger, head=HEAD):
        return gate.decide(ledger, GREEN.replace(HEAD, head), head, led.DEFAULT_REQUIRED, BODY, self.root)

    def test_review_needs_the_commit_it_saw(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review(), "")

    def test_latest_review_must_cover_head(self):
        ledger = ledger_with(review("quality"), review("security"), head="c" * 40)
        verdict, reasons = self.decide(ledger)
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("HEAD" in r for r in reasons))

    def test_re_review_recorded_before_the_fix_does_not_count(self):
        ledger = ledger_with(review("quality", 1, [finding(rating="Critical")]), review("security", 1), review("quality", 2))
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        self.assertEqual(self.decide(ledger)[0], "changes")
        led.add(ledger, review("quality", 3), HEAD)
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_rejecting_a_blocking_finding_needs_a_fresh_review(self):
        ledger = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        led.resolve(ledger, "Q1-1", "rejected", reason="the price comes from the catalog on line 9")
        self.assertEqual(self.decide(ledger)[0], "changes")
        led.add(ledger, review("quality", 2), HEAD)
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_human_correction_cannot_be_rejected_or_closed_with_prose(self):
        ledger = ledger_with(review("quality"), review("security"))
        led.correct(ledger, "Use integer paise")
        with self.assertRaises(ValueError):
            led.resolve(ledger, "H-1", "rejected", reason="disagree")
        with self.assertRaises(ValueError):
            led.resolve(ledger, "H-1", "fixed", mechanism="prose", reason="noted")

    def test_prose_cannot_close_critical_or_high(self):
        ledger = ledger_with(review("quality", 1, [finding(rating="Critical"), finding(rating="Medium")]))
        with self.assertRaises(ValueError):
            led.resolve(ledger, "Q1-1", "fixed", mechanism="prose", reason="hard to check")
        led.resolve(ledger, "Q1-2", "fixed", mechanism="prose", reason="naming is a judgment call")

    def test_fix_after_the_last_round_is_blocked(self):
        ledger = ledger_with(review("quality", 1), review("security", 1), review("quality", 2), review("quality", 3, [finding()]))
        led.resolve(ledger, "Q3-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        self.assertEqual(self.decide(ledger)[0], "blocked")

    def test_check_must_fit_its_mechanism(self):
        cases = [("README.md::it", "test", False), ("tests/cart.test.ts", "test", False),
                 ("tests/cart.test.ts::rejects client price", "test", True),
                 (".agent/banned-patterns.tsv::console", "banned-pattern", True), ("README.md::it", "banned-pattern", False),
                 (".agent/checks::lint", "check-step", True), (".agent/checks::nope", "check-step", False),
                 ("README.md", "lint", False)]
        for check, mechanism, ok in cases:
            with self.subTest(check=check, mechanism=mechanism):
                self.assertEqual(gate.check_exists(check, mechanism, self.root), ok)

    def test_no_op_required_step_does_not_count(self):
        (self.root / ".agent/checks").write_text("".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED if n != "tests") + "tests: true\n")
        verdict, reasons = self.decide(ledger_with(review("quality"), review("security")))
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("tests" in r and "does nothing" in r for r in reasons))

    def test_malformed_ledger_is_a_usage_error(self):
        for content in ("{}", "[]", '{"reviews": 1, "findings": []}', "nope"):
            with self.subTest(content=content):
                path = self.root / "findings.json"
                path.write_text(content)
                self.assertEqual(gate.main(["correct", "x"], ledger_path=path), 3)

    def test_reviewer_markdown_is_shown_as_code(self):
        ledger = ledger_with(review("quality", findings=[finding(rating="Low", problem="ping @boss see [x](http://evil) ![i](http://t)")]), review("security"))
        card = gate.scorecard("ready", [], ledger, GREEN)
        line = next(l for l in card.splitlines() if "Q1-1" in l)
        self.assertIn("`ping @boss see [x](http://evil) ![i](http://t)`", line)


if __name__ == "__main__":
    unittest.main()
