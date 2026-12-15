"""Chat with a local model. Each message and its reply is one step in the job record."""

import queue
import threading
from typing import Any, Dict, Iterator, List, Optional

from server.jobs import JobRecord
from server.ollama import OllamaClient, OllamaError
from server.router import choose

CONTEXT_TOKENS = 8192  # Text the model can hold at once, question and reply together.
REPLY_TOKENS = 2048    # Longest reply.
# Room for old messages, in characters. Three characters a token is a cautious guess for English.
HISTORY_CHARACTERS = (CONTEXT_TOKENS - REPLY_TOKENS) * 3
OPTIONS = {"num_ctx": CONTEXT_TOKENS, "num_predict": REPLY_TOKENS, "temperature": 0.3}

INSTRUCTIONS = (
    "You are the assistant in Secure Workbench, a private app that runs on one computer with no internet access. "
    "You can only read and write text in this chat. You cannot open files, search, run code or contact anyone, so "
    "never say that you did. Answer in short, plain paragraphs. Put code in fenced blocks. Do not use tables or "
    "LaTeX. If you do not know something or a fact is missing, say so. Never invent facts, names, numbers or sources."
)


class Busy(Exception):
    """A reply is already being written."""


def history(steps: List[Dict[str, Any]], message: str) -> Dict[str, Any]:
    """The newest earlier messages that fit, and how many were left out."""
    past = [s for s in steps if s["state"] in ("done", "stopped") and s["result"]]
    room = HISTORY_CHARACTERS - len(INSTRUCTIONS) - len(message)
    kept = []
    for step in reversed(past):
        room -= len(step["input"]) + len(step["result"])
        if room < 0:
            break
        kept.insert(0, step)
    messages = [{"role": "system", "content": INSTRUCTIONS}]
    for step in kept:
        messages += [{"role": "user", "content": step["input"]}, {"role": "assistant", "content": step["result"]}]
    return {"messages": messages + [{"role": "user", "content": message}], "left_out": len(past) - len(kept)}


class Chat:
    """Writes one reply at a time, because only one large model fits in memory."""

    def __init__(self, client: OllamaClient, record: JobRecord, models: List[Dict[str, Any]]):
        self.client, self.record, self.models = client, record, models
        self._lock = threading.Lock()
        self._active: Optional[Dict[str, Any]] = None

    def start(self, message: str, chat_id: Optional[str] = None, wanted: Optional[str] = None) -> "queue.Queue":
        """Begins a reply and returns a queue of events. The last event has type "end".

        Raises before anything is saved if no reply can begin.
        """
        with self._lock:
            if self._active:
                raise Busy("The app is still writing another reply. Wait for it to finish, or stop it.")
            if chat_id:
                chat = self.record.job(chat_id)
                title, earlier = chat["title"], chat["steps"]
            else:
                title, earlier = " ".join(message.split()), []
                title = title if len(title) <= 60 else title[:57] + "..."
            choice = choose("chat", self.models, self.client.installed(), wanted)
            model = {"name": choice["model"]["name"], "id": choice["model"]["id"], "digest": choice["digest"],
                     "reason": choice["reason"], "runtime_version": f"Ollama {self.client.version()}"}
            talk = history(earlier, message)
            if not chat_id:
                chat_id = self.record.add_job("chat", title)
            step_id = self.record.start_step(chat_id, "reply", input=message, model=model,
                                             details={"options": OPTIONS, "left_out": talk["left_out"]})
            stream = self.client.chat(model["id"], talk["messages"], options=OPTIONS)
            events: "queue.Queue" = queue.Queue()
            self._active = {"chat_id": chat_id, "step_id": step_id, "stream": stream}
        events.put({"type": "start", "chat_id": chat_id, "title": title, "step": self._step(chat_id, step_id)})
        threading.Thread(target=self._write, args=(chat_id, step_id, model["id"], stream, events), daemon=True).start()
        return events

    def stop(self, step_id: int) -> bool:
        """Stops a reply. False if it had already finished."""
        with self._lock:
            if not self._active or self._active["step_id"] != step_id:
                return False
            self._active["stream"].stop()
            return True

    def delete(self, chat_id: str) -> None:
        """Deletes a chat, but never while its reply is being written or about to begin."""
        with self._lock:
            if self._active and self._active["chat_id"] == chat_id:
                raise Busy("Stop the reply before deleting this chat.")
            self.record.delete_job(chat_id)

    def _step(self, chat_id: str, step_id: int) -> Dict[str, Any]:
        return next(s for s in self.record.job(chat_id)["steps"] if s["id"] == step_id)

    def _write(self, chat_id, step_id, model_id, stream, events) -> None:
        text, state, error = "", "failed", None
        try:
            self.client.unload_others(model_id)
            for part in stream:
                if "text" in part:
                    text += part["text"]
                    events.put({"type": "text", "text": part["text"]})
            if stream.stopped:
                state = "stopped"
            elif not text.strip():
                error = "The model finished without writing an answer."
            else:
                state = "done"
        except OllamaError as problem:
            error = str(problem)
        except Exception:
            error = "The app had an unexpected problem while writing this reply."
            raise
        finally:
            try:
                self.record.end_step(step_id, state, result=text, error=error, details={
                    "stats": stream.stats, "cut_off": stream.done_reason == "length"})
                end = self._step(chat_id, step_id)
            except Exception:
                end = {"id": step_id, "state": "failed", "result": text, "error": "This reply could not be saved."}
                raise
            finally:
                # Another reply may begin only after this one is saved, and before the page hears that it ended.
                with self._lock:
                    self._active = None
                events.put({"type": "end", "step": end})


def read_events(events: "queue.Queue") -> Iterator[Dict[str, Any]]:
    """Every event of one reply, until it ends."""
    while True:
        event = events.get()
        yield event
        if event["type"] == "end":
            return
