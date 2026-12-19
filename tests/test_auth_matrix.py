import json
import sys
import unittest

from security_fixtures import PROFILE, Repo, matrix

ROLES = PROFILE["roles"]


def allowed(route, role, tenant):
    if tenant == "other" or role == "anonymous":
        return route == "GET /health" and role == "anonymous" and tenant == "own"
    if role == "agent" and route.startswith("POST /stock"):
        return False
    return True


def rows(head, routes, tenants=("own", "other"), **over):
    out = []
    for route in routes:
        for role in ROLES:
            for tenant in tenants:
                verdict = "allow" if allowed(route, role, tenant) else "deny"
                row = {"commit": head, "route": route, "role": role, "tenant": tenant,
                       "expect": verdict, "got": verdict, "test": f"{route} as {role} {tenant}"}
                row.update(over)
                out.append(row)
    return out


STOCK = ["GET /stock", "POST /stock/adjust"]


class AuthMatrixTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def results(self, items):
        self.repo.write(".agent/evidence/auth-matrix.jsonl", "".join(json.dumps(r) + "\n" for r in items))

    def verify(self):
        return matrix.verify(self.repo.root, "main")[0]

    def change_stock(self):
        self.repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h2)\n")
        return self.repo.commit("stock change")

    def test_no_route_change_has_empty_scope(self):
        self.repo.write("README.md", "x\n")
        self.repo.commit("docs")
        self.assertEqual(matrix.scope(self.repo.root, "main")[1], [])
        self.assertEqual(self.verify(), [])

    def test_changed_route_file_scopes_its_routes(self):
        self.change_stock()
        self.assertEqual(matrix.scope(self.repo.root, "main")[1], STOCK)

    def test_guard_change_scopes_every_route(self):
        self.repo.write("src/guards/auth.ts", "export const guard = 2\n")
        self.repo.commit("guard")
        self.assertEqual(matrix.scope(self.repo.root, "main")[1], ["GET /catalog"] + STOCK)

    def test_full_matrix_passes(self):
        head = self.change_stock()
        self.results(rows(head, STOCK))
        self.assertEqual(self.verify(), [])

    def test_missing_cell_fails(self):
        head = self.change_stock()
        self.results([r for r in rows(head, STOCK) if not (r["role"] == "staff" and r["tenant"] == "other")])
        problems = " ".join(self.verify())
        self.assertIn("staff", problems)
        self.assertIn("other", problems)

    def test_rows_from_another_commit_fail(self):
        self.change_stock()
        self.results(rows("b" * 40, STOCK))
        self.assertIn("commit", " ".join(self.verify()))

    def test_got_differs_from_expect_fails(self):
        head = self.change_stock()
        items = rows(head, STOCK)
        items[0]["got"] = "deny" if items[0]["expect"] == "allow" else "allow"
        self.results(items)
        self.assertIn("got", " ".join(self.verify()))

    def test_other_tenant_allow_fails(self):
        head = self.change_stock()
        items = rows(head, STOCK)
        for r in items:
            if r["tenant"] == "other" and r["role"] == "owner":
                r["expect"] = r["got"] = "allow"
        self.results(items)
        self.assertIn("another tenant", " ".join(self.verify()))

    def test_cross_tenant_route_may_allow(self):
        profile = dict(PROFILE, cross_tenant_routes=["GET /stock"])
        repo = Repo(profile=profile)
        self.addCleanup(repo.close)
        repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h2)\n")
        head = repo.commit("stock")
        items = rows(head, STOCK)
        for r in items:
            if r["route"] == "GET /stock" and r["tenant"] == "other" and r["role"] == "owner":
                r["expect"] = r["got"] = "allow"
        repo.write(".agent/evidence/auth-matrix.jsonl", "".join(json.dumps(r) + "\n" for r in items))
        self.assertEqual(matrix.verify(repo.root, "main")[0], [])

    def test_anonymous_allow_off_public_list_fails(self):
        head = self.change_stock()
        items = rows(head, STOCK)
        for r in items:
            if r["role"] == "anonymous" and r["tenant"] == "own" and r["route"] == "GET /stock":
                r["expect"] = r["got"] = "allow"
        self.results(items)
        self.assertIn("anonymous", " ".join(self.verify()))

    def test_deny_rule_forces_deny(self):
        head = self.change_stock()
        items = rows(head, STOCK)
        for r in items:
            if r["role"] == "agent" and r["route"] == "POST /stock/adjust" and r["tenant"] == "own":
                r["expect"] = r["got"] = "allow"
        self.results(items)
        self.assertIn("deny rule", " ".join(self.verify()))

    def test_conflicting_duplicate_cells_fail(self):
        head = self.change_stock()
        items = rows(head, STOCK)
        twin = dict(items[0], expect="deny" if items[0]["expect"] == "allow" else "allow")
        twin["got"] = twin["expect"]
        self.results(items + [twin])
        self.assertIn("disagree", " ".join(self.verify()))

    def test_unknown_role_or_bad_row_fails(self):
        head = self.change_stock()
        self.results(rows(head, STOCK) + [dict(rows(head, STOCK)[0], role="root")])
        self.assertIn("root", " ".join(self.verify()))
        self.results(rows(head, STOCK) + [{"commit": head}])
        self.assertIn("line", " ".join(self.verify()))

    def test_no_results_file_fails_when_routes_in_scope(self):
        self.change_stock()
        self.assertIn("no results", " ".join(self.verify()))

    def test_oversized_results_fail(self):
        head = self.change_stock()
        self.repo.write(".agent/evidence/auth-matrix.jsonl", json.dumps(rows(head, STOCK)[0]) + "\n" + "x" * 6_000_000)
        self.assertIn("bytes", " ".join(self.verify()))

    def test_single_tenant_has_no_other_cells(self):
        repo = Repo(tenant="none")
        self.addCleanup(repo.close)
        repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h2)\n")
        head = repo.commit("stock")
        repo.write(".agent/evidence/auth-matrix.jsonl", "".join(json.dumps(r) + "\n" for r in rows(head, STOCK, tenants=("own",))))
        self.assertEqual(matrix.verify(repo.root, "main")[0], [])

    def test_tenant_key_adds_other_tenant_cells(self):
        head = self.change_stock()
        self.results(rows(head, STOCK, tenants=("own",)))
        self.assertIn("other", " ".join(self.verify()))

    def test_api_unset_fails_and_api_false_passes(self):
        for api, ok in ((None, False), (False, True)):
            with self.subTest(api=api):
                repo = Repo(profile={"api": api, "roles": []})
                self.addCleanup(repo.close)
                repo.write("src/stock.routes.ts", "x\n")
                repo.commit("x")
                self.assertEqual(matrix.verify(repo.root, "main")[0] == [], ok)

    def test_route_files_matching_nothing_fails(self):
        repo = Repo(profile=dict(PROFILE, route_files=["api/*.go"]))
        self.addCleanup(repo.close)
        self.assertIn("match no file", " ".join(matrix.verify(repo.root, "main")[0]))

    def test_bad_route_pattern_fails(self):
        repo = Repo(profile=dict(PROFILE, route_pattern="router\\.(get)"))
        self.addCleanup(repo.close)
        self.assertIn("method", " ".join(matrix.verify(repo.root, "main")[0]))

    def test_deleted_guard_scopes_every_route(self):
        self.repo.git("rm", "-q", "src/guards/auth.ts")
        self.repo.commit("drop guard")
        self.assertEqual(matrix.scope(self.repo.root, "main")[1], ["GET /catalog"] + STOCK)

    def test_deleted_route_file_scopes_every_route(self):
        self.repo.git("rm", "-q", "src/catalog.routes.ts")
        self.repo.commit("drop catalog")
        self.assertEqual(matrix.scope(self.repo.root, "main")[1], STOCK)

    def test_route_like_line_the_pattern_misses_fails(self):
        for line in ("router.route('/stock/wipe').post(h)", "router.delete(`/stock/purge`, h)", "r.post('/stock/x', h)"):
            with self.subTest(line=line):
                self.repo.write("src/stock.routes.ts", f"router.get('/stock', h)\n{line}\n")
                self.assertIn("route_pattern", " ".join(self.verify()))

    def test_route_helper_file_and_plain_calls_pass(self):
        self.repo.write("src/routes.types.ts", "export type R = 1\n")
        self.repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h)\n"
                        "res.redirect('/login')\nrouter.use('/admin', admin)\nreq.path.startsWith('/public')\n")
        head = self.repo.commit("helpers")
        self.results(rows(head, STOCK))
        self.assertEqual(self.verify(), [])

    def test_route_with_non_literal_path_fails(self):
        for line in ("router.post(WIPE, h)", "router['post']('/x', h)", "router.post(`${base}/x`, h)"):
            with self.subTest(line=line):
                self.repo.write("src/stock.routes.ts", f"router.get('/stock', h)\n{line}\n")
                self.assertIn("route_pattern", " ".join(self.verify()))

    def test_route_declared_outside_route_files_fails(self):
        self.repo.write("src/app.ts", "app.post('/stock/wipe', h)\n")
        self.repo.commit("sneaky route")
        self.assertIn("src/app.ts", " ".join(self.verify()))

    def test_client_files_may_call_routes(self):
        repo = Repo(profile=dict(PROFILE, not_route_files=["web/*"]))
        self.addCleanup(repo.close)
        repo.write("web/api.ts", "axios.post('/stock/adjust', body)\n")
        repo.commit("client")
        self.assertEqual(matrix.verify(repo.root, "main")[0], [])

    def test_public_route_may_allow_other_tenant(self):
        self.repo.write("src/catalog.routes.ts", "router.get('/catalog', h)\nrouter.get('/health', h)\n")
        head = self.repo.commit("health")
        items = rows(head, ["GET /catalog"])
        for role in ROLES:
            for tenant in ("own", "other"):
                verdict = "allow" if role != "anonymous" or tenant == "own" else "deny"
                items.append({"commit": head, "route": "GET /health", "role": role, "tenant": tenant,
                              "expect": verdict, "got": verdict, "test": "health is public"})
        self.results(items)
        self.assertEqual(self.verify(), [])

    def test_same_path_in_two_mounted_routers_passes(self):
        self.repo.write("src/stock.routes.ts", "router.get('/', h)\nrouter.get('/:id', h)\n")
        self.repo.write("src/catalog.routes.ts", "router.get('/', h)\nrouter.get('/:id', h)\n")
        head = self.repo.commit("two routers")
        self.results(rows(head, ["GET /", "GET /:id"]))
        self.assertEqual(self.verify(), [])

    def test_public_route_declared_in_two_files_fails(self):
        self.repo.write("src/catalog.routes.ts", "router.get('/catalog', h)\nrouter.get('/health', h)\n")
        self.repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h)\nrouter.get('/health', dump)\n")
        self.repo.commit("shadow health")
        self.assertIn("GET /health", " ".join(self.verify()))

    def test_route_declared_twice_in_one_file_fails(self):
        self.repo.write("src/stock.routes.ts", "router.get('/stock', h)\nrouter.post('/stock/adjust', h)\nrouter.get('/stock', dump)\n")
        self.repo.commit("twice")
        self.assertIn("twice", " ".join(self.verify()))

    def test_large_or_binary_changed_files_are_skipped(self):
        self.repo.write("package-lock.json", "x" * 1_200_000)
        (self.repo.root / "logo.png").write_bytes(b"\x89PNG\x00" + b"\x00" * 2000)
        self.repo.commit("lockfile")
        self.assertEqual(self.verify(), [])

    def test_settings_calls_are_not_routes(self):
        self.repo.write("src/app.ts", "app.get('env')\napp.get('port')\nreq.app.get('x')\n")
        self.repo.commit("settings")
        self.assertEqual(self.verify(), [])

    def test_route_in_server_code_under_test_named_folder_fails(self):
        for rel in ("src/test_mode.js", "src/api/spec/stock.js", "src/test/routes2.js"):
            with self.subTest(rel=rel):
                repo = Repo()
                self.addCleanup(repo.close)
                repo.write(rel, "router.post('/stores/:id/stock', h)\n")
                repo.commit("hidden")
                self.assertIn(rel, " ".join(matrix.verify(repo.root, "main")[0]))

    def test_unclosed_quote_cannot_hide_next_line(self):
        repo = Repo(profile=dict(PROFILE, route_pattern="\\b\\w+\\.(?P<method>get|post|put|patch|delete)\\(\\s*['\"`](?P<path>/[^'\"`\\n]*)"))
        self.addCleanup(repo.close)
        repo.write("src/stock.routes.ts", "router.get('/stock', h)\n// router.get('/v1 is gone\nrouter.post(STOCK_PATH, save)\n")
        self.assertIn("route_pattern", " ".join(matrix.verify(repo.root, "main")[0]))

    def test_run_deletes_stale_results_and_passes_head(self):
        head = self.change_stock()
        self.results(rows(head, STOCK))
        writer = ("import json,os\nfrom pathlib import Path\n"
                  f"rows={json.dumps(rows('HEAD', STOCK))}\n"
                  "out=Path(os.environ['AUTH_MATRIX_OUT'])\n"
                  "out.write_text(''.join(json.dumps(dict(r,commit=os.environ['AGENT_HEAD']))+'\\n' for r in rows))\n")
        self.repo.write("write_rows.py", writer)
        code = matrix.main(["run", "--base", "main", "--root", str(self.repo.root), "--", sys.executable, "write_rows.py"])
        self.assertEqual(code, 0)
        self.assertIn("cells", (self.repo.root / ".agent/evidence/auth-matrix.md").read_text())
        code = matrix.main(["run", "--base", "main", "--root", str(self.repo.root), "--", sys.executable, "-c", "pass"])
        self.assertEqual(code, 1)

    def test_run_fails_when_test_command_fails(self):
        self.change_stock()
        code = matrix.main(["run", "--base", "main", "--root", str(self.repo.root), "--", sys.executable, "-c", "raise SystemExit(3)"])
        self.assertEqual(code, 1)

    def test_run_skips_tests_when_nothing_in_scope(self):
        code = matrix.main(["run", "--base", "main", "--root", str(self.repo.root), "--", sys.executable, "-c", "raise SystemExit(3)"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
