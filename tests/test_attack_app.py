import http.server
import importlib
import json
import os
import sys
import unittest.mock
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "templates/agent-env/scripts/agent"))
import attack_app as aa  # noqa: E402

TOKEN = "Bearer good-token"


def make_handler(flaws: set[str]):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status: int, text: str, kind: str = "application/json"):
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_any(self):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if url.path == "/health":
                return self.reply(200, "ok", "text/plain")
            if "all-404" in flaws or url.path.startswith("/__agent"):
                return self.reply(404, '{"error": "no such route"}')
            if "missing-record" in flaws and url.path.rstrip("/").split("/")[-1] == "1":
                return self.reply(404, '{"error": "no such order"}')
            if "stream" in flaws and url.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: hi\n\n")
                self.wfile.flush()
                __import__("time").sleep(aa.TIMEOUT + 2)
                return None
            if "broken" in flaws:
                return self.reply(500, "Traceback (most recent call last):", "text/plain")
            if self.headers.get("Authorization") != TOKEN and "no-auth" not in flaws:
                return self.reply(401, '{"error": "sign in"}')
            if "redirect" in flaws and self.headers.get("Authorization") != TOKEN:
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if body and self.command in ("POST", "PUT", "PATCH"):
                try:
                    json.loads(body)
                except ValueError:
                    if "crash-on-json" in flaws:
                        return self.reply(500, "Traceback (most recent call last):\n  File app.py, line 3", "text/plain")
                    return self.reply(400, '{"error": "bad json"}')
            query = " ".join(v for vals in parse_qs(url.query).values() for v in vals) + " " + url.path
            if "own-url" in flaws:
                return self.reply(200, '{"next": "http://127.0.0.1:3000/orders?page=2"}')
            if "word" in flaws:
                return self.reply(200, '{"store": "database"}')
            if "reflect" in flaws:
                return self.reply(200, f"<p>{query}</p>", "text/html")
            if "leak-token" in flaws:
                return self.reply(200, '{"debug": "ghp_abcdefghijklmnopqrstuvwxyz0123"}')
            if "hang" in flaws and body.startswith(b"[["):
                __import__("time").sleep(aa.TIMEOUT + 2)
            if "crash-on-sql" in flaws and "'" in query:
                return self.reply(500, "SQLSTATE[42000]: syntax error at or near", "text/plain")
            return self.reply(200, '{"ok": true}')

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    return Handler


