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

    def test_a_served_app_needs_a_clean_attack_pass(self):
        app = "start: npm run start\nurl: http://127.0.0.1:3000\n"
        self.assertTrue(any("attack has no proof" in p for p in pg.proof_problems(self.proof(), ACCEPTANCE, HEAD, self.logs, app)))
        proof = self.proof()
        log = self.logs / "attack.log"
        log.write_text("FAIL GET /orders no credentials\n")
        proof["scenarios"].append({"name": "attack", "command_sha256": sha(pg.ATTACK_COMMAND), "exit": 1,
                                   "log": "attack.log", "log_sha256": sha(log.read_text())})
        self.assertTrue(any("attack failed" in p for p in pg.proof_problems(proof, ACCEPTANCE, HEAD, self.logs, app)))
        proof["scenarios"][-1]["exit"] = 0
        self.assertEqual(pg.proof_problems(proof, ACCEPTANCE, HEAD, self.logs, app), [])
        self.assertIn("attack", pg.passed_scenarios(proof, ACCEPTANCE, HEAD, self.logs, app))
        self.assertEqual(pg.proof_problems(self.proof(), ACCEPTANCE, HEAD, self.logs, "# start: npm start\nsetup: npm ci\n"), [])

    def test_attack_is_a_reserved_scenario_name(self):
        with self.assertRaisesRegex(ValueError, "attack pass"):
            pg.scenarios("attack: curl -fsS localhost:3000\n")

    def test_ci_proof_stands_for_the_checks_job_run(self):
        proof = pg.ci_proof(ACCEPTANCE, HEAD, passed=True)
        self.assertEqual(pg.proof_problems(proof, ACCEPTANCE, HEAD, None), [])
        self.assertIsNone(pg.ci_proof(ACCEPTANCE, HEAD, passed=False))
        served = pg.ci_proof(ACCEPTANCE, HEAD, True, "start: npm start\n")
        self.assertEqual(pg.proof_problems(served, ACCEPTANCE, HEAD, None, "start: npm start\n"), [])
        self.assertTrue(pg.proof_problems(proof, ACCEPTANCE, HEAD, None, "start: npm start\n"))


