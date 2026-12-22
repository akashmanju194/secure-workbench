"""The code runner. It runs Python that the app hands it, one piece at a time.

The launcher starts it inside its own sandbox, tighter than the app's: no network at
all, not even this computer, and it may write only to workspace/runs/. Every program
it starts inherits those rules. It uses only Python's standard library and is started
as `python -I -S - <runs folder>` with this file on standard input, so it reads nothing
from the project.

How the app talks to it, through files only:
  runs/<id>/request.json  {"code": ..., "stdin": ..., "seconds": ...}, written by the app
  runs/<id>/result.json   {"status": ..., "output": ..., "returncode": ...}, written here
  runs/heartbeat          rewritten every second while the runner is alive
"""

import json
import os
import signal
import subprocess
import sys
import time

MAX_SECONDS = 30
MAX_OUTPUT = 64 * 1024
MAX_CODE = 256 * 1024
FILE_LIMIT = 1024 * 1024
BEAT_SECONDS = 1.0

# Runs first in every child: limits it can only lower, then an empty environment.
BOOT = """
import os, resource, sys
os.environ.clear()
for which, value in [(resource.RLIMIT_FSIZE, {file_limit}), (resource.RLIMIT_CORE, 0), (resource.RLIMIT_NOFILE, 64),
                     (resource.RLIMIT_CPU, {cpu})]:
    resource.setrlimit(which, (value, value))
del os, resource, sys, which, value
"""


def _write(path, data):
    """Whole file or nothing: written beside, then renamed."""
    temporary = f"{path}.{os.getpid()}.part"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(temporary, path)


def run_one(folder):
    """Runs the request in this folder and writes its result. Never raises."""
    try:
        with open(os.path.join(folder, "request.json"), encoding="utf-8") as f:
            request = json.loads(f.read(MAX_CODE + 4096))
        code, stdin = str(request["code"]), str(request.get("stdin", ""))
        seconds = max(1, min(MAX_SECONDS, int(request.get("seconds", 5))))
        if len(code) > MAX_CODE:
            raise ValueError("the code is too long")
    except (OSError, ValueError, KeyError, TypeError) as problem:
        _write(os.path.join(folder, "result.json"), {"status": "refused", "output": f"Bad request: {problem}", "returncode": None})
        return
    work = os.path.join(folder, "work")
    os.makedirs(work, exist_ok=True)
    boot = BOOT.format(file_limit=FILE_LIMIT, cpu=seconds)
    log_path = os.path.join(folder, "output.log")
    status = "finished"
    with open(log_path, "w+b") as log:
        child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", boot + code], cwd=work, env={},
                                 stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            child.communicate(stdin.encode(), timeout=seconds)
        except subprocess.TimeoutExpired:
            status = "stopped: took longer than {} seconds".format(seconds)
        finally:
            for target in (lambda: os.killpg(child.pid, signal.SIGKILL), child.kill):
                try:
                    target()
                except OSError:
                    pass
            child.wait()
        log.seek(0)
        output = log.read(MAX_OUTPUT + 1).decode("utf-8", errors="replace")
    if len(output) > MAX_OUTPUT:
        output, status = output[:MAX_OUTPUT], status if status != "finished" else "stopped: too much output"
    _write(os.path.join(folder, "result.json"), {"status": status, "output": output, "returncode": child.returncode})


def serve(runs):
    os.makedirs(runs, exist_ok=True)
    beat = os.path.join(runs, "heartbeat")
    last = 0.0
    while True:
        now = time.time()
        if now - last >= BEAT_SECONDS:
            _write(beat, {"pid": os.getpid(), "time": now})
            last = now
        for name in sorted(os.listdir(runs)):
            folder = os.path.join(runs, name)
            if (os.path.isdir(folder) and not os.path.islink(folder)
                    and os.path.exists(os.path.join(folder, "request.json"))
                    and not os.path.exists(os.path.join(folder, "result.json"))):
                run_one(folder)
        time.sleep(0.05)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -I -S - <runs folder>, with this file on standard input", file=sys.stderr)
        sys.exit(2)
    serve(sys.argv[1])
