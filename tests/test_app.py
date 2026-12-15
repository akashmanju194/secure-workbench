"""The app must open cleanly and say plainly what does not work yet."""

import sys
import unittest

from fastapi.testclient import TestClient

from server.app import app
from server.tools import sandbox


class AppTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_page_and_its_files_load(self):
        for path in ["/", "/static/style.css", "/static/app.js", "/static/icon.svg"]:
            self.assertEqual(200, self.client.get(path).status_code, path)

    def test_browser_is_told_to_refuse_outside_content(self):
        policy = self.client.get("/").headers["content-security-policy"]
        self.assertIn("default-src 'self'", policy)
        self.assertNotIn("http", policy)

    def test_built_in_docs_pages_are_off(self):
        for path in ["/docs", "/redoc", "/openapi.json"]:
            self.assertEqual(404, self.client.get(path).status_code, path)

    def test_chat_and_upload_refuse_instead_of_answering(self):
        for path in ["/api/chat", "/api/upload"]:
            response = self.client.post(path, json={"prompt": "What is the remaining life?"})
            self.assertEqual(503, response.status_code, path)
            self.assertEqual(["detail"], list(response.json()))
            self.assertIn("not available yet", response.json()["detail"])

    def test_removed_addresses_are_gone(self):
        for path in ["/api/network-audit", "/api/network-status", "/api/samples/x.png"]:
            self.assertEqual(404, self.client.get(path).status_code, path)

    def test_status_claims_nothing_works(self):
        features = self.client.get("/api/status").json()["features"]
        self.assertEqual(["chat", "files", "inspection", "documents", "code", "network"], [f["id"] for f in features])
        self.assertEqual({False}, {f["available"] for f in features})

    def test_no_address_makes_the_app_connect_anywhere(self):
        calls = []
        sys.addaudithook(lambda event, args: calls.append((event, args[1:]))
                         if event in ("socket.connect", "socket.getaddrinfo") else None)
        paths = [route.path for route in app.routes if "{" not in route.path]
        self.assertIn("/api/models", paths)
        calls.clear()
        for path in paths + ["/missing", "/docs", "/static/missing.js"]:
            self.client.get(path)
            self.client.post(path, json={"prompt": "hello"})
        self.assertEqual([], calls)

    def test_models_are_listed_as_untested(self):
        models = self.client.get("/api/models").json()["models"]
        self.assertEqual(5, len(models))
        for model in models:
            self.assertFalse(model["tested"], model["name"])
            self.assertIsNone(model["scores"], model["name"])
            self.assertTrue(model["licence"], model["name"])

    def test_code_cannot_be_run(self):
        with self.assertRaises(sandbox.SandboxNotAvailable):
            sandbox.execute("print('hello')")


if __name__ == "__main__":
    unittest.main()
