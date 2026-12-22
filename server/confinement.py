"""The macOS sandbox rules for the app, the model server and the code runner.

macOS itself enforces these rules, through its built-in sandbox (sandbox-exec). The
app does not police itself. Every process started under a rule set keeps it, and so
does every program it starts. A sandboxed process cannot loosen its own rules or
start a second sandbox.

Apple marks sandbox-exec as deprecated. It still works on macOS 26, but Apple
may remove it.

What the rules can and cannot say, found by testing on macOS 26.6:
- "localhost" in a network rule means any address of this computer, its Wi-Fi
  address included. Only the port can be narrowed. Every connection to another
  computer is refused.
- A rule for incoming connections checks the port only, not where the caller is.
  The app is told to listen on 127.0.0.1 only, and the proof script checks it.
- A later "deny" for one port does not override an earlier "allow" for all
  ports, so the model server can reach every program listening on this computer.
"""

import ctypes
import os
import sys
from pathlib import Path
from typing import Iterable, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# The launcher's own folder: its record of what it started, copies of the rules, and logs.
# It is outside workspace/, so no sandboxed part can change it. Git ignores it.
STATE_DIR = ROOT / ".sandbox"
APP_PORT = 8080
OLLAMA_PORT = 11434
OLLAMA_BIN = "/Applications/Ollama.app/Contents/Resources/ollama"

# What every program needs to start on macOS. None of it is personal.
SYSTEM_READ = ["/System", "/usr/lib", "/usr/share", "/private/var/db/dyld", "/Library/Apple/usr/lib"]
DEVICES = ["/dev/null", "/dev/zero", "/dev/random", "/dev/urandom", "/dev/dtracehelper"]


class NotConfined(RuntimeError):
    """The sandbox is missing or cannot be set up. The message is fit to show to a person."""


def real(path) -> Path:
    """The path the sandbox sees: links followed, /tmp as /private/tmp."""
    return Path(os.path.realpath(path))


def quote(path) -> str:
    """A path as a quoted string in a rule. A path the rules cannot hold safely is refused."""
    text = str(path)
    if not text.startswith("/") or any(c in text for c in '"\\') or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise NotConfined(f"The folder {text!r} has a character the sandbox rules cannot hold. Move the project to a plainer folder name.")
    return f'"{text}"'


def ancestors(paths: Iterable[Path]) -> List[Path]:
    """Every folder above these paths. A program may look these up, but not list or read them."""
    found = set()
    for path in paths:
        for parent in Path(path).parents:
            found.add(parent)
    return sorted(found)


def python_binary() -> Path:
    """The interpreter itself. The framework build's bin/python3 only starts it."""
    prefix = real(sys.base_prefix)
    app = prefix / "Resources/Python.app/Contents/MacOS/Python"
    return app if app.exists() else real(sys.executable)


def python_folders() -> List[Path]:
    """Where Python and its packages are. The home folder itself, or a folder above it, is refused."""
    home = real(Path.home())
    folders = {real(sys.base_prefix), real(sys.prefix)}
    for entry in sys.path:
        if entry and Path(entry).is_absolute() and Path(entry).exists():
            folders.add(real(entry))
    keep = []
    for folder in sorted(folders):
        if folder == Path("/") or home == folder or home.is_relative_to(folder):
            raise NotConfined(f"Python's folder {folder} holds the whole home folder, so the sandbox could not keep it out.")
        if folder.is_relative_to(ROOT) or any(folder.is_relative_to(k) for k in keep):
            continue
        keep.append(folder)
    return keep


DARWIN_USER_CACHE_DIR = 65538  # _CS_DARWIN_USER_CACHE_DIR in macOS's <unistd.h>. Python has no name for it.


def metal_cache() -> Optional[Path]:
    """The folder where macOS keeps compiled graphics programs for this user."""
    if sys.platform != "darwin":
        return None
    try:
        found = os.confstr(DARWIN_USER_CACHE_DIR)
    except (ValueError, OSError):
        return None
    return real(found) if found and Path(found).is_dir() else None


