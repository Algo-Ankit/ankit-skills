import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "templates/agent-env/.agent/security/semgrep"
SEMGREP = shutil.which("semgrep") or str(Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent-kit-tools/venv/bin/semgrep")

CASES = {
    "js-code-from-string": (
        "eval(userInput);\nconst f = new Function('a', body);\nconst g = Function(body);\n",
        "const data = JSON.parse(userInput);\n",
    ),
    "js-shell-command": (
        "const cp = require('child_process');\ncp.exec('ls ' + dir);\n"
        "const { exec: run } = require('child_process');\nrun(req.query.c);\n"
        "require('node:child_process').execSync(cmd);\n",
        "const cp = require('child_process');\ncp.execFile('ls', [dir]);\ncp.exec('ls -la');\nconst m = /a/.exec(s);\n"
        "const { execFile: run } = require('child_process');\nrun('ls', [dir]);\nformat(dir);\n",
    ),
    "js-sql-built-from-strings": (
        "db.query(`SELECT * FROM users WHERE id = ${id}`);\nconst q = 'SELECT * FROM t WHERE n = ' + name;\ndb.query(q);\n",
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
        "app.get('/s', (req, res) => {\n  res.sendFile(String(req.params.p));\n});\n"
        "app.get('/o', async (req, res) => {\n  await Orders.find(req.body);\n});\n",
        "app.get('/f', (req, res) => {\n  const next = Next.parse(req.query.next);\n  res.redirect(next);\n});\n",
    ),
    "py-code-from-string": (
        "eval(user_input)\nexec(code)\n",
        "data = json.loads(user_input)\n",
    ),
    "py-shell-command": (
        "subprocess.run(cmd, shell=True)\nos.system('rm ' + path)\nsubprocess.call(cmd, shell=1)\n",
        "subprocess.run(['rm', path])\nos.system('clear')\n",
    ),
    "py-unsafe-deserialize": (
        "obj = pickle.loads(blob)\ncfg = yaml.load(text)\n",
        "cfg = yaml.safe_load(text)\ncfg = yaml.load(text, Loader=yaml.SafeLoader)\n",
    ),
    "py-sql-built-from-strings": (
        "cur.execute(f\"SELECT * FROM t WHERE id = {item_id}\")\ncur.execute('SELECT * FROM t WHERE id = %s' % item_id)\n"
        "q = 'SELECT * FROM t WHERE n = ' + name\ncur.execute(q)\n",
        "cur.execute('SELECT * FROM t WHERE id = %s', (item_id,))\n",
    ),
    "py-tls-check-off": (
        "requests.get(url, verify=False)\nrequests.post(url, verify=0)\n",
        "requests.get(url, timeout=5)\n",
    ),
    "py-token-check-off": (
        "jwt.decode(token, options={'verify_signature': False})\n",
        "jwt.decode(token, key, algorithms=['HS256'])\n",
    ),
    "py-debug-server": (
        "app.run(host='0.0.0.0', debug=True)\napp.run(debug=1)\n",
        "app.run(host='127.0.0.1')\n",
    ),
    "py-insecure-tempfile": (
        "name = tempfile.mktemp()\n",
        "fd, name = tempfile.mkstemp()\n",
    ),
}


BAD_LINES = {
    "js-code-from-string": {1, 2, 3}, "js-shell-command": {2, 4, 5}, "js-sql-built-from-strings": {1, 3},
    "js-html-from-data": {1}, "js-tls-check-off": {1}, "js-request-to-dangerous-sink": {2, 5, 8},
    "py-code-from-string": {1, 2}, "py-shell-command": {1, 2, 3}, "py-unsafe-deserialize": {1, 2},
    "py-sql-built-from-strings": {1, 2, 4}, "py-tls-check-off": {1, 2}, "py-token-check-off": {1},
    "py-debug-server": {1, 2}, "py-insecure-tempfile": {1},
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
        cls.hits, cls.lines = {}, {}
        for result in cls.report["results"]:
            name, rule = Path(result["path"]).name, result["check_id"].rsplit(".", 1)[-1]
            cls.hits.setdefault(name, set()).add(rule)
            cls.lines.setdefault((name, rule), set()).add(result["start"]["line"])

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
                self.assertEqual(self.lines.get((f"{rule}.bad.{ext}", rule), set()), BAD_LINES[rule])

    def test_good_examples_stay_quiet(self):
        for rule in CASES:
            ext = "py" if rule.startswith("py-") else "js"
            with self.subTest(rule=rule):
                self.assertEqual(self.hits.get(f"{rule}.good.{ext}", set()), set())


if __name__ == "__main__":
    unittest.main()
