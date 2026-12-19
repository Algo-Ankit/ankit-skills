import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / "templates/agent-env/.github/workflows/agent-gate.yml"
GATE_PR = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent/gate-pr.sh"
PR_WORKFLOW = Path(__file__).resolve().parent.parent / "templates/agent-env/.github/workflows/agent-pr.yml"


class GateWorkflowContract(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8") + GATE_PR.read_text(encoding="utf-8")

    def test_runs_only_base_branch_code(self):
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", self.text)
        self.assertIn("persist-credentials: false", self.text)
        self.assertNotRegex(self.text, r"ref:\s*\$\{\{\s*github\.event\.pull_request\.head")
        self.assertIn('env -u GH_TOKEN bash "$kit/ci-gate.sh"', self.text)
        self.assertNotIn("pull_request:\n", self.text.split("jobs:")[0])

    def test_reports_a_check_run_not_a_commit_status(self):
        self.assertIn("checks: write", self.text)
        self.assertNotIn("statuses:", self.text)
        self.assertIn('repos/$REPO/check-runs" -f name=agent-gate', self.text)
        self.assertIn("status=in_progress", self.text)

    def test_any_early_failure_ends_the_check_as_failure(self):
        self.assertRegex(self.text, r"trap 'finish failure ")
        self.assertLess(self.text.index("status=in_progress"), self.text.index("trap 'finish failure "))
        self.assertLess(self.text.index("trap 'finish failure "), self.text.index("fetch -q origin"))

    def test_fetches_a_private_repo_with_the_token_header_only(self):
        self.assertIn('git -c http.extraheader="$auth" fetch -q origin', self.text)

    def test_reads_the_checks_job_of_the_agent_pr_run_for_this_head(self):
        self.assertIn("actions/workflows/agent-pr.yml/runs?head_sha=$head&event=pull_request", self.text)
        self.assertIn('select(.name == "checks")', self.text)

    def test_both_triggers_share_one_concurrency_key_per_head(self):
        self.assertIn("group: agent-gate-${{ github.event.pull_request.head.sha || github.event.workflow_run.head_sha || github.sha }}", self.text)

    def test_reruns_when_the_body_changes_or_the_pr_leaves_draft(self):
        triggers = re.search(r"pull_request_target:\n\s+types: \[([^\]]*)\]", self.text).group(1)
        for event in ("opened", "synchronize", "reopened", "edited", "ready_for_review"):
            self.assertIn(event, triggers)

    def test_counts_force_pushes_and_passes_the_pr_base(self):
        self.assertIn("head_ref_force_pushed", self.text)
        self.assertIn("AGENT_GATE_PR_BASE=", self.text)
        self.assertIn("AGENT_GATE_DEFAULT_BRANCH=", self.text)

    def test_runs_queue_instead_of_cancelling_each_other(self):
        self.assertIn("cancel-in-progress: false", self.text)

    def test_checks_run_lookup_is_filtered_to_this_pr(self):
        self.assertIn('select(any(.pull_requests[]?; .number == $pr))', self.text)

    def test_counts_other_open_prs_on_the_same_head(self):
        self.assertIn("AGENT_GATE_OTHER_PRS=", self.text)

    def test_behind_main_opt_out_reaches_the_gate(self):
        self.assertIn("AGENT_GATE_ALLOW_BEHIND: ${{ vars.AGENT_GATE_ALLOW_BEHIND }}", self.text)

    def test_a_push_to_main_re_judges_every_open_pr(self):
        self.assertRegex(self.text, r"push:\n\s+branches: \[main\]")
        self.assertIn("bash scripts/agent/gate-pr.sh", self.text)

    def test_a_push_to_main_resets_every_open_pr_before_judging(self):
        reset = self.text.index("-f status=in_progress")
        judge = self.text.index("bash scripts/agent/gate-pr.sh \"$pr\" || failed")
        self.assertLess(reset, judge)
        self.assertNotIn("timeout-minutes: 5\n", self.text)

    def test_agent_pr_no_longer_holds_a_gate_job(self):
        self.assertNotIn("\n  gate:\n", PR_WORKFLOW.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