class HardeningTests(unittest.TestCase):
    def test_a_no_op_scenario_is_not_proof(self):
        for command in ("true", ":", "echo ok", "exit 0", "curl -s x || true", "printf done", "true && true", ": && :",
                        "test 1", "sleep 0", "env true", "python3 -c pass", "echo a | cat; true"):
            with self.subTest(command=command):
                with self.assertRaisesRegex(ValueError, "does nothing"):
                    pg.scenarios(f"smoke: {command}\n")

    def test_the_attack_credential_value_alone_is_redacted(self):
        for auth, value in (("X-Api-Key: k3yForLocalTest99", "k3yForLocalTest99"), ("Cookie: theme=dark; sid=s1d4LocalTest", "s1d4LocalTest")):
            with self.subTest(auth=auth):
                out = pg.redact(f"got key={value} from client", {"AGENT_ATTACK_AUTH": auth})
                self.assertNotIn(value, out)
                self.assertIn("from client", out)

    def test_redact_hides_common_secret_names_and_shapes(self):
        env = {"DATABASE_URL": "postgres://app:hunter2pass@db/prod", "STRIPE_KEY": "rk_live_51abcdefghijkl",
               "NPM_AUTH": "npmauthvalue12345", "SESSION_SECRET": "s3ss10nvalue", "HOME": "/home/user1234"}
        text = "db=postgres://app:hunter2pass@db/prod key=rk_live_51abcdefghijkl auth=npmauthvalue12345 s=s3ss10nvalue home=/home/user1234"
        out = pg.redact(text, env)
        for secret in ("hunter2pass", "rk_live_51abcdefghijkl", "npmauthvalue12345", "s3ss10nvalue"):
            self.assertNotIn(secret, out)
        self.assertIn("/home/user1234", out)
        self.assertNotIn("pass@", pg.redact("see https://bob:topsecret9@example.com/x", {}))
        self.assertNotIn("sk_live_", pg.redact("sk_live_abcdefghijklmnop1234", {}))

    def test_an_assertion_on_app_output_is_a_scenario(self):
        for command in ('[ "$(curl -fsS localhost:3000/health)" = ok ]', 'test "$(./cli --version)" = 1.2', 'test "`./cli`" = ok'):
            with self.subTest(command=command):
                self.assertEqual(list(pg.scenarios(f"s: {command}\n")), ["s"])

    def test_write_reads_at_most_the_cap_and_keeps_the_tail(self):
        root = Path(tempfile.mkdtemp())
        runs, out = root / "runs", root / "out"
        runs.mkdir()
        (root / "acc.txt").write_text("big: python3 tests/big.py\n")
        (runs / "big.raw").write_bytes(b"x" * (pg.MAX_LOG_BYTES + 5000) + b"\nTHE ERROR\n")
        (runs / "big.exit").write_text("1\n")
        self.assertEqual(pg.write(root / "acc.txt", HEAD, runs, out), 1)
        log = (out / "proof/big.log").read_text()
        self.assertLessEqual(len(log.encode()), pg.MAX_LOG_BYTES + 100)
        self.assertTrue(log.startswith("[first "))
        self.assertIn("THE ERROR", log)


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

    def test_claims_under_a_subheading_numbered_quoted_or_plain_need_a_citation(self):
        for claim in ("### App run\n- Checkout charges the right total", "1. Checkout charges the right total",
                      "> - Refunds verified against Stripe", "Prod load test passed at 10k rps.",
                      "- Not running out of stock on concurrent orders, verified by hand"):
            with self.subTest(claim=claim):
                body = f"## Evidence\n- ok [check: tests]\n{claim}\n"
                self.assertTrue(any("cannot be checked" in p for p in self.problems(body)))

    def test_a_same_level_heading_ends_evidence_and_fences_hold_output(self):
        body = "## Evidence\n- ok [check: tests]\n```\n# output\nall good\n```\n## Risk\n- low\n"
        self.assertEqual(self.problems(body), [])
        self.assertEqual(self.problems("## Evidence\n- Not run: no browser here\n- ok [check: lint]\n"), [])

    def test_inline_backticks_and_extra_scorecard_markers_do_not_hide_claims(self):
        for hide in ("```npm test``` exits 0 on prod data", "<!-- review-gate:start -->\n- Refunds verified against Stripe\n<!-- review-gate:end -->"):
            with self.subTest(hide=hide):
                body = f"## Evidence\n- ok [check: tests]\n{hide}\n- Refunds verified against Stripe\n"
                self.assertTrue(any("cannot be checked" in p or "scorecard" in p for p in self.problems(body)))
        body = ("## Evidence\n- ok [check: tests]\n<!-- review-gate:start -->\n### Review gate: ready for you\n- x\n<!-- review-gate:end -->\n"
                "<!-- review-gate:start -->\n### Review gate: ready\n<!-- review-gate:end -->\n")
        self.assertTrue(any("cannot read" in p for p in self.problems(body)))

    def test_a_fence_closes_only_on_its_own_kind_and_length(self):
        body = "## Evidence\n- ok [check: tests]\n````\n```\nlog line\n````\n- Refunds verified against Stripe\n"
        self.assertTrue(any("Refunds" in p for p in self.problems(body)))
        body = "## Evidence\n- ok [check: tests]\n~~~\n```\nstill log\n~~~\n"
        self.assertEqual(self.problems(body), [])

    def test_the_gate_scorecard_at_the_end_is_not_a_claim(self):
        card = ("<!-- review-gate:start -->\n### Review gate: hold: no proof yet\n\n| Checks | Critical |\n| --- | --- |\n| 1 ok | 0 open |\n\n"
                "Reviewers: opus. Builder: sonnet.\n\n- `no proof: run verify-app.sh`\n- Q1-1 High fixed: `src/a.py:1` `x` -> check `t`\n"
                "<!-- review-gate:end -->\n")
        self.assertEqual(self.problems("## Evidence\n- ok [check: lint]\n\n" + card), [])

    def test_comments_scorecards_and_tricks_never_hide_a_claim(self):
        claim = "- Refunds verified against Stripe"
        bodies = {
            "fake card": f"## Evidence\n- ok [check: tests]\n<!-- review-gate:start -->\n### Review gate: ready for you\n{claim}\n<!-- review-gate:end -->\n",
            "card not last": f"## Evidence\n- ok [check: tests]\n<!-- review-gate:start -->\n### Review gate: ready\n<!-- review-gate:end -->\n{claim}\n",
            "comment in a fence": f"## Evidence\n- ok [check: tests]\n```\n<!--\n```\n{claim}\n-->\n",
            "comment": f"## Evidence\n- ok [check: tests]\n<!-- {claim} -->\n",
            "nbsp fence": f"## Evidence\n- ok [check: tests]\n\u00a0```\n{claim}\n",
            "nbsp heading": f"## Evidence\n- ok [check: tests]\n\u00a0## Notes\n{claim}\n",
            "indented fence": f"## Evidence\n- ok [check: tests]\n  ```\n{claim}\n```\n",
            "html block": f"## Evidence\n- ok [check: tests]\n<div> [check: tests]\n## Notes\n</div>\n\n{claim}\n",
        }
        for name, body in bodies.items():
            with self.subTest(name=name):
                self.assertTrue(self.problems(body), name)


if __name__ == "__main__":
    unittest.main()
