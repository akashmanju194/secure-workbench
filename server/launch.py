"""Starts Secure Workbench inside macOS's sandbox. ./run.sh calls this.

    python3 -m server.launch          the model server, the code runner and the app
    python3 -m server.launch ollama   only the model server (./scripts/run_ollama.sh)

Each part starts under its own rules from server/confinement.py. If a part cannot be
put in the sandbox, nothing starts unconfined: the launcher stops and says why.
"""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from server import confinement
from server.confinement import NotConfined

ROOT = confinement.ROOT
WORKSPACE = Path(os.environ.get("WORKBENCH_WORKSPACE", ROOT / "workspace"))  # Another folder only for tests.
SANDBOX_DIR = confinement.STATE_DIR  # Outside workspace/, so no sandboxed part can change what is written here.
LOGS = SANDBOX_DIR / "logs"
RUNS = WORKSPACE / "runs"
START_SECONDS = 30


def say(text: str) -> None:
    print(text, flush=True)


def listeners(port: int) -> List[int]:
    """Process ids listening on this TCP port on any address, as macOS's lsof reports them."""
    done = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"],
                          capture_output=True, text=True)
    return sorted({int(line) for line in done.stdout.split() if line.strip().isdigit()})


def wait_for_listener(port: int, child: subprocess.Popen, seconds: int = START_SECONDS) -> Optional[int]:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if child.poll() is not None:
            return None
        found = listeners(port)
        if found:
            return found[0]
        time.sleep(0.3)
    return None


