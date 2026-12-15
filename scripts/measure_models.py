#!/usr/bin/env python3
"""Measures each installed model on this Mac: load time, speed and peak memory.

Run it from the repository root with other apps closed and no downloads running:

    caffeinate -dimsu python3 -m scripts.measure_models

caffeinate keeps the Mac awake. If it sleeps anyway, the script stops, because the
figures would be wrong. Low Power Mode slows the models, so the report records it.

One model is loaded at a time. The results go to evals/measurements.json. The
text the models write is thrown away. Memory is read three ways, because no
single figure is right for every model format:

- footprint: what macOS charges to the model's process, graphics memory included
- resident: what the process holds in memory, model files read from disk included
- system: how far the Mac's available memory fell

Needs psutil and macOS.
"""

import argparse
import ctypes
import json
import platform
import statistics
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil

from server.chat import CONTEXT_TOKENS
from server.ollama import OllamaClient
from server.router import list_models

OUT = Path(__file__).resolve().parent.parent / "evals" / "measurements.json"
GB = 1e9
WRITE = "Explain in plain words how a bicycle pump works, step by step. Write at least 300 words."
REPEATS = 3


def footprint(pid):
    """The process's memory footprint now and at its highest, from macOS itself."""
    info = (ctypes.c_uint64 * 64)()  # rusage_info_v4: a 16-byte id, then 64-bit counters.
    if ctypes.CDLL(None).proc_pid_rusage(pid, 4, info):
        return 0, 0
    return info[2 + 7], info[2 + 28]  # ri_phys_footprint, ri_lifetime_max_phys_footprint


def server_process(port):
    for process in psutil.process_iter(["name"]):
        if "ollama" in (process.info["name"] or ""):
            try:
                if any(c.status == "LISTEN" and c.laddr.port == port for c in process.net_connections("tcp")):
                    return process
            except psutil.Error:
                pass
    raise SystemExit("The model server is not running. Start it with ./scripts/run_ollama.sh")


def low_power_mode():
    settings = subprocess.run(["pmset", "-g"], capture_output=True, text=True, check=True).stdout
    return any(line.split()[:2] == ["lowpowermode", "1"] for line in settings.splitlines())


def slept_for():
    """Seconds the Mac has slept since it started. The monotonic clock stands still in sleep."""
    return time.time() - time.monotonic()


class MemoryWatch(threading.Thread):
    """Notes the highest memory use until it is told to stop."""

    def __init__(self, server):
        super().__init__(daemon=True)
        self.server, self.finished = server, threading.Event()
        self.start_available = psutil.virtual_memory().available
        self.start_swap = psutil.swap_memory().used
        self.seen, self.highest = set(), 0
        self.footprint, self.resident, self.lowest, self.swap = 0, 0, self.start_available, self.start_swap

    def run(self):
        while not self.finished.wait(0.1):
            resident = current = 0
            try:
                for process in self.server.children(recursive=True):
                    resident += process.memory_info().rss
                    now, highest = footprint(process.pid)
                    current += now
                    self.seen.add(process.pid)
                    self.highest = max(self.highest, highest)
            except psutil.Error:
                continue  # The process ended between two looks.
            self.footprint = max(self.footprint, current)
            self.resident = max(self.resident, resident)
            self.lowest = min(self.lowest, psutil.virtual_memory().available)
            self.swap = max(self.swap, psutil.swap_memory().used)

    def result(self):
        self.finished.set()
        self.join()
        if not self.footprint:
            raise SystemExit("The model's memory could not be read, so it cannot be measured.")
        # With one process, macOS's own record of the highest point catches peaks between two looks.
        # With several, their highest points may be at different times, so they are not added up.
        peak = max(self.footprint, self.highest) if len(self.seen) == 1 else self.footprint
        return {"footprint_gb": round(peak / GB, 2),
                "resident_gb": round(self.resident / GB, 2),
                "system_gb": round((self.start_available - self.lowest) / GB, 2),
                "available_before_gb": round(self.start_available / GB, 2),
                "lowest_available_gb": round(self.lowest / GB, 2),
                "swap_added_gb": round((self.swap - self.start_swap) / GB, 2)}


def empty(client, server):
    """Unloads everything and waits until the memory is free again."""
    for model in client.loaded():
        client.unload(model)
    deadline = time.time() + 60
    while (client.loaded() or server.children(recursive=True)) and time.time() < deadline:
        time.sleep(0.5)
    if client.loaded() or server.children(recursive=True):
        raise SystemExit("A model did not leave memory within a minute, so the figures would be wrong.")
    time.sleep(3)


RUN = int(time.time()) % 1_000_000  # Makes the text of every run new.


