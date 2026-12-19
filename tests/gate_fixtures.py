"""Shared loaders and builders for the review gate tests."""
import importlib.util
import json
import sys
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
    f"- ok: {name} (1s)\n" for name in ("lint", "types", "boundaries", "tests", "secrets", "deps-audit", "dead-code", "complexity", "size", "no-new-comments", "threat-model", "auth-matrix")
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
