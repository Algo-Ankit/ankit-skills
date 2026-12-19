import http.server
import json
import sys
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
            if "reflect" in flaws:
                return self.reply(200, f"<p>{query}</p>", "text/html")
            if "leak-token" in flaws:
                return self.reply(200, '{"debug": "ghp_abcdefghijklmnopqrstuvwxyz0123"}')
            if "crash-on-sql" in flaws and "'" in query:
                return self.reply(500, "SQLSTATE[42000]: syntax error at or near", "text/plain")
            return self.reply(200, '{"ok": true}')

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    return Handler


class AttackTests(unittest.TestCase):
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
        self.assertTrue(any("skipped" in line for line in lines))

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

    def test_main_exits_non_zero_on_a_flaw(self):
        url = self.serve({"no-auth"})
        routes = Path(tempfile.mkdtemp()) / "routes.txt"
        routes.write_text("GET /orders/:id\n")
        self.assertEqual(aa.main([url, str(routes)]), 1)
        self.assertEqual(aa.main([self.serve(), str(routes)]), 0)


if __name__ == "__main__":
    unittest.main()
