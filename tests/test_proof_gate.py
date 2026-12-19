import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "templates/agent-env/scripts/agent"))
import proof_gate as pg  # noqa: E402

HEAD = "a" * 40
ACCEPTANCE = "# acceptance for inv-1\ncart-total: python3 -c 'print(10)'\nrefuses-negative: python3 tests/neg.py\n"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class ProofTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.logs = self.root / "proof"
        self.logs.mkdir()
        self.scenarios = pg.scenarios(ACCEPTANCE)

    def proof(self, **over):
        entries = []
        for name, command in self.scenarios.items():
            log = self.logs / f"{name}.log"
            log.write_text(f"ran {name}\n")
            entries.append({"name": name, "command_sha256": sha(command), "exit": 0,
                            "log": f"{name}.log", "log_sha256": sha(log.read_text())})
        doc = {"tool": "verify-app.sh", "head": HEAD, "acceptance_sha256": sha(ACCEPTANCE), "scenarios": entries}
        doc.update(over)
        return doc

    def problems(self, proof):
        return pg.proof_problems(proof, ACCEPTANCE, HEAD, self.logs)

    def test_parses_named_scenarios_and_refuses_bad_ones(self):
        self.assertEqual(list(self.scenarios), ["cart-total", "refuses-negative"])
        self.assertEqual(pg.scenarios("# only a comment\n\n"), {})
        with self.assertRaisesRegex(ValueError, "twice"):
            pg.scenarios("a: x\na: y\n")
        with self.assertRaisesRegex(ValueError, "name: command"):
            pg.scenarios("Bad Name: x\n")

    def test_valid_proof_from_the_run_on_this_commit_passes(self):
        self.assertEqual(self.problems(self.proof()), [])

    def test_no_scenarios_or_no_proof_holds(self):
        self.assertTrue(any("no acceptance scenario" in p for p in pg.proof_problems(self.proof(), "", HEAD, self.logs)))
        self.assertTrue(any("no proof" in p for p in self.problems(None)))

    def test_proof_from_another_commit_or_acceptance_file_holds(self):
        self.assertTrue(any("another commit" in p for p in self.problems(self.proof(head="b" * 40))))
        self.assertTrue(any("acceptance file changed" in p for p in self.problems(self.proof(acceptance_sha256=sha("x")))))

    def test_failed_missing_or_edited_scenario_holds(self):
        proof = self.proof()
        proof["scenarios"][0]["exit"] = 1
        self.assertTrue(any("cart-total failed" in p for p in self.problems(proof)))
        proof = self.proof()
        proof["scenarios"].pop()
        self.assertTrue(any("refuses-negative has no proof" in p for p in self.problems(proof)))
        proof = self.proof()
        proof["scenarios"][0]["command_sha256"] = sha("true")
        self.assertTrue(any("cart-total ran another command" in p for p in self.problems(proof)))

    def test_log_must_exist_and_match_its_hash(self):
        proof = self.proof()
        (self.logs / "cart-total.log").write_text("edited after the run\n")
        self.assertTrue(any("cart-total log" in p for p in self.problems(proof)))
        proof = self.proof()
        proof["scenarios"][1]["log"] = "../../etc/passwd"
        self.assertTrue(any("refuses-negative log" in p for p in self.problems(proof)))

    def test_malformed_proof_holds(self):
        for bad in ([], {"head": HEAD}, {"head": HEAD, "acceptance_sha256": "x", "scenarios": "no"}):
            with self.subTest(bad=bad):
                self.assertTrue(self.problems(bad))

    def test_ci_proof_stands_for_the_checks_job_run(self):
        proof = pg.ci_proof(ACCEPTANCE, HEAD, passed=True)
        self.assertEqual(pg.proof_problems(proof, ACCEPTANCE, HEAD, None), [])
        self.assertIsNone(pg.ci_proof(ACCEPTANCE, HEAD, passed=False))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.passed_checks = ["tests", "lint"]
        self.passed_scenarios = ["cart-total"]

    def problems(self, body):
        return pg.evidence_problems(body, self.passed_checks, self.passed_scenarios)

    def test_every_claim_names_a_check_or_proof_that_passed(self):
        body = "## Evidence\n- 12 tests pass [check: tests]\n- the total is right [proof: cart-total]\n"
        self.assertEqual(self.problems(body), [])

    def test_claim_without_a_reference_is_unverifiable(self):
        body = "## Evidence\n- all tests pass\n- the total is right [proof: cart-total]\n"
        self.assertTrue(any("cannot be checked" in p and "all tests pass" in p for p in self.problems(body)))

    def test_reference_to_an_unknown_or_failed_item_is_refused(self):
        body = "## Evidence\n- types are clean [check: types]\n- refunds work [proof: refund]\n"
        problems = self.problems(body)
        self.assertTrue(any("types" in p for p in problems))
        self.assertTrue(any("refund" in p for p in problems))

    def test_empty_evidence_and_unticked_boxes_hold(self):
        self.assertTrue(any("no proof in the PR body" in p for p in self.problems("## Summary\n- x [check: tests]\n")))
        self.assertTrue(any("no proof in the PR body" in p for p in self.problems("## Evidence\n- [ ] agent-check green\n")))

    def test_scorecard_and_comments_are_ignored(self):
        body = "## Evidence\n<!-- - fake [check: tests] -->\n- ok [check: lint]\n<!-- review-gate:start -->\n- x\n<!-- review-gate:end -->\n"
        self.assertEqual(self.problems(body), [])


if __name__ == "__main__":
    unittest.main()
