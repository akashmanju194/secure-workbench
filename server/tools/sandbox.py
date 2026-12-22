"""Runs Python code in the code runner, which macOS keeps in a tighter sandbox than the app.

The runner has no network at all and can write only to workspace/runs/ (see server/runner.py).
If it is not running, nothing runs: SandboxNotAvailable is raised with a reason fit to show.
No step of the app uses this yet. The in-app sandbox test and the proof script do.
"""

import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from server import confinement

RUNS = confinement.ROOT / "workspace" / "runs"
STALE_SECONDS = 5
MAX_RESULT = 256 * 1024


class SandboxNotAvailable(RuntimeError):
    """Raised for every attempt to run code while the code runner is not running."""


def runner_state(runs: Path = RUNS) -> Dict[str, Any]:
    """{"on": bool, "pid": ..., "detail": ...}. On only if the runner is alive and macOS says it is sandboxed."""
    try:
        beat = json.loads((runs / "heartbeat").read_text(encoding="utf-8")[:1000])
        pid, when = int(beat["pid"]), float(beat["time"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"on": False, "pid": None, "detail": "The code runner is not running. Start the app with ./run.sh."}
    if time.time() - when > STALE_SECONDS:
        return {"on": False, "pid": pid, "detail": "The code runner has stopped. Start the app again with ./run.sh."}
    if not confinement.is_sandboxed(pid):
        return {"on": False, "pid": pid, "detail": "The code runner is not in the sandbox, so it is not used."}
    return {"on": True, "pid": pid, "detail": "Running in its own sandbox: no network, writes only to workspace/runs/."}


def execute(code: str, stdin: str = "", seconds: int = 5, runs: Path = RUNS) -> Dict[str, Any]:
    """{"status", "output", "returncode"} from the runner. Waits at most seconds plus a little."""
    state = runner_state(runs)
    if not state["on"]:
        raise SandboxNotAvailable(f"Running code is not available: {state['detail']}")
    folder = runs / uuid.uuid4().hex
    folder.mkdir()
    try:
        part = folder / "request.part"
        part.write_text(json.dumps({"code": code, "stdin": stdin, "seconds": seconds}), encoding="utf-8")
        os.replace(part, folder / "request.json")
        result_path = folder / "result.json"
        deadline = time.monotonic() + seconds + STALE_SECONDS
        while time.monotonic() < deadline:
            if result_path.is_file() and not result_path.is_symlink():
                with result_path.open(encoding="utf-8") as f:
                    result = json.loads(f.read(MAX_RESULT))
                return {"status": str(result.get("status")), "output": str(result.get("output", "")),
                        "returncode": result.get("returncode") if isinstance(result.get("returncode"), int) else None}
            time.sleep(0.05)
        raise SandboxNotAvailable("Running code is not available: the code runner did not answer in time.")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
