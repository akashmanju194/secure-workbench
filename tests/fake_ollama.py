"""A stand-in for the Ollama server, so the tests need no model. Used by tests only."""

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer

# Tests start the app outside the sandbox, and say so. See create_app.
UNSANDBOXED = "an automated test, with a stand-in model server"

INSTALLED = {"qwen3.5:9b": "digest-9b", "gemma4:12b": "digest-12b", "qwen3.5:4b": "digest-4b",
             "glm-ocr:q8_0": "digest-ocr"}


SEARCH_MODEL = {"name": "qwen3-embedding:0.6b", "digest": "digest-embedding", "size": 1}


def stand_in_numbers(texts):
    """Not a real embedding: each word adds one to a slot chosen by its hash. Texts that share words come out close."""
    vectors = []
    for text in texts:
        vector = [0.0] * 64
        for word in re.findall(r"[a-z0-9]+", text.lower().split("query: ")[-1]):
            vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 64] += 1.0
        vectors.append(vector if any(vector) else [1.0] + [0.0] * 63)
    return vectors


class FakeOllama:
    """Set the attributes to choose what it does. requests holds what it was asked."""

    def __init__(self):
        self.models = [{"name": name, "digest": digest, "size": 1} for name, digest in INSTALLED.items()]
        self.loaded = []
        self.reply = [{"message": {"content": "Test "}}, {"message": {"content": "reply."}},
                      {"done": True, "done_reason": "stop", "eval_count": 2, "eval_duration": 10**9,
                       "total_duration": 2 * 10**9}]
        self.answer = None      # A function from the request to the whole reply, used in place of reply.
        self.status = 200
        self.pause = 0.0        # Seconds between pieces of a reply.
        self.hung_up = threading.Event()  # Set when the app closes the connection early.
        self.embedder = stand_in_numbers  # From a list of texts to one list of numbers each, for /api/embed.
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, value, status=200):
                data = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.requests.append((self.path, None))
                self.send({"/api/version": {"version": "0.0-fake"}, "/api/tags": {"models": fake.models},
                           "/api/ps": {"models": [{"name": name} for name in fake.loaded]}}[self.path])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append((self.path, body))
                if self.path == "/api/embed":
                    if fake.status != 200:
                        return self.send({"error": "the model broke"}, fake.status)
                    fake.loaded = [body["model"]]
                    return self.send({"model": body["model"], "embeddings": fake.embedder(body["input"])})
                if self.path == "/api/generate":
                    fake.loaded = [name for name in fake.loaded if name != body["model"]]
                    return self.send({"done": True})
                if fake.status != 200:
                    return self.send({"error": "the model broke"}, fake.status)
                self.send_response(200)
                self.end_headers()
                try:
                    reply = fake.reply
                    if fake.answer:
                        fake.loaded = [body["model"]]
                        reply = [{"message": {"content": fake.answer(body)}}, {"done": True, "done_reason": "stop"}]
                    for part in reply:
                        self.wfile.write(part if isinstance(part, bytes) else json.dumps(part).encode() + b"\n")
                        self.wfile.flush()
                        time.sleep(fake.pause)
                except OSError:
                    fake.hung_up.set()

        self.server = ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def asked(self, path):
        return [body for name, body in self.requests if name == path]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