def _base(reads: List[Path], writes: List[Path], executables: List[Path], executable_folders: List[Path]) -> List[str]:
    rules = [
        "(version 1)",
        "(deny default)",
        "(allow process-fork)",
        "(allow sysctl-read)",
        "(allow signal (target self))",
        "(allow signal (target children))",
        "(allow signal (target same-sandbox))",  # Its own descendants: to stop what a run left behind.
    ]
    if executables or executable_folders:
        rules.append("(allow process-exec " + " ".join(
            [f"(literal {quote(p)})" for p in executables] + [f"(subpath {quote(p)})" for p in executable_folders]) + ")")
    # /var, /tmp and /etc are links into /private. macOS's graphics code looks up /var itself.
    looked_up = ancestors([*reads, *writes, *executables, *executable_folders, *map(Path, SYSTEM_READ)]) + [
        Path("/var"), Path("/tmp"), Path("/etc")]
    rules.append("(allow file-read-metadata " + " ".join(f"(literal {quote(p)})" for p in looked_up) + ")")
    rules.append("(allow file-read* (literal \"/\") " + " ".join(
        [f"(subpath {quote(p)})" for p in SYSTEM_READ] + [f"(literal {quote(p)})" for p in DEVICES]
        + [f"(subpath {quote(p)})" for p in [*reads, *executable_folders]] + [f"(literal {quote(p)})" for p in executables]) + ")")
    rules.append("(allow file-read-data file-write-data (literal \"/dev/null\") (literal \"/dev/zero\") (subpath \"/dev/fd\"))")
    if writes:
        rules.append("(allow file-read* file-write* " + " ".join(f"(subpath {quote(p)})" for p in writes) + ")")
    return rules


def _closing() -> List[str]:
    return [
        # A link made inside an allowed folder could point anywhere, and a program outside the sandbox might follow it.
        "(deny file-write-create (vnode-type SYMLINK))",
        "(deny process-info* (target others))",
    ]


def app_profile(root: Path = ROOT, workspace: Optional[Path] = None, port: int = APP_PORT,
                ollama_port: int = OLLAMA_PORT) -> str:
    """The web app: reads the project and Python, writes workspace/ only, talks only to the model server."""
    root = real(root)
    workspace = real(workspace or root / "workspace")
    home = real(Path.home())
    if workspace == Path("/") or home.is_relative_to(workspace) or workspace in (real(Path.home() / name) for name in ("Desktop", "Documents")):
        raise NotConfined(f"The workspace {workspace} would let the app write over the home folder. Use the project's workspace/ folder.")
    python = python_binary()
    rules = _base(reads=[root, *python_folders()], writes=[workspace], executables=[python], executable_folders=[])
    rules += [
        f'(allow network-bind (local ip "localhost:{int(port)}"))',
        f'(allow network-inbound (local ip "localhost:{int(port)}"))',
        f'(allow network-outbound (remote ip "localhost:{int(ollama_port)}"))',
    ]
    return "\n".join(rules + _closing()) + "\n"


def runner_profile(runs: Path) -> str:
    """The code runner: no network at all, reads Python's own library, writes only its runs folder.

    It is started as `python -I -S -`, with its source on standard input, so it needs nothing from the
    project or the home folder.
    """
    runs = real(runs)
    rules = _base(reads=[real(sys.base_prefix)], writes=[runs], executables=[python_binary()], executable_folders=[])
    return "\n".join(rules + _closing()) + "\n"


