import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "templates/agent-env/.agent/security/semgrep"
SEMGREP = shutil.which("semgrep") or str(ROOT / ".agent/tools/venv/bin/semgrep")

CASES = {
    "js-code-from-string": (
        "eval(userInput);\nconst f = new Function('a', body);\n",
        "const data = JSON.parse(userInput);\n",
    ),
    "js-shell-command": (
        "const cp = require('child_process');\ncp.exec('ls ' + dir);\n",
        "const cp = require('child_process');\ncp.execFile('ls', [dir]);\ncp.exec('ls -la');\nconst m = /a/.exec(s);\n",
    ),
    "js-sql-built-from-strings": (
        "db.query(`SELECT * FROM users WHERE id = ${id}`);\n",
        "db.query('SELECT * FROM users WHERE id = $1', [id]);\n",
    ),
    "js-html-from-data": (
        "el.innerHTML = comment.text;\n",
        "el.textContent = comment.text;\nel.innerHTML = '';\n",
    ),
    "js-tls-check-off": (
        "https.request({ host, rejectUnauthorized: false });\n",
        "https.request({ host });\n",
    ),
    "js-request-to-dangerous-sink": (
        "app.get('/f', (req, res) => {\n  res.redirect(req.query.next);\n});\n"
        "app.get('/o', async (req, res) => {\n  await Orders.find(req.body);\n});\n",
        "app.get('/f', (req, res) => {\n  const next = Next.parse(req.query.next);\n  res.redirect(next);\n});\n",
    ),
    "py-code-from-string": (
        "eval(user_input)\nexec(code)\n",
        "data = json.loads(user_input)\n",
    ),
    "py-shell-command": (
        "subprocess.run(cmd, shell=True)\nos.system('rm ' + path)\n",
        "subprocess.run(['rm', path])\nos.system('clear')\n",
    ),
    "py-unsafe-deserialize": (
        "obj = pickle.loads(blob)\ncfg = yaml.load(text)\n",
        "cfg = yaml.safe_load(text)\ncfg = yaml.load(text, Loader=yaml.SafeLoader)\n",
    ),
    "py-sql-built-from-strings": (
        "cur.execute(f\"SELECT * FROM t WHERE id = {item_id}\")\ncur.execute('SELECT * FROM t WHERE id = %s' % item_id)\n",
        "cur.execute('SELECT * FROM t WHERE id = %s', (item_id,))\n",
    ),
    "py-tls-check-off": (
        "requests.get(url, verify=False)\n",
        "requests.get(url, timeout=5)\n",
    ),
    "py-token-check-off": (
        "jwt.decode(token, options={'verify_signature': False})\n",
        "jwt.decode(token, key, algorithms=['HS256'])\n",
    ),
    "py-debug-server": (
        "app.run(host='0.0.0.0', debug=True)\n",
        "app.run(host='127.0.0.1')\n",
    ),
    "py-insecure-tempfile": (
        "name = tempfile.mktemp()\n",
        "fd, name = tempfile.mkstemp()\n",
    ),
}


def rule_ids() -> set[str]:
    text = (RULES / "kit-web.yml").read_text()
    return {line.split("id:", 1)[1].strip() for line in text.splitlines() if line.strip().startswith("- id:")}


@unittest.skipUnless(Path(SEMGREP).exists() or shutil.which("semgrep"), "semgrep not installed: bash templates/agent-env/scripts/agent/install-scanners.sh")
class SemgrepRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        targets = []
        for rule, (bad, good) in CASES.items():
            ext = "py" if rule.startswith("py-") else "js"
            for kind, code in (("bad", bad), ("good", good)):
                target = cls.tmp / f"{rule}.{kind}.{ext}"
                target.write_text(code)
                targets.append(str(target))
        configs = [arg for path in sorted(RULES.glob("*.yml")) for arg in ("--config", str(path))]
        run = subprocess.run(
            [SEMGREP, "scan", "--metrics=off", "--disable-version-check", "--json", "--quiet", *configs, *targets],
            capture_output=True, text=True, check=False, cwd=cls.tmp,
        )
        cls.report = json.loads(run.stdout)
        cls.hits = {}
        for result in cls.report["results"]:
            name = Path(result["path"]).name
            cls.hits.setdefault(name, set()).add(result["check_id"].rsplit(".", 1)[-1])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_rules_load_without_errors(self):
        self.assertEqual([e for e in self.report["errors"] if e.get("level") == "error"], [])

    def test_every_rule_has_a_case(self):
        self.assertEqual(rule_ids(), set(CASES))

    def test_bad_examples_fire_their_rule(self):
        for rule in CASES:
            ext = "py" if rule.startswith("py-") else "js"
            with self.subTest(rule=rule):
                self.assertIn(rule, self.hits.get(f"{rule}.bad.{ext}", set()))

    def test_good_examples_stay_quiet(self):
        for rule in CASES:
            ext = "py" if rule.startswith("py-") else "js"
            with self.subTest(rule=rule):
                self.assertEqual(self.hits.get(f"{rule}.good.{ext}", set()), set())


if __name__ == "__main__":
    unittest.main()
