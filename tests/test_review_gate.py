import tempfile
import time
import unittest
from pathlib import Path

from gate_fixtures import BODY, GREEN, HEAD, finding, gate, led, ledger_with, proof_kw, review, ACCEPT, write_proof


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
        return gate.decide(ledger, checks, head, required, body, self.root, **proof_kw(head))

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

    def test_required_names_match_exactly(self):
        self.assertEqual(gate.missing_required(["lint", "types"], ["lint", "types"]), [])
        self.assertEqual(gate.missing_required(["py-lint", "lint-staged", "unlinted"], ["lint"]), ["lint"])

    def test_one_step_cannot_stand_in_for_many(self):
        self.assertEqual(gate.missing_required(["lint-types"], ["lint", "types"]), ["lint", "types"])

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

    def test_no_run_proof_holds_and_never_reads_as_ready(self):
        verdict, reasons = gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root, acceptance=ACCEPT)
        self.assertEqual(verdict, "hold")
        self.assertTrue(any("no proof" in r for r in reasons))
        verdict, _ = gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root)
        self.assertEqual(verdict, "hold")
        verdict, reasons = gate.decide(self.clean(), GREEN.replace("- ok: lint", "- FAIL: lint"), HEAD, led.DEFAULT_REQUIRED, BODY,
                                       self.root, acceptance=ACCEPT)
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("no proof" in r for r in reasons))

    def test_the_verdict_reads_proof_only_from_the_run_it_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_path = root / "findings.json"
            for name in ("quality", "security"):
                (root / f"{name}.json").write_text(review(name))
                gate.main(["add", str(root / f"{name}.json"), "--head", HEAD], ledger_path=ledger_path)
            (root / "checks.md").write_text(GREEN)
            (root / "pr.md").write_text(BODY)
            args = write_proof(root)
            base = ["verdict", "--head", HEAD, "--checks", str(root / "checks.md"), "--body", str(root / "pr.md"), "--root", str(root)]
            self.assertEqual(gate.main(base + args[:2], ledger_path=ledger_path), 4)
            self.assertEqual(gate.main(base + args, ledger_path=ledger_path), 0)

    def test_the_written_scorecard_never_counts_as_an_evidence_claim(self):
        ledger = ledger_with(review("quality", 1, [finding(rating="Medium")]), review("security"))
        card = gate.scorecard("hold", ["no proof: run verify-app.sh", "a | b <c>"], ledger, GREEN)
        body = gate.write_block(gate.write_block(BODY, card), card)
        self.assertEqual(body.count(gate.START), 1)
        self.assertEqual(gate.pg.evidence_problems(body, ["lint", "tests"], ["cart-total"]), [])

    def test_dropping_start_from_a_served_base_still_needs_the_attack_pass(self):
        served = "start: npm run start\nurl: http://127.0.0.1:3000\n"
        kw = proof_kw(HEAD)
        verdict, reasons = gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root, base_app=served, **kw)
        self.assertEqual(verdict, "blocked")
        self.assertFalse(any("rounds used" in r for r in reasons))
        self.assertTrue(any("attack has no proof" in r for r in reasons))
        self.assertTrue(any("stops serving the app" in r for r in reasons))
        kw["proof"] = gate.pg.ci_proof(ACCEPT, HEAD, True, "")
        verdict, reasons = gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root, base_app=served, **kw)
        self.assertNotEqual(verdict, "ready")
        (self.root / ".agent/app").write_text(served)
        kw["proof"] = gate.pg.ci_proof(ACCEPT, HEAD, True, served)
        self.assertEqual(gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root, base_app=served, **kw)[0], "ready")

    def test_proof_must_come_from_the_code_head(self):
        verdict, reasons = gate.decide(self.clean(), GREEN, HEAD, led.DEFAULT_REQUIRED, BODY, self.root, **proof_kw("b" * 40))
        self.assertEqual(verdict, "hold")
        self.assertTrue(any("another commit" in r for r in reasons))

    def test_missing_proof_holds(self):
        for body in ("", "## Evidence\n- [ ] agent-check green\n", "## Evidence\n- Not run: no browser\n",
                     "## Evidence\n<!-- paste here -->\n## Risk\n- low\n"):
            with self.subTest(body=body):
                self.assertEqual(self.decide(self.clean(), body=body)[0], "hold")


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