def ollama_profile(binary: Path, models: Path, home_ollama: Path, workspace_ollama: Path,
                   port: int = OLLAMA_PORT, cache: Optional[Path] = None) -> str:
    """The model server: reads its program and the model folder, writes its own folder in workspace/.

    home_ollama is the model server's own home folder. The launcher puts it inside workspace/ollama/,
    so the server never sees the person's ~/.ollama, which holds a private key.

    It also writes the graphics cache macOS keeps for the user, because the Mac's graphics
    chip will not run without it. It may use any port on this computer, because it starts
    a helper program on a port it picks itself.
    """
    binary = real(binary)
    if real(Path.home()).is_relative_to(real(home_ollama)) or real(home_ollama) == real(Path.home() / ".ollama"):
        raise NotConfined("The model server must have a home folder of its own, not the person's.")
    reads = [real(models), real(home_ollama)]
    writes = [real(workspace_ollama)]
    if cache:
        cache = real(cache)
        writes += [cache / "com.apple.metal", cache / "com.apple.metalfe"]
    rules = _base(reads=reads, writes=writes, executables=[], executable_folders=[binary.parent])
    if cache:
        rules.append(f"(allow file-read* (literal {quote(cache)}))")
    rules += [
        "(allow iokit-get-properties)",
        '(allow iokit-open (iokit-user-client-class "AGXDeviceUserClient" "IOSurfaceRootUserClient"))',
        '(allow mach-lookup (global-name "com.apple.bsd.dirhelper") (xpc-service-name "com.apple.MTLCompilerService"))',
        '(allow network-bind (local ip "localhost:*"))',
        '(allow network-inbound (local ip "localhost:*"))',
        '(allow network-outbound (remote ip "localhost:*"))',
    ]
    return "\n".join(rules + _closing()) + "\n"


def with_probe(profile: str) -> str:
    """The model server's rules, plus leave to start Python, so the proof script can test them from inside."""
    extra = _base(reads=python_folders(), writes=[], executables=[python_binary()], executable_folders=[])
    body = [line for line in extra if line.startswith("(allow process-exec") or line.startswith("(allow file-read* (literal")]
    lines = profile.rstrip("\n").split("\n")
    closing = _closing()
    return "\n".join([line for line in lines if line not in closing] + body + closing) + "\n"


# Is a process in a sandbox? macOS answers this itself.

def process_exists(pid: int) -> bool:
    """Whether a process with this id exists. Works inside the sandbox too, where signals to others are refused."""
    if sys.platform != "darwin":
        return False
    libc = ctypes.CDLL(None)
    count = libc.proc_listallpids(None, 0)
    if count <= 0:
        return False
    pids = (ctypes.c_int * (count + 64))()
    count = libc.proc_listallpids(pids, ctypes.sizeof(pids))
    return int(pid) in set(pids[:max(0, count)])


def is_sandboxed(pid: Optional[int] = None) -> bool:
    """True when macOS reports that this process (or the one given) runs in a sandbox.

    It says that there are rules, not which ones. The proof script tests the rules themselves.
    macOS answers yes for a process that does not exist, so that is checked first.
    """
    if sys.platform != "darwin":
        return False
    pid = os.getpid() if pid is None else int(pid)
    if pid <= 0 or not process_exists(pid):
        return False
    try:
        check = ctypes.CDLL(None).sandbox_check
    except (OSError, AttributeError):
        return False
    check.restype = ctypes.c_int
    check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    return check(pid, None, 0) == 1


def read_small(path: Path, limit: int = 4096) -> Optional[str]:
    """A small regular file's text, or None. A FIFO, link or anything else is not opened in a way that could hang."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        import stat
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, limit).decode("utf-8", errors="replace")
    finally:
        os.close(fd)


def launcher_state(folder: Optional[Path] = None) -> dict:
    """What ./run.sh started: {"app": pid, "ollama": pid, "runner": pid}. Empty if it is not running."""
    import json
    text = read_small((folder or STATE_DIR) / "state.json")
    try:
        state = json.loads(text) if text else {}
    except ValueError:
        return {}
    return {k: v for k, v in state.items() if k in ("app", "ollama", "runner") and isinstance(v, int) and v > 0} \
        if isinstance(state, dict) else {}


def available() -> Optional[str]:
    """None when the sandbox can be used here, or the reason it cannot."""
    if sys.platform != "darwin":
        return "The sandbox needs macOS. On this system Secure Workbench will not start."
    if not Path(SANDBOX_EXEC).is_file():
        return f"macOS's sandbox tool {SANDBOX_EXEC} is missing, so Secure Workbench will not start."
    return None