def plain_env(**more: str) -> Dict[str, str]:
    """Only what a program needs. No proxy settings or keys from the person's shell are passed on."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "LANG": os.environ.get("LANG", "en_US.UTF-8")}
    env.update(more)
    return env


def write_profile(name: str, profile: str) -> None:
    """A copy to read. The sandbox gets the rules directly from the launcher, never from this file."""
    (SANDBOX_DIR / f"{name}.sb").write_text(profile, encoding="utf-8")


def prepare() -> None:
    reason = confinement.available()
    if reason:
        raise NotConfined(reason)
    for folder in [WORKSPACE, SANDBOX_DIR, LOGS, RUNS, WORKSPACE / "tmp", WORKSPACE / "ollama" / "tmp"]:
        folder.mkdir(parents=True, exist_ok=True)
        if folder.is_symlink() or not folder.is_dir():
            raise NotConfined(f"{folder} is not a plain folder, so it is not used.")


def ollama_binary() -> Path:
    return Path(os.environ.get("OLLAMA_BIN", confinement.OLLAMA_BIN))


def start_ollama(port: int = confinement.OLLAMA_PORT, log=None) -> Optional[subprocess.Popen]:
    """Starts the model server in its sandbox. None if one in the sandbox is already running.

    Refuses if a model server outside the sandbox holds the port.
    """
    running = listeners(port)
    if running:
        unconfined = [pid for pid in running if not confinement.is_sandboxed(pid)]
        if unconfined:
            raise NotConfined(
                f"A model server that is not in the sandbox is already running (process {unconfined[0]}) on port {port}. "
                "Quit Ollama from the menu bar, or stop that process, then start again.")
        say(f"The model server is already running in the sandbox (process {running[0]}).")
        return None
    binary = ollama_binary()
    if not binary.is_file():
        say(f"Ollama is not installed at {binary}. The app will start, and chat and the inspection note will say they are not available.")
        return None
    models = Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))
    own = WORKSPACE / "ollama"
    home_ollama = own / "home"  # Its own home, so it never reads the person's ~/.ollama.
    home_ollama.mkdir(parents=True, exist_ok=True)
    if confinement.metal_cache() is None:
        say("macOS did not say where its graphics cache is, so the model server may run on the processor only, slowly.")
    profile = confinement.ollama_profile(binary, models, home_ollama, own, port, confinement.metal_cache())
    write_profile("ollama", profile)
    env = plain_env(
        OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_NO_CLOUD="1", OLLAMA_KV_CACHE_DISK_SIZE="0",
        OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1", OLLAMA_NOPRUNE="1",
        OLLAMA_MODELS=str(confinement.real(models)), TMPDIR=str(confinement.real(own / "tmp")) + "/")
    env["HOME"] = str(confinement.real(home_ollama))
    log = log or open(LOGS / "ollama.log", "ab")
    child = subprocess.Popen([confinement.SANDBOX_EXEC, "-p", profile, str(binary), "serve"], env=env,
                             stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=str(own))
    pid = wait_for_listener(port, child)
    if pid is None or not confinement.is_sandboxed(pid):
        stop(child)
        raise NotConfined(f"The model server did not start in the sandbox. See {LOGS / 'ollama.log'}.")
    say(f"Model server: running in its sandbox (process {pid}), on 127.0.0.1:{port}.")
    return child


def start_runner() -> subprocess.Popen:
    profile = confinement.runner_profile(RUNS)
    write_profile("runner", profile)
    source = (ROOT / "server" / "runner.py").read_text(encoding="utf-8")
    log = open(LOGS / "runner.log", "ab")
    # The source goes in on standard input, so the runner reads nothing from the project folder.
    child = subprocess.Popen([confinement.SANDBOX_EXEC, "-p", profile, str(confinement.python_binary()),
                              "-I", "-S", "-B", "-", str(confinement.real(RUNS))],
                             env={}, stdout=log, stderr=log, stdin=subprocess.PIPE, cwd=str(RUNS))
    child.stdin.write(source.encode())
    child.stdin.close()
    from server.tools.sandbox import runner_state
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and child.poll() is None:
        state = runner_state(RUNS)
        if state["on"] and state["pid"] == child.pid:
            say(f"Code runner: running in its own sandbox (process {child.pid}), with no network.")
            return child
        time.sleep(0.2)
    stop(child)
    raise NotConfined(f"The code runner did not start in the sandbox. See {LOGS / 'runner.log'}.")


def test_revision(root: Path) -> str:
    """Identify the checkout at automated launch. A later evaluator may be on a different commit."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL,
                                       text=True, timeout=10).strip()
    try:
        revision = git("rev-parse", "--verify", "HEAD")
        return revision + ("-dirty" if git("status", "--porcelain") else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def start_app(port: int, ollama_port: int) -> subprocess.Popen:
    if listeners(port):
        raise NotConfined(f"Something is already using port {port}. Close the other copy of Secure Workbench first.")
    profile = confinement.app_profile(ROOT, WORKSPACE, port, ollama_port)
    write_profile("app", profile)
    env = plain_env(TMPDIR=str(confinement.real(WORKSPACE / "tmp")) + "/", PYTHONDONTWRITEBYTECODE="1",
                    WORKBENCH_PORT=str(port), WORKBENCH_OLLAMA_PORT=str(ollama_port),
                    WORKBENCH_WORKSPACE=str(confinement.real(WORKSPACE)))
    if os.environ.get("WORKBENCH_AUTOMATED_TEST") == "1":
        if confinement.real(WORKSPACE) == confinement.real(ROOT / "workspace"):
            raise NotConfined("Automated tests require a separate WORKBENCH_WORKSPACE.")
        env["WORKBENCH_AUTOMATED_TEST"] = "1"
        env["WORKBENCH_TEST_REVISION"] = test_revision(ROOT)
    return subprocess.Popen([confinement.SANDBOX_EXEC, "-p", profile, str(confinement.python_binary()),
                             "-B", "-m", "server.serve"], env=env, cwd=str(ROOT))


def stop(child: Optional[subprocess.Popen]) -> None:
    if child and child.poll() is None:
        child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def watch(app: subprocess.Popen, others: Dict[str, Optional[subprocess.Popen]], state: Dict[str, Optional[int]],
          every: float = 0.5) -> int:
    """Waits for the app. A part that stops is collected at once and taken off the record.

    Until its parent collects it, a stopped process still has its id, and macOS still calls it
    sandboxed. Taken off the record, the app and the page treat it as stopped.
    """
    while app.poll() is None:
        for name, child in list(others.items()):
            if child is not None and child.poll() is not None:
                say(f"The {'model server' if name == 'ollama' else 'code runner'} stopped (exit {child.returncode}). "
                    "The app goes on without it. Start again with ./run.sh to bring it back.")
                others[name] = None
                state[name] = None
                save_state(**state)
        time.sleep(every)
    return app.returncode


def save_state(started: Optional[float] = None, **pids) -> None:
    state = {name: pid for name, pid in pids.items() if pid}
    state["started"] = started or time.time()
    part = SANDBOX_DIR / "state.part"
    part.write_text(json.dumps(state), encoding="utf-8")
    os.replace(part, SANDBOX_DIR / "state.json")


def main(words: List[str]) -> int:
    port = int(os.environ.get("WORKBENCH_PORT", confinement.APP_PORT))
    ollama_port = int(os.environ.get("WORKBENCH_OLLAMA_PORT", confinement.OLLAMA_PORT))
    started: List[subprocess.Popen] = []
    whole = not words
    owner = False  # Only the launcher holding the lock may write or remove the record.
    lock = None
    for name in (signal.SIGTERM, signal.SIGHUP):  # Closing the terminal or a plain kill stops everything it started.
        signal.signal(name, lambda number, frame: sys.exit(0))
    try:
        prepare()
        if words == ["ollama"]:
            child = start_ollama(ollama_port, log=sys.stderr.buffer)
            if child is None:
                return 0
            started.append(child)
            return child.wait()
        if words:
            say(__doc__)
            return 2
        lock = open(SANDBOX_DIR / "launch.lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise NotConfined("Secure Workbench is already running from ./run.sh. Close it first.") from None
        owner = True  # No other copy is running, so anything left in the record is from one that was killed.
        for name in ["state.json", "state.part"]:
            (SANDBOX_DIR / name).unlink(missing_ok=True)
        (RUNS / "heartbeat").unlink(missing_ok=True)
        ollama = start_ollama(ollama_port)
        started += [ollama] if ollama else []
        ollama_pid = (listeners(ollama_port) or [None])[0]
        runner = start_runner()
        started.append(runner)
        app = start_app(port, ollama_port)
        started.append(app)
        pid = wait_for_listener(port, app)
        if pid is None or not confinement.is_sandboxed(pid):
            raise NotConfined("The app did not start in the sandbox, so it was stopped. The reason is above.")
        state = {"app": pid, "ollama": ollama_pid, "runner": runner.pid, "started": time.time()}
        save_state(**state)
        say(f"App: running in its sandbox (process {pid}). Open http://127.0.0.1:{port}")
        say("To check the sandbox yourself, run ./scripts/prove_offline in another terminal.")
        return watch(app, {"ollama": ollama, "runner": runner}, state)
    except NotConfined as problem:
        say(f"Secure Workbench did not start: {problem}")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for child in reversed(started):
            stop(child)
        if owner:  # Also when a stop signal came during a save.
            for name in ["state.json", "state.part"]:
                (SANDBOX_DIR / name).unlink(missing_ok=True)
        if lock:
            lock.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
