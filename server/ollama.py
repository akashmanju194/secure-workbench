"""Connection to the Ollama model server on this computer.

It can only reach 127.0.0.1. It never downloads a model, and it never makes up
an answer: anything that goes wrong is raised as an OllamaError whose message
can be shown to a person.
"""

import http.client
import json
import re
import socket
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

DEFAULT_URL = "http://127.0.0.1:11434"
CONNECT_SECONDS = 5
REPLY_SECONDS = 300  # Longest wait for the next piece of a reply, including loading the model.
UNLOAD_SECONDS = 30  # Longest wait for a model to leave memory.
COUNTERS = ["total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration",
            "eval_count", "eval_duration"]

NOT_RUNNING = "The model server is not running on this computer. Start it with ./scripts/run_ollama.sh, then try again."


class OllamaError(Exception):
    """Something went wrong. The message is fit to show to a person."""


class ChatStream:
    """One reply, read piece by piece. stop() ends it from any thread."""

    def __init__(self, client: "OllamaClient", body: Dict[str, Any]):
        self._client = client
        self._body = body
        self._lock = threading.Lock()
        self._socket: Optional[socket.socket] = None
        self.stopped = False
        self.done_reason = ""
        self.stats: Dict[str, int] = {}

    def stop(self) -> None:
        # Closing the connection is how Ollama is told to stop working.
        with self._lock:
            self.stopped = True
            if self._socket:
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # Already closed.

    def __iter__(self) -> Iterator[Dict[str, str]]:
        """Yields {"text": ...} or {"thinking": ...}. Ends early, without an error, after stop()."""
        connection = self._client._connect()
        try:
            with self._lock:
                if self.stopped:
                    return
                self._socket = connection.sock
            connection.sock.settimeout(REPLY_SECONDS)
            response = self._client._send(connection, "POST", "/api/chat", self._body)
            for line in response:
                part = _json(line)
                if part.get("model", self._body["model"]) != self._body["model"]:
                    raise OllamaError(f"A different model answered: {part['model']}.")
                if part.get("error"):
                    raise OllamaError(f"The model failed: {part['error']}")
                message = part.get("message") or {}
                for key, name in [("thinking", "thinking"), ("content", "text")]:
                    if message.get(key):
                        yield {name: message[key]}
                if part.get("done") is True:
                    self.done_reason = part.get("done_reason")
                    if self.done_reason not in ("stop", "length"):
                        raise OllamaError("The model stopped before finishing its reply.")
                    self.stats = {key: part[key] for key in COUNTERS if key in part}
                    return
            if not self.stopped:
                raise OllamaError("The model stopped before finishing its reply.")
        except TimeoutError:
            if not self.stopped:
                raise OllamaError(f"The model gave no reply for {REPLY_SECONDS} seconds.") from None
        except (OSError, http.client.HTTPException):
            if not self.stopped:
                raise OllamaError("The connection to the model server was lost before the reply finished.") from None
        except OllamaError:
            if not self.stopped:
                raise
        finally:
            with self._lock:
                self._socket = None
            connection.close()


class OllamaClient:
    def __init__(self, base_url: Optional[str] = None):
        match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/?", base_url or DEFAULT_URL)
        if not match or not 0 < int(match.group(1)) < 65536:
            raise ValueError(f"The model server must be on this computer (http://127.0.0.1:port), got {base_url!r}")
        self.port = int(match.group(1))

    def version(self) -> str:
        return self.request("GET", "/api/version")["version"]

    def installed(self) -> Dict[str, Dict[str, Any]]:
        """Every model on this computer, by id. Models that run elsewhere are left out."""
        models = self.request("GET", "/api/tags")["models"]
        return {m["name"]: m for m in models if not m.get("remote_host") and not m.get("remote_model")}

    def loaded(self) -> List[str]:
        """The models held in memory now."""
        return [m["name"] for m in self.request("GET", "/api/ps")["models"]]

    def unload(self, model: str) -> None:
        self.request("POST", "/api/generate", {"model": model, "keep_alive": 0})

    def unload_others(self, model: str) -> None:
        """Keeps one model in memory at a time, whatever the server's own settings are."""
        for other in self.loaded():
            if other != model:
                self.unload(other)
        deadline = time.monotonic() + UNLOAD_SECONDS
        while left := [other for other in self.loaded() if other != model]:
            if time.monotonic() > deadline:
                raise OllamaError(f"{left[0]} did not leave memory, so there is no room for another model.")
            time.sleep(0.2)

    def chat(self, model: str, messages: List[Dict[str, str]], *, think: bool = False,
             options: Optional[Dict[str, Any]] = None, format: Optional[Dict[str, Any]] = None) -> ChatStream:
        # truncate and shift are off so that Ollama reports text that does not fit, instead of quietly dropping it.
        body = {"model": model, "messages": messages, "stream": True, "think": think,
                "options": options or {}, "truncate": False, "shift": False}
        if format is not None:
            body["format"] = format
        return ChatStream(self, body)

    def chat_once(self, model: str, messages: List[Dict[str, str]], *, think: bool = False,
                  options: Optional[Dict[str, Any]] = None, format: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """The whole reply at once, for tests and measurements."""
        stream = self.chat(model, messages, think=think, options=options, format=format)
        parts = list(stream)
        return {"text": "".join(p.get("text", "") for p in parts),
                "thinking": "".join(p.get("thinking", "") for p in parts),
                "stats": stream.stats, "done_reason": stream.done_reason}

    def embed(self, model: str, texts: List[str], timeout: float = 120) -> List[List[float]]:
        """One list of numbers for each text, in the same order. Text that does not fit is reported, never cut."""
        reply = self.request("POST", "/api/embed", {"model": model, "input": texts, "truncate": False}, timeout=timeout)
        if reply.get("model", model) != model:
            raise OllamaError(f"A different model answered: {reply['model']}.")
        vectors = reply.get("embeddings")
        if (not isinstance(vectors, list) or len(vectors) != len(texts)
                or not all(isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v) for v in vectors)
                or len({len(v) for v in vectors}) > 1):
            raise OllamaError("The search model sent a reply that cannot be read.")
        return vectors

    def request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                timeout: float = 30) -> Dict[str, Any]:
        connection = self._connect()
        connection.sock.settimeout(timeout)
        try:
            # With "stream" off, the answer is a single JSON object.
            return _json(self._send(connection, method, path, {**body, "stream": False} if body else None).read())
        except TimeoutError:
            raise OllamaError("The model server did not answer in time.") from None
        except (OSError, http.client.HTTPException):
            raise OllamaError("The connection to the model server was lost.") from None
        finally:
            connection.close()

    def _connect(self) -> http.client.HTTPConnection:
        # http.client ignores proxy settings, so nothing can route this elsewhere.
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=CONNECT_SECONDS)
        try:
            connection.connect()
        except OSError:
            raise OllamaError(NOT_RUNNING) from None
        return connection

    def _send(self, connection, method, path, body) -> http.client.HTTPResponse:
        data = json.dumps(body).encode() if body is not None else None
        connection.request(method, path, data, {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            try:
                detail = json.loads(response.read())["error"]
            except (ValueError, KeyError, TypeError):
                detail = f"status {response.status}"
            raise OllamaError(f"The model server reported a problem: {detail}")
        return response


def _json(data: bytes) -> Dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise OllamaError("The model server sent a reply that cannot be read.")
    return value