def long_text(number, words):
    """Invented filler with no repeats, so the server cannot reuse what it read before."""
    number += RUN
    return f"Log {number}. " + " ".join(f"Shelf {number % 1000 * 7 + n} holds {n * 3 + 5} boxes." for n in range(words // 5))


def ask(client, model, text, limit, context):
    started, first, stream = time.time(), None, client.chat(
        model, [{"role": "user", "content": text}],
        options={"num_ctx": context, "num_predict": limit, "temperature": 0, "seed": 42})
    for part in stream:
        if "text" in part:
            first = first or time.time() - started
    s = stream.stats
    if not first or not s.get("eval_duration") or not s.get("prompt_eval_duration") or "load_duration" not in s:
        raise SystemExit(f"{model} wrote nothing or sent no timings, so it cannot be measured.")
    return {"first_word_s": round(first, 2), "load_s": round(s["load_duration"] / 1e9, 2),
            "read_tokens": s["prompt_eval_count"],
            "read_per_s": round(s["prompt_eval_count"] / (s["prompt_eval_duration"] / 1e9), 1),
            "write_tokens": s["eval_count"], "write_per_s": round(s["eval_count"] / (s["eval_duration"] / 1e9), 1)}


def measure_writer(client, server, model, context):
    empty(client, server)
    watch = MemoryWatch(server)
    watch.start()
    first = ask(client, model, WRITE, 256, context)
    again = [ask(client, model, f"{WRITE} Version {n}.", 256, context) for n in range(REPEATS)]
    # Nearly fills the context, which is when memory is at its highest.
    full = ask(client, model, long_text(1, 2400) + " Summarise the log in one sentence.", 128, context)
    if full["read_per_s"] > 5000:
        raise SystemExit(f"{model} reused text it had read before, so it cannot be measured.")
    memory = watch.result()
    empty(client, server)
    reload = ask(client, model, WRITE, 8, context)
    return {"context": context, "first_load_s": first["load_s"], "first_word_after_load_s": first["first_word_s"],
            "reload_s": reload["load_s"], "first_word_when_loaded_s": statistics.median(r["first_word_s"] for r in again),
            "write_per_s": statistics.median(r["write_per_s"] for r in again),
            "long_text": {"read_tokens": full["read_tokens"], "read_per_s": full["read_per_s"],
                          "first_word_s": full["first_word_s"], "write_per_s": full["write_per_s"]},
            "memory": memory}


def measure_search(client, server, model):
    empty(client, server)
    watch = MemoryWatch(server)
    watch.start()
    call = lambda texts: client.request("POST", "/api/embed", {"model": model, "input": texts}, timeout=300)
    first = call(["Warm up."])
    runs = []
    for n in range(REPEATS):
        started = time.time()
        reply = call([long_text(n * 20 + k, 200) for k in range(16)])
        if len(reply["embeddings"]) != 16:
            raise SystemExit(f"{model} did not answer for every passage, so it cannot be measured.")
        runs.append((16 / (time.time() - started), reply["prompt_eval_count"]))
    memory = watch.result()
    return {"first_load_s": round(first["load_duration"] / 1e9, 2), "numbers_per_text": len(first["embeddings"][0]),
            "passages_per_s": round(statistics.median(r[0] for r in runs), 1), "tokens_per_passage": runs[0][1] // 16,
            "memory": memory}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--context", type=int, default=CONTEXT_TOKENS)
    parser.add_argument("--only", help="one role from the model list")
    args = parser.parse_args()
    client = OllamaClient()
    server = server_process(client.port)
    installed = client.installed()
    report = json.loads(OUT.read_text()) if args.only and OUT.exists() else {"models": {}}
    about = {"ollama": client.version(), "computer": f"{platform.machine()}, "
             f"{round(psutil.virtual_memory().total / 2**30)} GB, macOS {platform.mac_ver()[0]}", "low_power_mode": low_power_mode()}
    for model in list_models():
        if args.only and model["role"] != args.only:
            continue
        if model["id"] not in installed:
            print(f"{model['id']}: not installed, skipped")
            continue
        print(f"{model['id']}: measuring", flush=True)
        asleep = slept_for()
        result = (measure_search(client, server, model["id"]) if model["role"] == "search"
                  else measure_writer(client, server, model["id"], args.context))
        if abs(slept_for() - asleep) > 2:
            raise SystemExit("The Mac slept during the measurement, so the figures would be wrong. Nothing was saved.")
        report["models"][model["id"]] = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), **about,
                                         "digest": installed[model["id"]]["digest"],
                                         "disk_gb": round(installed[model["id"]]["size"] / GB, 2), **result}
        OUT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(result, indent=2), flush=True)
    empty(client, server)


if __name__ == "__main__":
    main()
