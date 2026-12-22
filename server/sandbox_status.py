"""What the Sandbox page shows: which parts run in the sandbox, the last proof, and the live test."""

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server import confinement, probes
from server.tools import sandbox

RESULTS = confinement.ROOT / "evals" / "results"
KEEP_CHALLENGES = 20


def _process(name: str, pid: Optional[int], missing: str) -> Dict[str, Any]:
    if not pid:
        return {"name": name, "on": False, "pid": None, "detail": missing}
    if not confinement.process_exists(pid):
        return {"name": name, "on": False, "pid": pid, "detail": f"Process {pid} has stopped."}
    if confinement.is_sandboxed(pid):
        return {"name": name, "on": True, "pid": pid, "detail": f"macOS reports that process {pid} runs in a sandbox."}
    return {"name": name, "on": False, "pid": pid, "detail": f"Process {pid} is NOT in a sandbox."}


def last_proof(results: Path = RESULTS) -> Optional[Dict[str, Any]]:
    """The newest report from scripts/prove_offline, in short."""
    reports = sorted(results.glob("offline-proof-*.json"))
    if not reports:
        return None
    try:
        report = json.loads(reports[-1].read_text(encoding="utf-8"))
        return {"file": f"evals/results/{reports[-1].name}", "when": str(report["when"]), "verdict": str(report["verdict"]),
                "counts": {str(k): int(v) for k, v in report["counts"].items()}, "commit": str(report.get("commit", "")),
                "failures": [str(row["test"]) for section in report["sections"] for row in section["rows"]
                             if row["result"] != "PASS"][:20]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"file": f"evals/results/{reports[-1].name}", "when": None, "verdict": "UNREADABLE", "counts": {},
                "commit": "", "failures": ["The newest report could not be read."]}


def explain_lookups(tries: List[Dict[str, Any]]) -> None:
    """A name that could not be looked up counts as stopped when the sandbox refused that program the lookup service."""
    for who in {row.get("by") for row in tries}:
        mine = [row for row in tries if row.get("by") == who]
        if any(row["name"].startswith("Reach this computer's name lookup service") and row["blocked"] is True for row in mine):
            for row in mine:
                if row["blocked"] is None and row["how"] == "the name could not be looked up":
                    row["blocked"] = True
                    row["how"] = "the name could not be looked up, because the sandbox refused the name lookup service"


class SandboxStatus:
    def __init__(self, workspace: Path, unsandboxed: Optional[str], results: Path = RESULTS,
                 state_dir: Path = confinement.STATE_DIR):
        self.workspace = workspace
        self.state_dir = state_dir
        self.unsandboxed = unsandboxed
        self.results = results
        self.log = workspace / "sandbox" / "blocked.log"
        self.lock = threading.Lock()

    def view(self) -> Dict[str, Any]:
        if self.unsandboxed:
            app = {"name": "App", "on": False, "pid": os.getpid(), "detail": f"Not in the sandbox: {self.unsandboxed}"}
        else:
            app = _process("App", os.getpid(), "")
        state = confinement.launcher_state(self.state_dir)
        ollama = _process("Model server (Ollama)", state.get("ollama"),
                          "Not started by ./run.sh, so the app does not use it.")
        runner = sandbox.runner_state(self.workspace / "runs", state.get("runner"))
        runner = {"name": "Code runner", **runner}
        return {"parts": [app, ollama, runner], "last_proof": last_proof(self.results), "challenges": self.challenges()}

    def challenges(self) -> List[Dict[str, Any]]:
        try:
            lines = self.log.read_text(encoding="utf-8").splitlines()[-KEEP_CHALLENGES:]
        except OSError:
            return []
        found = []
        for line in reversed(lines):
            try:
                found.append(json.loads(line))
            except ValueError:
                continue
        return found

    def challenge(self) -> Dict[str, Any]:
        """The app tries to reach the internet and read private files, now, and records what happened."""
        if self.unsandboxed or not confinement.is_sandboxed():
            raise RuntimeError("The app is not in the sandbox, so this test would really reach the internet. It was not run.")
        with self.lock:
            home = os.path.expanduser("~")
            tries = probes.network() + [probes.attempt("Read the SSH keys folder (~/.ssh)",
                                                         lambda: probes._list(os.path.join(home, ".ssh")))]
            for row in tries:
                row["by"] = "App"
            tries += self._runner_tries()
            explain_lookups(tries)
            entry = {"when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "results": tries, "got_through": [r["name"] for r in tries if r["blocked"] is False]}
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
            return entry

    def _runner_tries(self) -> List[Dict[str, Any]]:
        settings = {"local_port": int(os.environ.get("WORKBENCH_OLLAMA_PORT", confinement.OLLAMA_PORT)), "programs": True,
                    "home": os.path.expanduser("~"),
                    "read_other": [str(confinement.real(self.workspace / "jobs.db"))],
                    "write_outside": [str(confinement.real(self.workspace))]}
        code = probes.__loader__.get_source(probes.__name__) + (
            f"\nprint(json.dumps(run({settings!r})))\n")
        try:
            done = sandbox.execute(code, seconds=20, runs=self.workspace / "runs",
                                   expected=confinement.launcher_state(self.state_dir).get("runner"))
            found = json.loads(done["output"].strip().splitlines()[-1])
            rows = [row for group in ("network", "files", "programs") for row in found[group]]
        except sandbox.SandboxNotAvailable as problem:
            return [{"name": "Code runner test", "blocked": None, "how": str(problem), "by": "Code runner"}]
        except (ValueError, IndexError, KeyError, TypeError):
            return [{"name": "Code runner test", "blocked": None, "how": "The code runner gave no readable answer.",
                     "by": "Code runner"}]
        for row in rows:
            row["by"] = "Code runner"
        return rows
