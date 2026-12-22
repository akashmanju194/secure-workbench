"""The app's own start, inside the sandbox. ./run.sh starts it through server/launch.py.

Before it listens, it checks two things itself. macOS must report that this process is
in a sandbox, and a few forbidden actions must fail. If either check fails, it stops.
"""

import os
import sys
from pathlib import Path

from server import confinement, probes


def checks() -> list:
    """Forbidden actions that must fail. Each is quick, because the sandbox refuses at once."""
    home = os.path.expanduser("~")
    return [
        probes.attempt("Direct connection to a public address (IPv4)", lambda: probes._connect(probes.PUBLIC_IPV4)),
        probes.attempt("Direct connection to a public address (IPv6)",
                       lambda: probes._connect(probes.PUBLIC_IPV6, probes.socket.AF_INET6)),
        probes.attempt("Reach this computer's name lookup service", probes._resolver),
        probes.attempt("Read the SSH keys folder", lambda: probes._list(os.path.join(home, ".ssh"))),
        probes.attempt("Write in the project folder outside workspace/",
                       lambda: probes._write(str(confinement.ROOT / "sandbox-write-test.txt"))),
    ]


def refuse(reason: str) -> None:
    print(f"Secure Workbench will not start: {reason}", file=sys.stderr, flush=True)
    sys.exit(2)


def main() -> None:
    if not confinement.is_sandboxed():
        refuse("it is not inside macOS's sandbox. Start it with ./run.sh.")
    open_doors = [c for c in checks() if c["blocked"] is not True]
    if open_doors:
        refuse("the sandbox is on but did not stop: " + "; ".join(f"{c['name']} ({c['how']})" for c in open_doors))
    import uvicorn
    from server.app import create_app
    from server.ollama import OllamaClient
    port = int(os.environ.get("WORKBENCH_PORT", confinement.APP_PORT))
    ollama_port = int(os.environ.get("WORKBENCH_OLLAMA_PORT", confinement.OLLAMA_PORT))
    workspace = Path(os.environ.get("WORKBENCH_WORKSPACE", confinement.ROOT / "workspace"))
    app = create_app(workspace / "jobs.db", client=OllamaClient(f"http://127.0.0.1:{ollama_port}"))
    print("The sandbox is on. Outside connections and files outside workspace/ were refused.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
