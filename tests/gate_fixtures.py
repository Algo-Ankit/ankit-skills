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
    f"- ok: {name} (1s)\n" for name in ("lint", "types", "boundaries", "tests", "secrets", "deps-audit", "dead-code", "complexity", "size", "no-new-comments", "acceptance")
)
BODY = ("## What changed\nx\n\n## Evidence\n- [x] agent-check green [check: lint]\n- `npm test` tests/cart.test.ts: 12 passed [check: tests]\n"
        "- the catalog price is charged [proof: cart-total]\n")
ACCEPT = "cart-total: curl -fsS localhost:3000/cart/total\n"


def proof_kw(head=HEAD):
    return {"acceptance": ACCEPT, "proof": gate.pg.ci_proof(ACCEPT, head, True)}


def write_proof(root, head=HEAD):
    import hashlib
    logs = root / ".agent/evidence/proof"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "cart-total.log").write_text("200 total=10\n")
    (root / "acceptance.txt").write_text(ACCEPT)
    entry = {"name": "cart-total", "command_sha256": gate.pg.sha256("curl -fsS localhost:3000/cart/total"), "exit": 0,
             "log": "cart-total.log", "log_sha256": hashlib.sha256(b"200 total=10\n").hexdigest()}
    doc = {"tool": "verify-app.sh", "head": head, "acceptance_sha256": gate.pg.sha256(ACCEPT), "scenarios": [entry]}
    (root / ".agent/evidence/proof.json").write_text(json.dumps(doc))
    return ["--acceptance", str(root / "acceptance.txt"), "--proof", str(root / ".agent/evidence/proof.json")]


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