class PlanTests(unittest.TestCase):
    SENSITIVE = led.DEFAULT_SENSITIVE

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "tests").mkdir()
        (self.root / "tests/x.test.ts").write_text("it('y', () => {})\n")

    def plan(self, ledger, changed=("src/ui/list.ts",), head=HEAD):
        return gate.plan(ledger, list(changed), head, self.SENSITIVE, self.root)

    def test_first_pass_is_two_strong_reviewers(self):
        self.assertEqual(self.plan(led.empty_ledger())[0], "quality+security")

    def test_small_fix_round_gets_one_fresh_checker(self):
        ledger = ledger_with(review("quality", 1, [finding(file="src/ui/list.ts")]), review("security", 1), head="c" * 40)
        led.resolve(ledger, "Q1-1", "fixed", check="tests/x.test.ts::y", mechanism="test")
        self.assertEqual(self.plan(ledger)[0], "combined")

    def test_sensitive_change_critical_or_security_fix_gets_both_again(self):
        ledger = ledger_with(review("quality", 1), review("security", 1), head="c" * 40)
        self.assertEqual(self.plan(ledger, ["src/payments/refund.ts"])[0], "quality+security")
        for rating, reviewer in (("Critical", "quality"), ("Medium", "security")):
            with self.subTest(rating=rating, reviewer=reviewer):
                ledger = ledger_with(review(reviewer, 1, [finding(rating=rating, file="src/ui/list.ts")]),
                                     review("quality" if reviewer == "security" else "security", 1), head="c" * 40)
                led.resolve(ledger, ledger["findings"][0]["id"], "fixed", check="tests/x.test.ts::y", mechanism="test")
                self.assertEqual(self.plan(ledger)[0], "quality+security")

    def test_nothing_to_confirm_and_reviews_on_head_ends_early(self):
        ledger = ledger_with(review("quality", 1), review("security", 1))
        self.assertEqual(self.plan(ledger, [])[0], "none")

    def test_no_rounds_left_goes_to_the_human(self):
        ledger = ledger_with(review("quality", 1), review("security", 1), review("combined", 2), review("combined", 3), head="c" * 40)
        self.assertEqual(self.plan(ledger)[0], "human")

    def test_a_missing_check_plans_fix_not_a_review(self):
        ledger = ledger_with(review("quality", 1, [finding(file="src/ui/list.ts")]), review("security", 1))
        led.resolve(ledger, "Q1-1", "fixed", check="tests/x.test.ts::does not exist", mechanism="test")
        self.assertEqual(self.plan(ledger)[0], "fix")

    def test_a_closed_critical_needs_its_own_kind_not_a_combined_checker(self):
        root = Path(tempfile.mkdtemp())
        (root / "tests").mkdir()
        (root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")
        ledger = ledger_with(review("security", 1, [finding(rating="Critical", file="src/ui/a.ts")]), review("quality", 1))
        led.resolve(ledger, "S1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(ledger, review("combined", 2), HEAD)
        problems, _ = gate.review_problems(ledger, root, HEAD)
        self.assertTrue(any("S1-1" in p for p in problems))


class EnforcedPlanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "tests").mkdir()
        (self.root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")
        self.check = "tests/cart.test.ts::rejects client price"

    def problems(self, ledger, changed=()):
        return gate.review_problems(ledger, self.root, HEAD, list(changed), led.DEFAULT_SENSITIVE)[0]

    def test_confirmers_follow_the_finding_not_the_reviewer(self):
        cases = [({"reviewer": "combined", "kind": "security", "rating": "Medium"}, {"security"}),
                 ({"reviewer": "combined", "kind": "quality", "rating": "Critical"}, {"quality"}),
                 ({"reviewer": "combined", "kind": "quality", "rating": "Medium"}, {"quality", "combined"}),
                 ({"reviewer": "security", "kind": "security", "rating": "Low"}, {"security"}),
                 ({"reviewer": "human", "kind": "", "rating": "High"}, {"quality", "security"})]
        for finding_, kinds in cases:
            with self.subTest(finding=finding_):
                self.assertEqual(gate.confirming_kinds(finding_), kinds)

    def test_combined_light_mode_finding_is_confirmed_by_the_escalated_reviewers(self):
        ledger = ledger_with(review("combined", 1, [finding(rating="Medium", file="src/ui/a.ts", kind="security")]))
        led.resolve(ledger, "C1-1", "fixed", check=self.check, mechanism="test")
        self.assertEqual(gate.plan(ledger, [], HEAD, led.DEFAULT_SENSITIVE, self.root)[0], "quality+security")
        led.add(ledger, review("quality", 2), HEAD)
        led.add(ledger, review("security", 2), HEAD)
        self.assertEqual(self.problems(ledger), [])
        self.assertEqual(gate.plan(ledger, [], HEAD, led.DEFAULT_SENSITIVE, self.root)[0], "none")

    def test_a_security_fix_needs_a_security_reviewer_not_a_combined_checker(self):
        ledger = ledger_with(review("quality", 1), review("security", 1, [finding(rating="Medium", file="src/ui/a.ts")]))
        led.resolve(ledger, "S1-1", "fixed", check=self.check, mechanism="test")
        led.add(ledger, review("combined", 2), HEAD)
        self.assertTrue(any("S1-1" in p for p in self.problems(ledger)))

    def test_a_sensitive_pr_needs_a_separate_security_review_on_head(self):
        ledger = ledger_with(review("combined", 1))
        self.assertTrue(any("sensitive" in p for p in self.problems(ledger, ["src/payments/refund.ts"])))
        self.assertEqual(self.problems(ledger, ["src/ui/list.ts"]), [])
        ledger = ledger_with(review("quality", 1), review("security", 1))
        self.assertEqual(self.problems(ledger, ["src/payments/refund.ts"]), [])

    def test_plan_never_says_none_while_the_verdict_still_wants_a_review(self):
        ledger = ledger_with(review("quality", 1))
        self.assertEqual(gate.plan(ledger, [], HEAD, led.DEFAULT_SENSITIVE, self.root)[0], "quality+security")

    def test_stale_reviews_after_the_last_round_block_for_the_human(self):
        ledger = ledger_with(review("quality", 1), review("security", 1), review("combined", 2), review("combined", 3), head="c" * 40)
        problems, stuck = gate.review_problems(ledger, self.root, HEAD, [], led.DEFAULT_SENSITIVE)
        self.assertTrue(stuck)


class WideningTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "tests").mkdir()
        (self.root / "tests/cart.test.ts").write_text("it('rejects client price', () => {})\n")

    def ledger(self):
        ledger = ledger_with(review("quality", 1, [finding(rating="Medium", file="src/ui/list.ts")]), review("security", 1), head="c" * 40)
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        return ledger

    def plan(self, ledger, paths, kinds=("quality", "security")):
        return gate.plan(ledger, [], HEAD, led.DEFAULT_SENSITIVE, self.root, [(k, p) for k in kinds for p in paths])[0]

    def problems(self, ledger, records):
        return gate.review_problems(ledger, self.root, HEAD, [], led.DEFAULT_SENSITIVE, records)[0]

    def test_fix_inside_the_finding_and_its_tests_stays_one_checker(self):
        self.assertEqual(gate.widening(self.ledger(), ["src/ui/list.ts", "tests/list.test.ts", "src/ui/test_list.py"]), [])
        self.assertEqual(self.plan(self.ledger(), ["src/ui/list.ts"]), "combined")

    def test_fix_that_changes_scope_or_a_guardrail_widens_to_two_reviewers(self):
        for path in ("src/billing/other.ts", "src/ui/new_feature.ts", ".github/workflows/ci.yml", "scripts/agent/agent-check.sh",
                     ".agent/checks", "AGENTS.md", ".claude/settings.json", "src/api/test-mode.ts", "src/spec/router.ts",
                     gate.UNKNOWN_RANGE):
            with self.subTest(path=path):
                self.assertTrue(gate.widening(self.ledger(), ["src/ui/list.ts", path]))
                self.assertEqual(self.plan(self.ledger(), ["src/ui/list.ts", path]), "quality+security")

    def test_verdict_refuses_a_lone_checker_on_a_widened_fix(self):
        ledger = self.ledger()
        led.add(ledger, review("combined", 2), HEAD)
        self.assertEqual(self.problems(ledger, [("quality", "src/ui/list.ts"), ("security", "src/ui/list.ts")]), [])
        bad = self.problems(ledger, [("quality", "src/ui/list.ts"), ("security", "AGENTS.md")])
        self.assertTrue(any("last security review changed scope or a guardrail" in p for p in bad))

    def test_a_widened_fix_stays_widened_after_a_later_lone_checker(self):
        ledger = self.ledger()
        led.add(ledger, review("combined", 2), HEAD)
        led.add(ledger, review("combined", 3), HEAD)
        records = [("quality", "src/orders.ts"), ("security", "src/orders.ts")]
        self.assertTrue(any("scope or a guardrail" in p for p in self.problems(ledger, records)))

    def test_lone_quality_review_does_not_clear_widening(self):
        ledger = self.ledger()
        led.add(ledger, review("quality", 2), HEAD)
        led.add(ledger, review("combined", 2), HEAD)
        records = [("security", "src/lib2.py")]
        self.assertTrue(any("security review changed scope" in p for p in self.problems(ledger, records)))
        self.assertEqual(self.plan(ledger, ["src/lib2.py"], kinds=("security",)), "quality+security")

    def test_widening_ignores_paths_the_pr_does_not_change(self):
        records = [("quality", "src/from_main.ts"), ("security", "src/from_main.ts")]
        problems = gate.review_problems(self.ledger(), self.root, "c" * 40, ["src/ui/list.ts"], led.DEFAULT_SENSITIVE, records)[0]
        self.assertFalse(any("scope or a guardrail" in p for p in problems))

    def test_fresh_reviewers_of_both_kinds_clear_it(self):
        ledger = self.ledger()
        led.add(ledger, review("combined", 2), HEAD)
        led.add(ledger, review("quality", 3), HEAD)
        led.add(ledger, review("security", 3), HEAD)
        self.assertEqual(self.problems(ledger, []), [])

    def test_round_labels_cannot_go_back(self):
        ledger = self.ledger()
        led.add(ledger, review("combined", 2), HEAD)
        with self.assertRaisesRegex(ValueError, "lower than a round"):
            led.add(ledger, review("combined", 1), HEAD)
        ledger["reviews"].append({"reviewer": "combined", "round": 1, "seq": 99, "head": HEAD})
        self.assertFalse(led.well_formed(ledger))

    def test_review_heads_must_be_commit_ids(self):
        ledger = self.ledger()
        ledger["reviews"][0]["head"] = "HEAD~1"
        self.assertFalse(led.well_formed(ledger))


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
                              "--root", str(root), "--write"] + write_proof(root), ledger_path=ledger_path)
            self.assertEqual(code, 0)
            self.assertIn(gate.START, (root / "pr.md").read_text())

    def test_ci_reads_required_checks_from_a_file_it_trusts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_path = root / "findings.json"
            for name in ("quality", "security"):
                (root / f"{name}.json").write_text(review(name))
                gate.main(["add", str(root / f"{name}.json"), "--head", HEAD], ledger_path=ledger_path)
            (root / "checks.md").write_text(GREEN)
            (root / "pr.md").write_text(BODY)
            (root / ".agent").mkdir()
            (root / ".agent/required-checks").write_text("lint\n")
            (root / "base-required").write_text("lint\nmutation-tests\n")
            args = ["verdict", "--head", HEAD, "--checks", str(root / "checks.md"), "--body", str(root / "pr.md"), "--root", str(root)]
            args += write_proof(root)
            self.assertEqual(gate.main(args, ledger_path=ledger_path), 0)
            self.assertEqual(gate.main(args + ["--required", str(root / "base-required")], ledger_path=ledger_path), 1)

    def test_ci_builds_check_results_from_the_checks_job_conclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agent").mkdir()
            (root / ".agent/checks").write_text("".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED))
            text = gate.ci_checks(root, HEAD, "success")
            self.assertEqual(gate.check_problems(text, HEAD, led.DEFAULT_REQUIRED), [])
            for conclusion in ("failure", "cancelled", "missing", ""):
                with self.subTest(conclusion=conclusion):
                    self.assertTrue(gate.check_problems(gate.ci_checks(root, HEAD, conclusion), HEAD, led.DEFAULT_REQUIRED))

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
        return gate.decide(ledger, GREEN.replace(HEAD, head), head, led.DEFAULT_REQUIRED, BODY, self.root, **proof_kw(head))

    def test_review_needs_the_commit_it_saw(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review(), "")

    def test_each_kind_must_have_seen_head(self):
        ledger = ledger_with(review("quality", 1), review("security", 1), head="c" * 40)
        led.add(ledger, review("quality", 2), HEAD)
        verdict, reasons = self.decide(ledger)
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("security" in r and "HEAD" in r for r in reasons))
        led.add(ledger, review("security", 2), HEAD)
        self.assertEqual(self.decide(ledger)[0], "ready")

    def test_reviews_are_matched_to_the_code_head_not_the_ledger_commit(self):
        ledger = ledger_with(review("quality"), review("security"))
        ledger_commit = "d" * 40
        checks = GREEN.replace(HEAD, ledger_commit)
        self.assertEqual(gate.decide(ledger, checks, ledger_commit, led.DEFAULT_REQUIRED, BODY, self.root, code_head=HEAD, **proof_kw(HEAD))[0], "ready")
        self.assertEqual(gate.decide(ledger, checks, ledger_commit, led.DEFAULT_REQUIRED, BODY, self.root, **proof_kw(ledger_commit))[0], "changes")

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
        (self.root / "tests/test_cart.py").write_text("def test_rejects_client_price(self):\n    pass\n# test_ghost\n")
        (self.root / "ruff.toml").write_text("select = ['C901']\n")
        (self.root / "tsconfig.json").write_text('{"strict": true}\n')
        cases = [("README.md::it", "test", False), ("tests/cart.test.ts", "test", False),
                 ("tests/cart.test.ts::rejects client price", "test", True),
                 ("tests/cart.test.ts::rejects", "test", False),
                 ("tests/test_cart.py::test_rejects_client_price", "test", True),
                 ("tests/test_cart.py::test_ghost", "test", False),
                 (".agent/banned-patterns.tsv::console\\.log\\(", "banned-pattern", True),
                 (".agent/banned-patterns.tsv::console", "banned-pattern", False), ("README.md::it", "banned-pattern", False),
                 ("tests/test_cart.py::pass", "type", False), ("tests/test_cart.py::test_rejects_client_price", "type", True),
                 (".agent/banned-patterns.tsv::logger", "banned-pattern", False),
                 (".agent/checks::lint", "check-step", True), (".agent/checks::nope", "check-step", False),
                 (".agent/checks::lint-extra", "check-step", False),
                 ("README.md", "lint", False), ("README.md::the", "lint", False), ("README.md::e", "type", False),
                 ("ruff.toml::C901", "lint", True), ("ruff.toml::C90", "lint", False), ("tsconfig.json::strict", "type", True)]
        for check, mechanism, ok in cases:
            with self.subTest(check=check, mechanism=mechanism):
                self.assertEqual(gate.check_exists(check, mechanism, self.root), ok)

    def test_no_op_required_step_does_not_count(self):
        for command in ("true", "/bin/true", "exit", "exit 0", ": ok", "echo skipped", "npm test || echo skipped",
                        "npm test || true", "true # todo", "npm test; exit 0"):
            with self.subTest(command=command):
                self.write_tests_step(command)
                verdict, reasons = self.decide(ledger_with(review("quality"), review("security")))
                self.assertEqual(verdict, "changes")
                self.assertTrue(any("tests" in r and "does nothing" in r for r in reasons))

    def test_ok_line_for_a_step_not_in_checks_file_does_not_count(self):
        steps = "".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED if n != "secrets")
        (self.root / ".agent/checks").write_text(steps)
        verdict, reasons = self.decide(ledger_with(review("quality"), review("security")))
        self.assertEqual(verdict, "changes")
        self.assertTrue(any("secrets" in r and "not in .agent/checks" in r for r in reasons))

    def test_real_command_that_echoes_is_not_a_no_op(self):
        for command in ("echo start && npm test", "npm test | tee out.log", "pytest -q", "npm test || exit", "npm test; exit",
                        ": && npm test"):
            with self.subTest(command=command):
                self.write_tests_step(command)
                self.assertEqual(self.decide(ledger_with(review("quality"), review("security")))[0], "ready")

    def test_no_op_check_is_linear_on_long_lines(self):
        line = "echo" + " " * 200000 + ";x"
        start = time.monotonic()
        gate.NO_OP.search(line)
        self.assertLess(time.monotonic() - start, 0.5)

    def write_tests_step(self, command):
        steps = "".join(f"{n}: run-{n}\n" for n in led.DEFAULT_REQUIRED if n != "tests")
        (self.root / ".agent/checks").write_text(steps + f"tests: {command}\n")

    def test_malformed_ledger_is_a_usage_error(self):
        for content in ("{}", "[]", '{"reviews": 1, "findings": []}', "nope",
                        '{"reviews": [{"reviewer": "quality", "round": 1}], "findings": []}',
                        '{"reviews": [], "findings": [{"id": "Q1-1"}]}'):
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
