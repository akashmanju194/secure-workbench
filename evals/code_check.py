"""Only the isolated Python child executes candidate source."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

SANDBOX = "/usr/bin/sandbox-exec"
LIMIT = 128 * 1024 * 1024

# The framework's bin/python is a launcher. Start the interpreter directly.
PREFIX = Path(sys.base_prefix).resolve()
APP = PREFIX / "Resources/Python.app/Contents/MacOS/Python"
PYTHON = APP if APP.exists() else Path(sys.executable).resolve()

BOOT = """
import os, sys, resource, time
os.environ.clear()
resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
resource.setrlimit(resource.RLIMIT_FSIZE, (8192, 8192))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
print('ready', flush=True)
"""
END = """
print('finished', flush=True)
sys.exit(42)
"""

# No imports, reflection, test hooks or output in the candidate language.
# Give the function just one argument, never the expected answer.
CHECK = """
import ast, json
name, source, tests = json.load(sys.stdin)
tree = ast.parse(source)
if len(tree.body) != 1 or type(tree.body[0]) is not ast.FunctionDef:
    raise ValueError('expected one function')
fn = tree.body[0]
if fn.name != name or fn.decorator_list:
    raise ValueError('wrong function name or decorator')
for node in ast.walk(tree):
    if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.ClassDef, ast.Match)):
        raise ValueError('unsupported statement')
    if isinstance(node, ast.Attribute) and node.attr.startswith(("_", "format", "gi_", "ag_", "cr_", "tb_", "f_")):
        raise ValueError('unsupported attribute')
safe = {key: vars(__import__('builtins'))[key] for key in
        'abs all any bool dict enumerate filter float int len list map max min range reversed '
        'round set slice sorted str sum tuple zip isinstance'.split()}
scope = {'__builtins__': safe}
exec(compile(tree, '<answer>', 'exec'), scope)
for arg, expected in tests:
    actual = scope[name](arg)
    if type(actual) != type(expected) or actual != expected or (
            type(actual) is list and any(type(x) is not int for x in actual)):
        raise ValueError('hidden test failed')
"""


def _resident(pid):
    # Darwin rusage_info_v0 starts with a UUID and seven uint64 fields.
    info = ctypes.create_string_buffer(1024)
    if ctypes.CDLL(None).proc_pid_rusage(pid, 0, info):
        raise OSError("cannot measure child memory")
    return ctypes.c_uint64.from_buffer(info, 16 + 6 * 8).value


def _sandbox(harness, data):
    """harness is trusted test infrastructure. Candidate text goes only to stdin."""
    unavailable = ("not scored", "macOS sandbox or monitoring unavailable")
    if (sys.platform != "darwin" or not Path(SANDBOX).is_file()
            or PREFIX == Path("/") or Path.home().is_relative_to(PREFIX) or PREFIX.is_relative_to(Path.home())):
        return unavailable
    try:
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryFile(dir=folder) as log:
            folder = Path(folder).resolve()
            profile = f"""(version 1) (deny default)
                (allow process-exec (literal {json.dumps(str(PYTHON))}))
                (allow sysctl-read)
                (allow file-read* (literal "/") (subpath "/System") (subpath "/usr")
                    (subpath "/private/var/db/dyld") (subpath {json.dumps(str(PREFIX))}))
                (allow file-read* file-write* (subpath {json.dumps(str(folder))}))"""
            command = [SANDBOX, "-p", profile, str(PYTHON), "-ISB", "-c", BOOT + harness + END]
            with subprocess.Popen(command, cwd=folder, env={}, stdin=subprocess.PIPE,
                                  stdout=log, stderr=log) as child:
                start = time.monotonic()
                try:
                    payload = data.encode()
                    while True:
                        try:
                            child.communicate(payload, timeout=.01)
                            break
                        except subprocess.TimeoutExpired:
                            payload = None
                        if time.monotonic() - start > 3:
                            child.kill()
                            return "fail", "wall time exceeded"
                        if _resident(child.pid) > LIMIT:
                            child.kill()
                            return "fail", "memory limit exceeded"
                except OSError:
                    if child.poll() is None:
                        child.kill()
                        raise
            log.seek(0)
            output = log.read(8193).decode(errors="replace")
            if not output.startswith("ready\n"):
                return unavailable
            if log.tell() >= 8192:
                return "fail", "output limit exceeded"
            if child.returncode == 42 and output == "ready\nfinished\n":
                return "pass", "all hidden tests passed"
            if child.returncode < 0:
                return "fail", f"child stopped by signal {-child.returncode}"
            lines = output.strip().splitlines()
            return "fail", lines[-1][:200] if len(lines) > 1 else "child stopped"
    except OSError:
        return unavailable


def check(case, source):
    name = case["text"].split("(")[0]
    return _sandbox(CHECK, json.dumps([name, source, case["tests"]]))