class AttackTests(unittest.TestCase):
    def setUp(self):
        patcher = unittest.mock.patch.object(aa, "TIMEOUT", 2)
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, flaws=()):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(set(flaws)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def attack(self, url, routes="GET /health public\nGET /orders/:id\nPOST /cart\n", auth=TOKEN):
        return aa.attack(url, aa.parse_routes(routes), auth=f"Authorization: {auth}" if auth else None)

    def test_a_safe_app_passes_every_probe(self):
        failures = [line for line in self.attack(self.serve()) if line.startswith("FAIL")]
        self.assertEqual(failures, [])

    def test_each_flaw_is_caught(self):
        cases = {"no-auth": "without auth", "crash-on-json": "server error", "reflect": "reflects",
                 "leak-token": "secret", "crash-on-sql": "server error", "redirect": None}
        for flaw, words in cases.items():
            with self.subTest(flaw=flaw):
                failures = [line for line in self.attack(self.serve({flaw})) if line.startswith("FAIL")]
                if words is None:
                    self.assertEqual(failures, [], "a redirect to sign in is a deny")
                else:
                    self.assertTrue(any(words in line for line in failures), failures)

    def test_without_an_auth_header_only_the_unauthenticated_probes_run(self):
        lines = self.attack(self.serve(), auth=None)
        self.assertFalse(any(line.startswith("FAIL") for line in lines), lines)
        self.assertTrue(any(line.startswith("skip") for line in lines))

    def test_only_the_local_app_is_a_target(self):
        for url in ("http://example.com", "https://10.0.0.5:3000", "http://127.0.0.1.evil.com", "file:///etc/passwd"):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "local app"):
                    aa.check_target(url)
        aa.check_target("http://127.0.0.1:3000")
        aa.check_target("http://localhost:8080/api")

    def test_routes_are_parsed_strictly_and_bounded(self):
        routes = aa.parse_routes("# scope\nGET /a\npost /b/{id} public\n\n")
        self.assertEqual(routes, [("GET", "/a", False), ("POST", "/b/{id}", True)])
        for bad in ("FETCH /a", "GET a", "GET /a extra", "GET http://x/a"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    aa.parse_routes(bad + "\n")
        with self.assertRaisesRegex(ValueError, "at most"):
            aa.parse_routes("".join(f"GET /r{i}\n" for i in range(aa.MAX_ROUTES + 1)))

    def test_path_parameters_get_hostile_values(self):
        paths = aa.fill_params("/orders/:id/items/{item}/[slug]")
        self.assertTrue(paths)
        self.assertTrue(all(":" not in p.split("?")[0][1:] and "{" not in p and "[" not in p for p in paths))

    def test_a_proxy_in_the_environment_is_never_used(self):
        seen = []

        class Proxy(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_POST = do_GET

        proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        address = f"http://127.0.0.1:{proxy.server_address[1]}"
        with unittest.mock.patch.dict(os.environ, {"http_proxy": address, "HTTP_PROXY": address, "https_proxy": address,
                                                   "NO_PROXY": "", "no_proxy": ""}):
            importlib.reload(aa)
            lines = aa.attack(self.serve({"no-auth"}), aa.parse_routes("GET /orders/:id\n"), auth="Authorization: Bearer x")
        importlib.reload(aa)
        self.assertEqual(seen, [])
        self.assertTrue(any("without auth" in line for line in lines))

    def test_a_probe_that_hangs_fails(self):
        lines = self.attack(self.serve({"hang"}), routes="POST /cart\n")
        self.assertTrue(any(line.startswith("FAIL") and "no answer" in line for line in lines), lines)

    def test_a_common_word_in_a_secret_named_env_var_is_not_a_leak(self):
        with unittest.mock.patch.dict(os.environ, {"SESSION_DRIVER": "database", "AUTH_MODE": "password"}):
            lines = self.attack(self.serve({"word"}))
        self.assertFalse(any(line.startswith("FAIL") for line in lines), lines)
        with unittest.mock.patch.dict(os.environ, {"API_KEY": "k3y-Value-0123456789abc"}):
            self.assertTrue(aa.judge(200, "application/json", "x k3y-Value-0123456789abc"))
        self.assertTrue(aa.judge(200, "application/json", "Bearer good-token here", secrets=("Bearer good-token",)))

    def test_a_pass_that_never_reaches_the_app_fails(self):
        routes = Path(tempfile.mkdtemp()) / "routes.txt"
        routes.write_text("# nothing\n")
        self.assertEqual(aa.main([self.serve(), str(routes)]), 1)
        lines = aa.attack("http://127.0.0.1:1", aa.parse_routes("GET /feed public\n"))
        self.assertTrue(any(line.startswith("FAIL") and "no answer" in line for line in lines), lines)
        lines = self.attack(self.serve({"all-404"}), routes="POST /orders\nGET /feed public\n")
        self.assertTrue(any("route not found" in line for line in lines), lines)

    def test_ordinary_apps_do_not_fail(self):
        cases = {"missing-record": "GET /orders/:id\nDELETE /orders/:id\nGET /products/:id public\n", "stream": "GET /events public\n"}
        for flaw, routes in cases.items():
            with self.subTest(flaw=flaw):
                lines = self.attack(self.serve({flaw}), routes=routes)
                self.assertFalse(any(line.startswith("FAIL") for line in lines), lines)
        with unittest.mock.patch.dict(os.environ, {"APP_URL": "http://127.0.0.1:3000"}):
            lines = self.attack(self.serve({"own-url"}))
        self.assertFalse(any(line.startswith("FAIL") for line in lines), lines)

    def test_without_a_credential_a_missing_route_or_an_empty_pass_fails(self):
        lines = self.attack(self.serve({"all-404"}), routes="POST /orders\nDELETE /orders/:id\n", auth=None)
        self.assertTrue(any("route not found" in line for line in lines), lines)
        routes = Path(tempfile.mkdtemp()) / "routes.txt"
        routes.write_text("POST /cart\n")
        with unittest.mock.patch.dict(os.environ, {"AGENT_ATTACK_AUTH": ""}):
            self.assertEqual(aa.main([self.serve(), str(routes)]), 1)

    def test_public_routes_are_named_in_the_log(self):
        lines = self.attack(self.serve())
        self.assertTrue(any("GET /health (public)" in line for line in lines), lines)

    def test_alive_asks_the_app_itself(self):
        self.assertEqual(aa.main(["alive", self.serve()]), 0)
        self.assertEqual(aa.main(["alive", self.serve({"broken"})]), 1)
        self.assertEqual(aa.main(["alive", "http://127.0.0.1:1"]), 1)
        self.assertEqual(aa.main(["alive", "http://example.com"]), 3)

    def test_main_exits_non_zero_on_a_flaw(self):
        url = self.serve({"no-auth"})
        routes = Path(tempfile.mkdtemp()) / "routes.txt"
        routes.write_text("GET /orders/:id\nGET /health public\n")
        self.assertEqual(aa.main([url, str(routes)]), 1)
        self.assertEqual(aa.main([self.serve(), str(routes)]), 0)


if __name__ == "__main__":
    unittest.main()
