import json
import unittest
from pathlib import Path

from gate_fixtures import HEAD, finding, led, ledger_with, review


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


class FixAndRouteTests(unittest.TestCase):
    def test_finding_without_a_fix_is_refused(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review(findings=[finding(fix="")]), HEAD)

    def test_one_failed_fix_routes_to_the_large_builder(self):
        ledger = ledger_with(review("quality", 1, [finding(file="src/ui/list.ts")]), review("security", 1))
        self.assertEqual(led.route_finding(ledger, "Q1-1"), "sonnet")
        led.resolve(ledger, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(ledger, review("quality", 2, reopens=["Q1-1"]), HEAD)
        self.assertEqual(led.find(ledger, "Q1-1")["status"], "open")
        self.assertEqual(led.route_finding(ledger, "Q1-1"), "opus")

    def test_critical_security_human_and_sensitive_fixes_go_to_the_large_builder(self):
        ledger = ledger_with(review("quality", 1, [finding(rating="Critical", file="src/ui/a.ts"), finding(file="src/checkout/pay.ts"),
                                                  finding(file="src/ui/b.ts")]),
                             review("security", 1, [finding(file="src/ui/c.ts")]))
        led.correct(ledger, "Never trust the client")
        routes = {f["id"]: led.route_finding(ledger, f["id"]) for f in ledger["findings"]}
        self.assertEqual(routes, {"Q1-1": "opus", "Q1-2": "opus", "Q1-3": "sonnet", "S1-1": "opus", "H-1": "opus"})

    def test_reopen_of_unknown_or_unfixed_finding_is_refused(self):
        ledger = ledger_with(review("quality", 1, [finding()]))
        for reopens in (["Q9-9"], ["Q1-1"], "Q1-1"):
            with self.subTest(reopens=reopens):
                with self.assertRaises(ValueError):
                    led.add(ledger, review("quality", 2, reopens=reopens), HEAD)

    def test_sensitive_paths_route_the_build_to_the_large_model(self):
        self.assertEqual(led.route_paths(["src/pricing.ts"], led.DEFAULT_SENSITIVE), "opus")
        self.assertEqual(led.route_paths(["src/orders/list.ts"], led.DEFAULT_SENSITIVE), "opus")
        self.assertEqual(led.route_paths(["orders/list.ts", "tax_rules.py"], led.DEFAULT_SENSITIVE), "opus")
        for plain in ("src/ui/Border.tsx", "src/reorder.ts", "src/syntax.ts", "src/cartesian.ts", "src/controller.ts"):
            with self.subTest(plain=plain):
                self.assertEqual(led.route_paths([plain], led.DEFAULT_SENSITIVE), "sonnet")
        globs = ["*auth*", "*payment*", "db/*"]
        self.assertEqual(led.route_paths(["src/ui/button.tsx", "README.md"], globs), "sonnet")
        self.assertEqual(led.route_paths(["src/ui/button.tsx", "src/payments/refund.ts"], globs), "opus")
        self.assertEqual(led.route_paths(["db/migrate/001.sql"], globs), "opus")

    def test_combined_findings_name_their_kind_and_security_goes_to_the_large_builder(self):
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review("combined", findings=[finding(file="src/ui/a.ts")]), HEAD)
        ledger = ledger_with(review("combined", findings=[finding(rating="Low", file="src/ui/a.ts", kind="security"),
                                                          finding(rating="Low", file="src/ui/b.ts", kind="quality")]))
        self.assertEqual([led.route_finding(ledger, f["id"]) for f in ledger["findings"]], ["opus", "sonnet"])
        with self.assertRaises(ValueError):
            led.add(led.empty_ledger(), review("combined", findings=[finding(kind="style")]), HEAD)

    def test_older_security_findings_without_kind_still_go_to_the_large_builder(self):
        ledger = ledger_with(review("security", findings=[finding(rating="Low", file="src/ui/a.ts")]))
        del ledger["findings"][0]["kind"]
        self.assertEqual(led.route_finding(ledger, "S1-1"), "opus")

    def test_reviewers_always_use_the_large_model(self):
        self.assertEqual(led.REVIEWER_MODEL, "opus")


class AppendOnlyTests(unittest.TestCase):
    def setUp(self):
        self.old = ledger_with(review("quality", 1, [finding()]), review("security", 1))
        led.correct(self.old, "Use integer paise")

    def grow(self):
        new = json.loads(json.dumps(self.old))
        led.resolve(new, "Q1-1", "fixed", check="tests/cart.test.ts::rejects client price", mechanism="test")
        led.add(new, review("quality", 2), HEAD)
        return new

    def test_closing_and_adding_reviews_is_allowed(self):
        self.assertEqual(led.append_only(self.old, self.grow()), [])

    def test_deleting_a_finding_or_review_is_refused(self):
        new = self.grow()
        new["findings"] = [f for f in new["findings"] if f["id"] != "Q1-1"]
        self.assertTrue(any("Q1-1" in p for p in led.append_only(self.old, new)))
        new = self.grow()
        new["reviews"] = new["reviews"][1:]
        self.assertTrue(led.append_only(self.old, new))

    def test_rewriting_what_a_reviewer_said_is_refused(self):
        for field, value in (("rating", "Low"), ("problem", "fine"), ("evidence", "x" * 20), ("file", "src/other.ts")):
            with self.subTest(field=field):
                new = self.grow()
                led.find(new, "Q1-1")[field] = value
                self.assertTrue(any("Q1-1" in p for p in led.append_only(self.old, new)))

    def test_a_human_correction_cannot_be_dropped_or_reopened_as_rejected(self):
        new = self.grow()
        new["findings"] = [f for f in new["findings"] if f["id"] != "H-1"]
        self.assertTrue(any("H-1" in p for p in led.append_only(self.old, new)))
        new = self.grow()
        led.find(new, "H-1")["status"] = "rejected"
        self.assertTrue(any("H-1" in p for p in led.append_only(self.old, new)))


class TemplateTests(unittest.TestCase):
    TEMPLATE = Path(__file__).resolve().parent.parent / "templates/agent-env/.agent"

    def test_template_lists_match_the_defaults(self):
        for name, default in (("required-checks", led.DEFAULT_REQUIRED), ("sensitive-paths", led.DEFAULT_SENSITIVE)):
            with self.subTest(name=name):
                self.assertEqual(led.globs(self.TEMPLATE.parent, f".agent/{name}", ()), list(default))

    def test_routes_in_scope_is_sensitive(self):
        template = led.globs(self.TEMPLATE.parent, ".agent/sensitive-paths", ())
        for globs in (led.DEFAULT_SENSITIVE, template):
            for path in (".agent/routes-in-scope", ".agent/app"):
                with self.subTest(path=path):
                    self.assertEqual(led.route_paths([path], globs), led.ESCALATED_MODEL)


if __name__ == "__main__":
    unittest.main()
