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

    def test_mention_outside_blocked_line_is_ignored(self):
        self.assertEqual(flow.pick([issue(2, "See #1 for context")], {1}), 2)


class VerdictTests(unittest.TestCase):
    since = "2026-12-11T09:00:00Z"

    def test_latest_bot_verdict_after_since(self):
        comments = [
            comment("Verdict: needs changes\nAct on: 1", at="2026-12-11T09:30:00Z"),
            comment("Verdict: ready for you", at="2026-12-11T09:40:00Z"),
        ]
        self.assertEqual(flow.verdict(comments, self.since), "ready")

    def test_ignores_humans_and_stale_comments(self):
        comments = [
            comment("Verdict: ready for you", login="someone"),
            comment("Verdict: ready for you", at="2026-12-11T08:00:00Z"),
            comment("Verdict: needs changes"),
        ]
        self.assertEqual(flow.verdict(comments, self.since), "changes")

    def test_none_and_unknown(self):
        self.assertEqual(flow.verdict([comment("Looks fine")], self.since), "none")
        self.assertEqual(flow.verdict([comment("Verdict: maybe")], self.since), "blocked")


class RoundTests(unittest.TestCase):
    def test_counts_fix_labels_only(self):
        labels = [{"name": "agent-fix-1"}, {"name": "agent-fix-2"}, {"name": "agent-fix"}, "bug"]
        self.assertEqual(flow.rounds(labels), 2)


if __name__ == "__main__":
    unittest.main()
