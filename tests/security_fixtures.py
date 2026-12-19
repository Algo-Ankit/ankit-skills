"""Temporary git repos and module loaders for the threat model and auth matrix tests."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent"


def load(name):
    spec = importlib.util.spec_from_file_location(name, AGENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


profile_mod = load("security_profile")
threat = load("threat_model")
matrix = load("auth_matrix")

PROFILE = {
    "api": True,
    "roles": ["owner", "staff", "agent", "anonymous"],
    "anonymous_role": "anonymous",
    "route_files": ["src/*routes*.ts"],
    "guard_files": ["src/guards/*"],
    "route_pattern": "router\\.(?P<method>get|post|put|patch|delete)\\(\\s*['\"](?P<path>[^'\"]+)",
    "public_routes": ["GET /health"],
    "cross_tenant_routes": [],
    "deny": [{"role": "agent", "methods": ["POST", "PUT", "PATCH", "DELETE"], "paths": ["*/stock*"]}],
}


class Repo:
    def __init__(self, tenant="store_id", profile=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write(".agent/project.md", f"# Project config\n\n- Tenant key: {tenant}\n- Default branch: main\n")
        self.write(".agent/security-profile.json", json.dumps(PROFILE if profile is None else profile))
        self.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h)\n")
        self.write("src/catalog.routes.ts", "router.get('/catalog', h)\n")
        self.write("src/guards/auth.ts", "export const guard = 1\n")
        self.write("README.md", "app\n")
        self.commit("base")
        self.git("switch", "-q", "-c", "inv-12-po")

    def close(self):
        self.tmp.cleanup()

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True, env=env).stdout.strip()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def head(self):
        return self.git("rev-parse", "HEAD")


def threat_doc(**over):
    doc = {
        "ticket": "INV-12",
        "summary": "Purchase order stock adjust",
        "assets": ["stock counts"],
        "actors": ["owner", "staff", "agent", "anonymous", "other-tenant"],
        "surfaces": ["src/stock.routes.ts", "src/guards/*"],
        "threats": [
            {"id": "T1", "kind": "elevation", "who": "agent", "what": "agent adjusts stock",
             "mitigation": "service refuses agent actors", "test": "tests/stock.test.ts::agent cannot adjust stock"},
            {"id": "T2", "kind": "info-disclosure", "who": "other-tenant", "what": "reads another store's stock",
             "mitigation": "store guard", "test": "tests/stock.test.ts::other store is denied"},
        ],
    }
    doc.update(over)
    return doc


STOCK_TEST = "it('agent cannot adjust stock')\nit('other store is denied')\n"
