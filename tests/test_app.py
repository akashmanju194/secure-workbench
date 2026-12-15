"""The app chats with a local model, and says plainly what does not work."""

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from server import chat as chat_module
from server.app import create_app
from server.ollama import OllamaClient
from server.tools import sandbox
from tests.fake_ollama import FakeOllama


class AppTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.app = create_app(Path(folder.name) / "jobs.db", OllamaClient(self.fake.url))
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8080")

    def ask(self, message="Hello", **more):
        """Sends a message and returns the events of the reply."""
        response = self.client.post("/api/chat", json={"message": message, **more})
        self.assertEqual(200, response.status_code, response.text)
        return [json.loads(line) for line in response.text.splitlines()]

    def in_background(self, message):
        """Starts a slow reply and waits until it is in the record."""
        self.fake.pause = 0.02
        self.fake.reply = [self.fake.reply[0]] * 500
        events = []
        thread = threading.Thread(target=lambda: events.extend(self.ask(message)))
        thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            chats = self.client.get("/api/chats").json()["chats"]
            steps = self.client.get(f"/api/chats/{chats[0]['id']}").json()["steps"] if chats else []
            if steps:
                return chats[0]["id"], steps[-1]["id"], thread, events
            time.sleep(0.01)
        self.fail("The reply never started")

    # The page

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

    def test_other_websites_cannot_use_the_app(self):
        for headers in [{"Host": "example.com"}, {"Origin": "http://example.com"}, {"Origin": "null"},
                        {"Origin": "http://127.0.0.1:9999"}]:
            with self.subTest(headers):
                for response in [self.client.get("/api/chats", headers=headers),
                                 self.client.post("/api/chat", json={"message": "Hello"}, headers=headers)]:
                    self.assertEqual(403, response.status_code)
        self.assertEqual([], self.fake.requests)
        self.assertEqual(200, self.client.get("/api/chats", headers={"Origin": "http://127.0.0.1:8080"}).status_code)

    # Chat

    def test_reply_arrives_in_pieces_and_is_saved(self):
        events = self.ask("What is a flange?")
        self.assertEqual(["start", "text", "text", "end"], [e["type"] for e in events])
        step = events[-1]["step"]
        self.assertEqual(("done", "Test reply."), (step["state"], step["result"]))
        self.assertEqual(("Qwen3.5-9B", "qwen3.5:9b", "digest-9b", "Ollama 0.0-fake"),
                         tuple(step[k] for k in ["model_name", "model_id", "model_digest", "runtime_version"]))
        self.assertTrue(events[0]["step"]["model_reason"])
        self.assertEqual(2, step["details"]["stats"]["eval_count"])
        saved = self.client.get(f"/api/chats/{events[0]['chat_id']}").json()
        self.assertEqual("What is a flange?", saved["title"])
        self.assertEqual(saved["title"], events[0]["title"])
        self.assertEqual([step], saved["steps"])

    def test_next_message_sees_the_earlier_ones(self):
        chat_id = self.ask("First")[0]["chat_id"]
        self.ask("Second", chat_id=chat_id)
        sent = self.fake.asked("/api/chat")[1]["messages"]
        self.assertEqual(["system", "user", "assistant", "user"], [m["role"] for m in sent])
        self.assertEqual(["First", "Test reply.", "Second"], [m["content"] for m in sent[1:]])
        self.assertEqual(2, len(self.client.get(f"/api/chats/{chat_id}").json()["steps"]))

    def test_old_messages_that_do_not_fit_are_counted(self):
        steps = [{"state": "done", "input": str(n), "result": "x" * 7000} for n in range(4)]
        steps.append({"state": "failed", "input": "broken", "result": ""})
        talk = chat_module.history(steps, "New")
        self.assertEqual(["2", "3", "New"], [m["content"] for m in talk["messages"] if m["role"] == "user"])
        self.assertEqual(2, talk["left_out"])

    def test_missing_model_gives_an_error_and_no_answer(self):
        self.fake.models = []
        response = self.client.post("/api/chat", json={"message": "Hello"})
        self.assertEqual(503, response.status_code)
        self.assertEqual(["detail"], list(response.json()))
        self.assertIn("Qwen3.5-9B (qwen3.5:9b)", response.json()["detail"])
        self.assertIn("not installed", response.json()["detail"])
        self.assertEqual([], self.client.get("/api/chats").json()["chats"])
        self.assertEqual([], self.fake.asked("/api/chat"))

    def test_model_server_that_is_off_gives_an_error_and_no_answer(self):
        self.fake.close()
        response = self.client.post("/api/chat", json={"message": "Hello"})
        self.assertEqual(503, response.status_code)
        self.assertIn("not running", response.json()["detail"])
        chat = self.client.get("/api/status").json()["features"][0]
        self.assertEqual(("chat", False), (chat["id"], chat["available"]))
        self.assertIn("not running", self.client.get("/api/models").json()["problem"])

    def test_failed_reply_is_marked_and_the_next_one_works(self):
        first, good = self.fake.reply[0], self.fake.reply
        for reply, words in [([first, {"error": "out of memory"}], "out of memory"), ([first], "before finishing"),
                             ([good[-1]], "without writing an answer")]:
            self.fake.reply = reply
            with self.subTest(words):
                step = self.ask()[-1]["step"]
                self.assertEqual("failed", step["state"])
                self.assertIn(words, step["error"])
        self.fake.reply = good
        self.assertEqual("done", self.ask()[-1]["step"]["state"])

    def test_reply_that_hit_the_length_limit_says_so(self):
        self.fake.reply[-1]["done_reason"] = "length"
        self.assertIs(True, self.ask()[-1]["step"]["details"]["cut_off"])

    def test_stop_keeps_what_was_written(self):
        chat_id, step_id, thread, events = self.in_background("Write a lot")
        busy = self.client.post("/api/chat", json={"message": "Me too"})
        self.assertEqual(409, busy.status_code)
        self.assertEqual(409, self.client.delete(f"/api/chats/{chat_id}").status_code)
        self.assertEqual({"stopped": False}, self.client.post(f"/api/replies/{step_id + 1}/stop").json())
        self.assertEqual({"stopped": True}, self.client.post(f"/api/replies/{step_id}/stop").json())
        thread.join(5)
        step = events[-1]["step"]
        self.assertEqual("stopped", step["state"])
        self.assertTrue(step["result"].startswith("Test ") or step["result"] == "")
        self.assertTrue(self.fake.hung_up.wait(2))
        self.assertEqual({"stopped": False}, self.client.post(f"/api/replies/{step_id}/stop").json())
        self.assertEqual(200, self.client.delete(f"/api/chats/{chat_id}").status_code)

    def test_chat_cannot_be_deleted_while_its_reply_is_about_to_begin(self):
        chat_id = self.ask()[0]["chat_id"]
        asked, go_on = threading.Event(), threading.Event()
        installed = chat_module.OllamaClient.installed

        def slow(client):
            asked.set()
            go_on.wait(5)
            return installed(client)

        with mock.patch.object(chat_module.OllamaClient, "installed", slow):
            events, deleted = [], []
            sender = threading.Thread(target=lambda: events.extend(self.ask("Next", chat_id=chat_id)))
            sender.start()
            self.assertTrue(asked.wait(5))
            deleter = threading.Thread(target=lambda: deleted.append(self.client.delete(f"/api/chats/{chat_id}")))
            deleter.start()
            deleter.join(0.2)
            self.assertEqual([], deleted)
            go_on.set()
            sender.join(5)
            deleter.join(5)
        self.assertEqual("done", events[-1]["step"]["state"])
        self.assertIn(deleted[0].status_code, [200, 409])

    def test_a_person_can_choose_the_model(self):
        step = self.ask(model="main_backup")[-1]["step"]
        self.assertEqual(("gemma4:12b", "You chose this model."), (step["model_id"], step["model_reason"]))
        self.assertEqual(503, self.client.post("/api/chat", json={"message": "Hi", "model": "scan_reader"}).status_code)

    def test_one_model_is_in_memory_at_a_time(self):
        self.fake.loaded = ["gemma4:12b"]
        self.ask()
        self.assertEqual([], self.fake.loaded)

    def test_bad_requests_are_refused(self):
        for body in [{"message": ""}, {"message": "   "}, {"message": "x" * 12001}, {}]:
            self.assertEqual(422, self.client.post("/api/chat", json=body).status_code)
        for response in [self.client.post("/api/chat", json={"message": "Hi", "chat_id": "gone"}),
                         self.client.get("/api/chats/gone"), self.client.delete("/api/chats/gone")]:
            self.assertEqual(404, response.status_code)
        self.assertEqual([], self.fake.asked("/api/chat"))

    # What is not built

    def test_status_says_only_chat_works(self):
        features = self.client.get("/api/status").json()["features"]
        self.assertEqual(["chat", "files", "inspection", "documents", "code", "network"], [f["id"] for f in features])
        self.assertEqual(["chat"], [f["id"] for f in features if f["available"]])

    def test_upload_refuses(self):
        response = self.client.post("/api/upload", json={})
        self.assertEqual(503, response.status_code)
        self.assertIn("not available yet", response.json()["detail"])

    def test_code_cannot_be_run(self):
        with self.assertRaises(sandbox.SandboxNotAvailable):
            sandbox.execute("print('hello')")

    def test_models_show_whether_they_are_installed(self):
        models = {m["role"]: m for m in self.client.get("/api/models").json()["models"]}
        self.assertEqual(5, len(models))
        self.assertEqual((True, "digest-9b"), (models["main"]["installed"], models["main"]["installed_version"]))
        self.assertEqual((False, None), (models["search"]["installed"], models["search"]["installed_version"]))
        for model in models.values():
            self.assertTrue(model["licence"], model["name"])
            self.assertEqual(bool(model["tested"]), bool(model["scores"]), model["name"])

    def test_the_app_connects_only_to_the_model_server(self):
        calls = []
        sys.addaudithook(lambda event, args: calls.append(args[1] if event == "socket.connect" else args[:2])
                         if event in ("socket.connect", "socket.getaddrinfo") else None)
        paths = [route.path for route in self.app.routes if "{" not in route.path]
        self.assertIn("/api/models", paths)
        calls.clear()
        self.ask()
        for path in paths + ["/missing", "/docs", "/static/missing.js"]:
            self.client.get(path)
            self.client.post(path, json={"prompt": "hello"})
        places = {tuple(call[:2]) for call in calls}
        self.assertEqual({("127.0.0.1", self.fake.port)}, places)


if __name__ == "__main__":
    unittest.main()
