"""The model connection stays on this computer and turns every failure into a clear error."""

import os
import threading
import unittest
from unittest import mock

from server import ollama
from server.ollama import OllamaClient, OllamaError
from tests.fake_ollama import FakeOllama

ASK = [{"role": "user", "content": "Hello"}]


class OllamaTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.client = OllamaClient(self.fake.url)

    def test_only_this_computer_is_accepted(self):
        for url in ["http://example.com:11434", "http://192.168.1.5:11434", "https://127.0.0.1:11434",
                    "http://127.0.0.1.example.com:11434", "http://127.0.0.1:11434@example.com", "http://127.0.0.1",
                    "http://0.0.0.0:11434", "http://127.0.0.1:0", "http://127.0.0.1:99999", "127.0.0.1:11434"]:
            with self.subTest(url), self.assertRaises(ValueError):
                OllamaClient(url)
        self.assertEqual(11434, OllamaClient().port)

    def test_proxy_settings_are_ignored(self):
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1"}):
            self.assertEqual("0.0-fake", self.client.version())

    def test_whole_reply(self):
        reply = self.client.chat_once("qwen3.5:9b", ASK, options={"seed": 1}, format={"type": "object"})
        self.assertEqual("Test reply.", reply["text"])
        self.assertEqual("stop", reply["done_reason"])
        self.assertEqual(2, reply["stats"]["eval_count"])
        sent = self.fake.asked("/api/chat")[0]
        self.assertEqual({"seed": 1}, sent["options"])
        self.assertEqual({"type": "object"}, sent["format"])
        self.assertIs(False, sent["think"])
        # Text that does not fit must be reported, not dropped.
        self.assertIs(False, sent["truncate"])
        self.assertIs(False, sent["shift"])

    def test_thinking_is_kept_apart_from_the_answer(self):
        self.fake.reply.insert(0, {"message": {"thinking": "Hmm."}})
        reply = self.client.chat_once("qwen3.5:9b", ASK, think=True)
        self.assertEqual(("Hmm.", "Test reply."), (reply["thinking"], reply["text"]))

    def test_every_failure_is_a_clear_error(self):
        first = self.fake.reply[0]
        cases = {"error part way": ([first, {"error": "out of memory"}], 200, "out of memory"),
                 "cut short": ([first], 200, "before finishing"),
                 "not JSON": ([b"<html>\n"], 200, "cannot be read"),
                 "ended badly": ([first, {"done": True, "done_reason": "error"}], 200, "before finishing"),
                 "not really done": ([first, {"done": "false"}], 200, "before finishing"),
                 "another model": ([{**first, "model": "gemma4:12b"}], 200, "different model answered: gemma4:12b"),
                 "refused": ([], 500, "the model broke")}
        for name, (reply, status, words) in cases.items():
            self.fake.reply, self.fake.status = reply, status
            with self.subTest(name), self.assertRaisesRegex(OllamaError, words):
                self.client.chat_once("qwen3.5:9b", ASK)

    def test_server_that_is_not_running(self):
        self.fake.close()
        for call in [self.client.version, self.client.installed, lambda: self.client.chat_once("x", ASK)]:
            with self.assertRaisesRegex(OllamaError, "not running.*run_ollama.sh"):
                call()

    def test_silent_model_is_given_up_on(self):
        self.fake.pause = 1
        with mock.patch.object(ollama, "REPLY_SECONDS", 0.1), self.assertRaisesRegex(OllamaError, "no reply for"):
            self.client.chat_once("qwen3.5:9b", ASK)

    def test_stop_ends_the_reply_and_tells_the_server(self):
        self.fake.reply = [self.fake.reply[0]] * 500
        self.fake.pause = 0.02
        stream = self.client.chat("qwen3.5:9b", ASK)
        threading.Timer(0.1, stream.stop).start()
        self.assertLess(len(list(stream)), 100)
        self.assertTrue(stream.stopped)
        self.assertTrue(self.fake.hung_up.wait(2))

    def test_stop_works_while_the_model_is_silent_or_not_started(self):
        self.fake.pause = 2
        stream = self.client.chat("qwen3.5:9b", ASK)
        threading.Timer(0.1, stream.stop).start()
        self.assertEqual([{"text": "Test "}], list(stream))
        early = self.client.chat("qwen3.5:9b", ASK)
        early.stop()
        self.assertEqual([], list(early))

    def test_models_that_run_elsewhere_are_not_offered(self):
        self.fake.models.append({"name": "big:cloud", "digest": "d", "remote_host": "https://example.com"})
        self.assertNotIn("big:cloud", self.client.installed())

    def test_other_models_leave_memory_first(self):
        self.fake.loaded = ["gemma4:12b", "qwen3.5:9b"]
        self.client.unload_others("qwen3.5:9b")
        self.assertEqual(["qwen3.5:9b"], self.client.loaded())

    def test_model_that_stays_in_memory_is_an_error(self):
        self.fake.loaded = ["gemma4:12b"]
        with mock.patch.object(self.client, "unload"), mock.patch.object(ollama, "UNLOAD_SECONDS", 0), \
                self.assertRaisesRegex(OllamaError, "gemma4:12b did not leave memory"):
            self.client.unload_others("qwen3.5:9b")


if __name__ == "__main__":
    unittest.main()
