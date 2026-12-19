import json
import unittest
from unittest import mock

from security_fixtures import STOCK_TEST, Repo, threat, threat_doc


class ThreatModelTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def check(self, branch="inv-12-po"):
        return threat.check(self.repo.root, "main", branch)

    def model_then_code(self, doc=None):
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc() if doc is None else doc))
        self.repo.commit("threat model")
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")

    def test_docs_only_change_needs_no_model(self):
        self.repo.write("README.md", "more docs\n")
        self.repo.write("docs/guide.md", "x\n")
        self.repo.commit("docs")
        self.assertEqual(self.check(), [])

    def test_code_without_model_fails(self):
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")
        self.assertIn("no threat model", " ".join(self.check()))

    def test_model_before_code_passes(self):
        self.model_then_code()
        self.assertEqual(self.check(), [])

    def test_uncommitted_code_with_model_on_disk_passes(self):
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.assertEqual(self.check(), [])

    def test_threat_file_added_after_code_fails(self):
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code first")
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.commit("model after")
        self.assertIn("before any code", " ".join(self.check()))

    def test_model_in_same_commit_as_first_code_passes(self):
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("together")
        self.assertEqual(self.check(), [])

    def test_branch_must_start_with_ticket(self):
        self.model_then_code(threat_doc(ticket="INV-99"))
        self.assertIn("INV-99", " ".join(self.check()))

    def test_missing_role_actor_fails(self):
        self.model_then_code(threat_doc(actors=["owner", "agent", "other-tenant"]))
        problems = " ".join(self.check())
        self.assertIn("staff", problems)
        self.assertIn("anonymous", problems)

    def test_tenant_key_requires_other_tenant_threat(self):
        doc = threat_doc()
        doc["threats"] = [doc["threats"][0]]
        self.model_then_code(doc)
        self.assertIn("other-tenant", " ".join(self.check()))

    def test_unknown_who_and_kind_fail(self):
        doc = threat_doc()
        doc["threats"][0]["who"] = "martian"
        doc["threats"][1]["kind"] = "bad vibes"
        self.model_then_code(doc)
        problems = " ".join(self.check())
        self.assertIn("martian", problems)
        self.assertIn("bad vibes", problems)

    def test_duplicate_ids_fail(self):
        doc = threat_doc()
        doc["threats"][1]["id"] = "T1"
        self.model_then_code(doc)
        self.assertIn("duplicate", " ".join(self.check()))

    def test_missing_test_name_fails(self):
        doc = threat_doc()
        doc["threats"][0]["test"] = "tests/stock.test.ts::nobody wrote this"
        self.model_then_code(doc)
        self.assertIn("nobody wrote this", " ".join(self.check()))

    def test_test_path_outside_repo_fails(self):
        for ref in ("../../etc/passwd::root", "/etc/passwd::root", "tests/../../x::y"):
            with self.subTest(ref=ref):
                doc = threat_doc()
                doc["threats"][0]["test"] = ref
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
                self.repo.write("tests/stock.test.ts", STOCK_TEST)
                self.assertIn("inside the repo", " ".join(self.check()))

    def test_accepted_risk_needs_reason_and_is_listed(self):
        doc = threat_doc()
        doc["threats"][0].pop("test")
        doc["threats"][0]["accepted"] = ""
        self.model_then_code()
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.assertIn("T1", " ".join(self.check()))
        doc["threats"][0]["accepted"] = "owner-only internal tool for now"
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.assertEqual(self.check(), [])
        self.assertEqual(threat.accepted(doc), ["T1: owner-only internal tool for now"])

    def test_test_and_accepted_together_fail(self):
        doc = threat_doc()
        doc["threats"][0]["accepted"] = "both"
        self.model_then_code(doc)
        self.assertIn("exactly one", " ".join(self.check()))

    def test_sensitive_change_outside_surfaces_fails(self):
        self.model_then_code(threat_doc(surfaces=["src/guards/*"]))
        self.assertIn("src/stock.routes.ts", " ".join(self.check()))

    def test_bare_wildcard_surface_fails(self):
        self.model_then_code(threat_doc(surfaces=["*", "**"]))
        self.assertIn("names nothing", " ".join(self.check()))

    def test_oversized_threat_file_fails(self):
        self.model_then_code(threat_doc(summary="x" * 200_000))
        self.assertIn("bytes", " ".join(self.check()))

    def test_long_strings_and_lists_fail(self):
        self.model_then_code(threat_doc(summary="x" * 600))
        self.assertIn("summary", " ".join(self.check()))

    def test_not_json_fails(self):
        self.repo.write(".agent/threats/inv-12-po.json", "{nope")
        self.repo.commit("model")
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.assertIn("JSON", " ".join(self.check()))

    def test_single_tenant_needs_no_other_tenant(self):
        repo = Repo(tenant="none")
        self.addCleanup(repo.close)
        doc = threat_doc(actors=["owner", "staff", "agent", "anonymous"])
        doc["threats"] = [doc["threats"][0]]
        repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        repo.write("tests/stock.test.ts", STOCK_TEST)
        repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.assertEqual(threat.check(repo.root, "main", "inv-12-po"), [])

    def test_unfilled_tenant_key_fails(self):
        repo = Repo(tenant="{{TENANT_KEY}}")
        self.addCleanup(repo.close)
        repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.assertIn("Tenant key", " ".join(threat.check(repo.root, "main", "inv-12-po")))

    def test_branch_with_slash_maps_to_safe_file(self):
        self.repo.git("switch", "-q", "-c", "agent/inv-12-po")
        self.repo.write(".agent/threats/agent-inv-12-po.json", json.dumps(threat_doc()))
        self.repo.commit("model")
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")
        self.assertEqual(threat.check(self.repo.root, "main", "agent/inv-12-po"), [])

    def test_kit_paths_are_exempt(self):
        self.repo.write("scripts/agent/x.sh", "true\n")
        self.repo.write(".claude/settings.json", "{}\n")
        self.repo.write(".github/workflows/agent-pr.yml", "on: push\n")
        self.repo.commit("kit")
        self.assertEqual(self.check(), [])

    def test_deleted_guard_needs_a_model(self):
        self.repo.git("rm", "-q", "src/guards/auth.ts")
        self.repo.commit("drop guard")
        self.assertIn("no threat model", " ".join(self.check()))

    def test_deleted_guard_must_be_in_surfaces(self):
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc(surfaces=["src/stock.routes.ts"])))
        self.repo.commit("model")
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.git("rm", "-q", "src/guards/auth.ts")
        self.repo.commit("drop guard")
        self.assertIn("src/guards/auth.ts", " ".join(self.check()))

    def test_folder_surface_covers_its_files(self):
        for surface in ("src", "src/", "src/guards"):
            with self.subTest(surface=surface):
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc(surfaces=[surface, "src/stock.routes.ts"])))
                self.repo.write("tests/stock.test.ts", STOCK_TEST)
                self.repo.write("src/guards/auth.ts", "export const guard = 3\n")
                self.assertEqual(self.check(), [])

    def test_test_reference_must_be_a_real_test(self):
        self.repo.write("README.md", "agent cannot adjust stock\n")
        self.repo.write("tests/notes.test.ts", "// agent cannot adjust stock\n")
        self.repo.write("src/stock.ts", "it('agent cannot adjust stock')\n")
        for ref in ("README.md::agent cannot adjust stock", ".agent/threats/inv-12-po.json::agent cannot adjust stock",
                    "tests/notes.test.ts::agent cannot adjust stock", "src/stock.ts::agent cannot adjust stock"):
            with self.subTest(ref=ref):
                doc = threat_doc()
                doc["threats"][0]["test"] = ref
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
                self.repo.write("tests/stock.test.ts", STOCK_TEST)
                self.assertIn("T1", " ".join(self.check()))

    def test_python_and_go_test_names_count(self):
        self.repo.write("tests/test_stock.py", "def test_agent_cannot_adjust():\n    pass\n")
        self.repo.write("stock_test.go", "func TestOtherStoreDenied(t *testing.T) {}\n")
        doc = threat_doc()
        doc["threats"][0]["test"] = "tests/test_stock.py::test_agent_cannot_adjust"
        doc["threats"][1]["test"] = "stock_test.go::TestOtherStoreDenied"
        self.model_then_code(doc)
        self.assertEqual(self.check(), [])

    def test_placeholder_model_at_first_code_commit_fails(self):
        self.repo.write(".agent/threats/inv-12-po.json", "{}")
        self.repo.commit("placeholder")
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.commit("real model later")
        self.assertIn("before any code", " ".join(self.check()))

    def test_code_added_in_a_merge_commit_counts(self):
        self.repo.git("switch", "-q", "-c", "side", "main")
        self.repo.write("README.md", "side\n")
        self.repo.commit("side docs")
        self.repo.git("switch", "-q", "inv-12-po")
        self.repo.git("merge", "-q", "--no-commit", "--no-ff", "side")
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("merge with hidden code")
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.commit("model after")
        self.assertIn("before any code", " ".join(self.check()))

    def test_jvm_dotnet_and_pytest_node_ids_count(self):
        self.repo.write("src/test/StockTest.kt", "@Test fun agentCannotAdjust() {}\n")
        self.repo.write("src/test/StoreTest.java", "@Test void otherStoreDenied() {}\n")
        self.repo.write("tests/test_stock.py", "class TestStock:\n    def test_agent(self):\n        pass\n")
        for first, second in (("src/test/StockTest.kt::agentCannotAdjust", "src/test/StoreTest.java::otherStoreDenied"),
                              ("tests/test_stock.py::TestStock::test_agent", "src/test/StoreTest.java::otherStoreDenied")):
            with self.subTest(first=first):
                doc = threat_doc()
                doc["threats"][0]["test"], doc["threats"][1]["test"] = first, second
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
                self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
                self.assertEqual(self.check(), [])

    def test_name_outside_a_real_test_call_fails(self):
        self.repo.write("tests/fake.test.ts", "it.skip('agent cannot adjust stock')\nconst x = 'other store is denied'\n"
                        "/* it('agent one') */\nfoo() // it('agent two')\n")
        self.repo.write("src/latest.ts", "it('agent three')\n")
        for ref in ("tests/fake.test.ts::agent cannot adjust stock", "tests/fake.test.ts::other store is denied",
                    "tests/fake.test.ts::agent one", "tests/fake.test.ts::agent two", "src/latest.ts::agent three"):
            with self.subTest(ref=ref):
                doc = threat_doc()
                doc["threats"][0]["test"] = ref
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
                self.repo.write("tests/stock.test.ts", STOCK_TEST)
                self.assertIn("T1", " ".join(self.check()))

    def test_dotdot_and_symlink_test_paths_fail(self):
        (self.repo.root / "tests").mkdir(exist_ok=True)
        (self.repo.root / "tests/link.test.ts").symlink_to("../.agent/threats/inv-12-po.json")
        for ref in ("tests/../.agent/threats/inv-12-po.json::agent cannot adjust stock",
                    "tests/link.test.ts::agent cannot adjust stock"):
            with self.subTest(ref=ref):
                doc = threat_doc()
                doc["threats"][0]["test"] = ref
                doc["threats"][1]["what"] = "it('agent cannot adjust stock')"
                self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
                self.repo.write("tests/stock.test.ts", STOCK_TEST)
                self.assertIn("T1", " ".join(self.check()))

    def test_every_code_commit_needs_a_complete_model(self):
        doc = threat_doc(actors=["x"])
        for threat_item in doc["threats"]:
            threat_item["who"] = "x"
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.repo.commit("weak placeholder")
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")
        self.repo.write("tests/stock.test.ts", STOCK_TEST)
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(threat_doc()))
        self.repo.commit("real model")
        self.assertIn("before any code", " ".join(self.check()))

    def test_merged_side_branch_code_without_model_fails(self):
        self.model_then_code()
        self.repo.git("switch", "-q", "-c", "side", "main")
        self.repo.write("src/guards/auth.ts", "export const guard = 9\n")
        self.repo.commit("side code")
        self.repo.git("switch", "-q", "inv-12-po")
        self.repo.git("merge", "-q", "--no-edit", "side")
        self.assertIn("before any code", " ".join(self.check()))

    def test_surface_needs_a_real_name(self):
        self.model_then_code(threat_doc(surfaces=["*s*", "src/stock.routes.ts", "src/guards/*"]))
        self.assertIn("*s*", " ".join(self.check()))

    def test_real_tests_with_comment_like_strings_count(self):
        self.repo.write("tests/stock.test.ts", "const glob = '/stock/*'\nit('PO #12 agent -- denied')\n/** doc */\nit('other store is denied')\n")
        self.repo.write("src/lib_test.rs", "#[test] fn agent_denied() {}\n")
        doc = threat_doc()
        doc["threats"][0]["test"] = "tests/stock.test.ts::PO #12 agent -- denied"
        self.model_then_code(doc)
        self.repo.write("tests/stock.test.ts", "const glob = '/stock/*'\nit('PO #12 agent -- denied')\n/** doc */\nit('other store is denied')\n")
        self.assertEqual(self.check(), [])
        doc["threats"][0]["test"] = "src/lib_test.rs::agent_denied"
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.assertEqual(self.check(), [])

    def test_parametrized_and_backtick_names_count(self):
        self.repo.write("tests/test_stock.py", "def test_agent_denied(role):\n    pass\n")
        self.repo.write("src/test/StockTest.kt", "@Test fun `other store is denied`() {}\n")
        self.repo.write("e2e/stock.e2e.ts", "it('e2e one')\n")
        doc = threat_doc()
        doc["threats"][0]["test"] = "tests/test_stock.py::test_agent_denied[agent]"
        doc["threats"][1]["test"] = "src/test/StockTest.kt::other store is denied"
        self.model_then_code(doc)
        self.assertEqual(self.check(), [])
        doc["threats"][0]["test"] = "e2e/stock.e2e.ts::e2e one"
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.assertEqual(self.check(), [])

    def test_old_commits_are_judged_by_the_profile_of_their_time(self):
        self.model_then_code()
        self.repo.git("switch", "-q", "main")
        profile = json.loads((self.repo.root / ".agent/security-profile.json").read_text())
        profile["roles"].append("manager")
        self.repo.write(".agent/security-profile.json", json.dumps(profile))
        self.repo.commit("add manager role")
        self.repo.git("switch", "-q", "inv-12-po")
        self.repo.git("merge", "-q", "--no-edit", "main")
        doc = threat_doc(actors=threat_doc()["actors"] + ["manager"])
        self.repo.write(".agent/threats/inv-12-po.json", json.dumps(doc))
        self.repo.commit("model learns manager")
        self.assertEqual(threat.check(self.repo.root, "main", "inv-12-po"), [])

    def test_checked_out_branch_wins_over_ci_head_ref(self):
        self.model_then_code()
        with mock.patch.dict("os.environ", {"GITHUB_HEAD_REF": "kit-06-other"}):
            self.assertEqual(threat.check(self.repo.root, "main", None), [])
        self.repo.git("switch", "-q", "--detach")
        with mock.patch.dict("os.environ", {"GITHUB_HEAD_REF": "inv-12-po"}):
            self.assertEqual(threat.check(self.repo.root, "main", None), [])

    def test_cli_prints_problems_and_exits_nonzero(self):
        self.repo.write("src/stock.routes.ts", "router.post('/stock/adjust', h)\n")
        self.repo.commit("code")
        code = threat.main(["check", "--base", "main", "--branch", "inv-12-po", "--root", str(self.repo.root)])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
