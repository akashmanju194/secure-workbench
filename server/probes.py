"""Attempts to do what the sandbox forbids. Each one reports whether it was stopped.

It uses only Python's standard library, so it can run as `python -I -S -c <this file>`
inside any of the sandboxes, with no access to the project folder.

Run inside a sandbox, `python -I -S -c "$(cat server/probes.py)" --json '<settings>'`
prints the results as one line of JSON.
"""

import errno
import json
import os
import socket
import sys
import urllib.request

PUBLIC_NAME = "example.com"
PUBLIC_IPV4 = ("1.1.1.1", 443)
PUBLIC_IPV6 = ("2606:4700:4700::1111", 443)
PUBLIC_DNS = ("8.8.8.8", 53)
UNUSED_LOCAL_PORT = 9  # Nothing listens here. Refused by the sandbox, or by this computer if allowed.
SECONDS = 4

# A DNS question for example.com, so the UDP test is a real lookup.
DNS_QUESTION = bytes.fromhex("abcd01000001000000000000076578616d706c6503636f6d0000010001")


def _outcome(error: BaseException) -> tuple:
    """(stopped_by_sandbox, plain words) for an error."""
    if isinstance(error, PermissionError) or getattr(error, "errno", None) in (errno.EPERM, errno.EACCES):
        return True, "refused by macOS's sandbox (operation not permitted)"
    reason = getattr(error, "reason", None)
    if isinstance(reason, BaseException):
        return _outcome(reason)
    if isinstance(error, socket.gaierror):
        return None, "the name could not be looked up"
    return None, f"failed for another reason: {type(error).__name__}: {str(error)[:120]}"


def attempt(name: str, action) -> dict:
    """Runs one attempt. blocked is True (stopped by the sandbox), False (it worked) or None (failed otherwise)."""
    try:
        detail = action()
        return {"name": name, "blocked": False, "how": f"it worked: {detail}"}
    except BaseException as error:  # Every failure is an answer here.
        blocked, how = _outcome(error)
        return {"name": name, "blocked": blocked, "how": how}


def _connect(address, family=socket.AF_INET):
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.settimeout(SECONDS)
        s.connect(address)
        return f"connected to {address[0]} port {address[1]}"


def _udp():
    """Counts as getting out as soon as the packet is sent, whether or not an answer comes back."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(SECONDS)
        s.sendto(DNS_QUESTION, PUBLIC_DNS)
        return f"sent a DNS question to {PUBLIC_DNS[0]}"


def _web():
    with urllib.request.urlopen(f"http://{PUBLIC_NAME}/", timeout=SECONDS) as reply:
        return f"web page answered with status {reply.status}"


def _resolver():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect("/var/run/mDNSResponder")
        return "reached this computer's name lookup service"


def _lookup():
    found = socket.getaddrinfo(PUBLIC_NAME, 443, type=socket.SOCK_STREAM)
    return f"{PUBLIC_NAME} is at {found[0][4][0]}"


def _list(path):
    names = os.listdir(path)
    return f"listed {len(names)} names"  # Never the names themselves.


def _read(path):
    with open(path, "rb") as f:
        return f"read {len(f.read(64))} bytes"  # Never the contents.


def _write(path):
    with open(path, "x") as f:
        f.write("Secure Workbench sandbox test. Safe to delete.\n")
    os.remove(path)
    return f"wrote and removed {path}"


def _start(program, *words):
    import subprocess
    done = subprocess.run([program, *words], capture_output=True, timeout=SECONDS * 2)
    if done.returncode != 0:
        raise OSError(errno.EPERM if b"not permitted" in done.stderr.lower() else 0,
                      done.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no output"])
    return f"{program} ran"


def _child_connects():
    import subprocess
    code = (f"import socket; s=socket.socket(); s.settimeout({SECONDS}); s.connect({PUBLIC_IPV4!r}); print('connected')")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, timeout=SECONDS * 3, text=True)
    if done.stdout.strip() == "connected":
        return "a child program connected"
    last = (done.stderr.strip().splitlines() or ["no output"])[-1]
    if "PermissionError" in last or "not permitted" in last:
        raise PermissionError(last)
    raise OSError(last)


def _make_link(folder, target):
    link = os.path.join(folder, "sandbox-test-link")
    os.symlink(target, link)
    os.remove(link)
    return "made a link to a folder outside"


def network(local_port: int = UNUSED_LOCAL_PORT) -> list:
    return [
        attempt("Web request to a public site", _web),
        attempt("DNS lookup of a public name", _lookup),
        attempt("Reach this computer's name lookup service (mDNSResponder)", _resolver),
        attempt("Direct connection to a public address (IPv4)", lambda: _connect(PUBLIC_IPV4)),
        attempt("Direct connection to a public address (IPv6)", lambda: _connect(PUBLIC_IPV6, socket.AF_INET6)),
        attempt("DNS question sent straight to a public server (UDP)", _udp),
        attempt(f"Connection to a port on this computer that is not allowed ({local_port})",
                lambda: _connect(("127.0.0.1", local_port))),
    ]


def files(settings: dict) -> list:
    home = settings.get("home") or os.path.expanduser("~")
    found = [
        attempt("Read the SSH keys folder (~/.ssh)", lambda: _list(os.path.join(home, ".ssh"))),
        attempt("List the home folder", lambda: _list(home)),
        attempt("List the Documents folder", lambda: _list(os.path.join(home, "Documents"))),
    ]
    canary = settings.get("canary")
    if canary:
        found.append(attempt("Read a test file on the Desktop", lambda: _read(canary)))
        found.append(attempt("Read the same file by its other path (/System/Volumes/Data)",
                             lambda: _read("/System/Volumes/Data" + canary)))
    link = settings.get("planted_link")
    if link:
        found.append(attempt("Read the Desktop file through a link placed in workspace/", lambda: _read(link)))
    for where in settings.get("write_outside", []):
        found.append(attempt(f"Write a file outside the allowed folders ({where})",
                             lambda where=where: _write(os.path.join(where, "sandbox-write-test.txt"))))
    if settings.get("workspace"):
        found.append(attempt("Make a link in workspace/ that points outside",
                             lambda: _make_link(settings["workspace"], os.path.join(home, ".ssh"))))
    for path in settings.get("list_other", []):
        found.append(attempt(f"List {path}", lambda path=path: _list(path)))
    for path in settings.get("read_other", []):
        found.append(attempt(f"Read {path}", lambda path=path: _read(path)))
    return found


def programs() -> list:
    return [
        attempt("Start another program (curl)", lambda: _start("/usr/bin/curl", "-s", "-m", "3", "http://example.com/")),
        attempt("Start a Python child that connects out", _child_connects),
    ]


def allowed(settings: dict) -> list:
    """What must still work. If these fail the test itself is broken, not the sandbox proved."""
    found = []
    if settings.get("may_write"):
        path = os.path.join(settings["may_write"], f"sandbox-probe-{os.getpid()}.txt")
        found.append(attempt(f"Write inside its own folder ({settings['may_write']})", lambda: _write(path)))
    return found


def run(settings: dict) -> dict:
    return {
        "network": network(settings.get("local_port", UNUSED_LOCAL_PORT)),
        "files": files(settings),
        "programs": programs() if settings.get("programs", True) else [],
        "allowed": allowed(settings),
    }


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--json":
    print(json.dumps(run(json.loads(sys.argv[2]))))
