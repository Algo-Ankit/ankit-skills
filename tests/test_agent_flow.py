import importlib.util
import sys
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "agent_flow", Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent/agent_flow.py"
)
flow = importlib.util.module_from_spec(SPEC)
sys.modules["agent_flow"] = flow
SPEC.loader.exec_module(flow)


flow.verdict_slug = lambda comments, since: flow.verdict(comments, since)[0]


def issue(number, body="", assoc="OWNER", pr=False):
    item = {"number": number, "body": body, "author_association": assoc}
    if pr:
        item["pull_request"] = {}
    return item


def comment(body, login="github-actions[bot]", at="2026-12-11T10:00:00Z"):
    return {"body": body, "user": {"login": login}, "created_at": at}


class PickTests(unittest.TestCase):
    def test_oldest_trusted_unblocked_wins(self):
        got = flow.pick([issue(5), issue(3, assoc="NONE"), issue(4, pr=True), issue(7)], set())
        self.assertEqual(got, 5)

    def test_open_blocker_skips_issue(self):
        cands = [issue(2, "Goal: x\nBlocked by: #1, #9"), issue(3, "- blocked by #8")]
        self.assertEqual(flow.pick(cands, {1, 8}), None)
        self.assertEqual(flow.pick(cands, {8}), 2)

    def test_pocock_ticket_format(self):
        self.assertEqual(flow.pick([issue(4, "- **Blocked by**: #2")], {2}), None)

    def test_heading_block_format(self):
        body = "## Blocked by\n\n- #2\n- #3\n\n## Notes\nsee #9"
        self.assertEqual(flow.blockers(body), {2, 3})

    def test_plain_line_then_list_and_foreign_refs(self):
        body = "Blocked by:\n- #3\n- other/repo#12\n\nSee #9"
        self.assertEqual(flow.blockers(body), {3})

    def test_mention_outside_blocked_line_is_ignored(self):
        self.assertEqual(flow.pick([issue(2, "See #1 for context")], {1}), 2)


class VerdictTests(unittest.TestCase):
    since = "2026-12-11T09:00:00Z"

    def test_latest_bot_verdict_after_since(self):
        comments = [
            comment("Verdict: needs changes\nAct on: 1", at="2026-12-11T09:30:00Z"),
            comment("Verdict: ready for you", at="2026-12-11T09:40:00Z"),
        ]
        self.assertEqual(flow.verdict_slug(comments, self.since), "ready")

    def test_ignores_humans_and_stale_comments(self):
        comments = [
            comment("Verdict: ready for you", login="someone"),
            comment("Verdict: ready for you", at="2026-12-11T08:00:00Z"),
            comment("Verdict: needs changes"),
        ]
        self.assertEqual(flow.verdict_slug(comments, self.since), "changes")

    def test_bold_and_heading_verdicts(self):
        self.assertEqual(flow.verdict_slug([comment("**Verdict:** needs changes")], self.since), "changes")
        self.assertEqual(flow.verdict_slug([comment("## Verdict: ready for you")], self.since), "ready")
        self.assertEqual(flow.verdict_slug([comment("Review\nVerdict: ready for you")], self.since), "none")

    def test_returns_the_matched_body(self):
        comments = [comment("Verdict: needs changes\nAct on: 1"), comment("thanks", at="2026-12-11T11:00:00Z")]
        self.assertEqual(flow.verdict(comments, self.since), ("changes", "Verdict: needs changes\nAct on: 1"))

    def test_claude_app_counts_as_bot(self):
        self.assertEqual(flow.verdict_slug([comment("Verdict: blocked", login="claude[bot]")], self.since), "blocked")

    def test_none_and_unknown(self):
        self.assertEqual(flow.verdict_slug([comment("Looks fine")], self.since), "none")
        self.assertEqual(flow.verdict_slug([comment("Verdict: maybe")], self.since), "blocked")


class RoundTests(unittest.TestCase):
    def test_counts_fix_labels_only(self):
        labels = [{"name": "agent-fix-1"}, {"name": "agent-fix-2"}, {"name": "agent-fix"}, "bug"]
        self.assertEqual(flow.rounds(labels, "agent-fix"), 2)
        self.assertEqual(flow.rounds(["agent-hfix-1", "agent-fix-1"], "agent-hfix"), 1)


class EligibleTests(unittest.TestCase):
    def test_lists_all_buildable_oldest_first(self):
        cands = [issue(9), issue(3, assoc="NONE"), issue(5), issue(6, "Blocked by #1")]
        self.assertEqual(flow.eligible(cands, {1}), [5, 9])


class ProtectedTests(unittest.TestCase):
    def test_flags_ci_guards_and_weakened_checks(self):
        numstat = "\0".join([
            "3\t0\tsrc/app.py",
            "1\t0\t.github/workflows/agent-pr.yml",
            "0\t1\tscripts/agent/agent_flow.py",
            "2\t0\t.agent/checks",
            "0\t1\t.agent/banned-patterns.tsv",
            "1\t0\t.claude/hooks/x.sh",
            "1\t0\t.github/workflows/\u00e9.yml",
            "1\t0\t.gitattributes",
            "1\t0\tsrc/.gitattributes",
            "-\t-\t.agent/banned-patterns.tsv",
            "0\t1\t.agent/required-checks",
            "0\t2\t.agent/sensitive-paths",
        ]) + "\0"
        problems = flow.protected(numstat)
        self.assertEqual(len(problems), 10)
        self.assertFalse(any(p.startswith(".agent/checks") for p in problems))

    def test_flags_files_that_steer_agents(self):
        paths = [".claude/skills/evidence-review/SKILL.md", ".mcp.json", "CLAUDE.md", "AGENTS.md", "pkg/CLAUDE.md",
                 "CLAUDE.local.md", "pkg/.claude/skills/x/SKILL.md"]
        numstat = "".join(f"1\t0\t{p}\0" for p in paths + ["docs/CLAUDE-notes.md", "src/agents.py"])
        problems = flow.protected(numstat)
        self.assertEqual([p.split(":")[0] for p in problems], paths)

    def test_ignores_case(self):
        paths = ["Claude.md", ".Claude/settings.json", "sub/Agents.md", ".GitHub/workflows/x.yml", ".Agent/Checks"]
        numstat = "".join(f"0\t1\t{p}\0" for p in paths)
        self.assertEqual(len(flow.protected(numstat)), 5)

    def test_project_config_checklists_and_gemini_are_protected(self):
        paths = [".agent/project.md", ".agent/checklists/security.md", "GEMINI.md", "pkg/GEMINI.md",
                 "pkg/.agent/project.md", "pkg/.agent/checklists/quality.md"]
        numstat = "".join(f"1\t0\t{p}\0" for p in paths + [".agent/feature-map.md"])
        self.assertEqual([p.split(":")[0] for p in flow.protected(numstat)], paths)

    def test_security_config_and_secret_allowlist_are_protected(self):
        paths = [".agent/security/dependency-reasons.tsv", ".agent/security/semgrep/project.yml",
                 "pkg/.agent/security/gitleaks.toml", ".gitleaksignore", "pkg/.gitleaksignore"]
        numstat = "".join(f"1\t0\t{p}\0" for p in paths + ["src/security_notes.md"])
        self.assertEqual([p.split(":")[0] for p in flow.protected(numstat)], paths)

    def test_setup_step_is_protected(self):
        # .agent/setup runs before the agent with your environment.
        self.assertEqual(len(flow.protected("1\t0\t.agent/setup\0")), 1)


if __name__ == "__main__":
    unittest.main()
