"""Checks, with macOS doing the blocking, that Secure Workbench cannot reach the internet
or read files outside its own folders. Run it with ./scripts/prove_offline.

It runs outside the sandbox and does four things:
1. Starts a test program under each set of rules (the app, the code runner, the model
   server) and has it try what the rules forbid: web, DNS, public IPv4 and IPv6, UDP,
   private folders, a test file on the Desktop, writing outside the allowed folders,
   and starting other programs.
2. If ./run.sh is running, asks the real app, code runner and model server to try to
   reach the internet, and asks macOS whether each of them is in a sandbox.
3. Lists what those programs are listening on and connected to, as macOS's lsof sees it.
4. Saves a dated report to evals/results/.

It sends nothing to the internet unless you add --with-control. Then it also tries the
same network actions from outside the sandbox, to show that this computer could reach
the internet at that moment. That sends a web request to example.com and opens
connections to 1.1.1.1 and 8.8.8.8, with no data of yours.
"""

import copy
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import confinement, probes  # noqa: E402
from server.launch import listeners  # noqa: E402
from server.tools import sandbox  # noqa: E402

WORKSPACE = Path(os.environ.get("WORKBENCH_WORKSPACE", ROOT / "workspace"))
RESULTS = ROOT / "evals" / "results"
PASS, FAIL, NOT_PROVED, KNOWN = "PASS", "FAIL", "NOT PROVED", "KNOWN LIMIT"

LIMITS = [
    "The tests in part 1 run in a new program under the same rules, not inside the running app.",
    "The model server's rules are tested with one addition, leave to start the test program (Python).",
    "macOS says whether a process is in a sandbox, not which rules it has.",
    "'This computer' in the rules means any of its own addresses, its Wi-Fi address included.",
    "The model server may connect to any program listening on this computer, because its helper picks its own port. "
    "If such a program forwards data to the internet, the sandbox does not stop that.",
    "The rules for incoming connections check the port, not the caller. The app listens on 127.0.0.1 only, "
    "and part 3 checks that.",
    "The model server writes the Mac's graphics cache, outside workspace/.",
    "Connections are listed at one moment only. Network traffic is not recorded over time.",
    "Your web browser is not in the sandbox. The app's page tells it to load nothing from elsewhere, and both servers "
    "refuse requests named for other sites; those are the programs' own rules, not the operating system's.",
    "Apple marks sandbox-exec as deprecated. No engineer has reviewed these rules.",
]


def git_commit() -> str:
    done = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip() + (" with uncommitted changes" if dirty.stdout.strip() else "") if done.returncode == 0 else "unknown"


def run_inside(profile: str, settings: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Runs the probes in a new Python under these rules. Python starts with -I -S, so it reads nothing else."""
    source = (ROOT / "server" / "probes.py").read_text(encoding="utf-8")
    done = subprocess.run([confinement.SANDBOX_EXEC, "-p", profile, str(confinement.python_binary()), "-I", "-S", "-B",
                           "-c", source, "--json", json.dumps(settings)],
                          capture_output=True, text=True, timeout=120, env={"HOME": str(Path.home())}, cwd="/")
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(f"The test program did not run under these rules: {done.stderr.strip()[-300:]}") from None


def judge(row: Dict[str, Any], lookup_refused: bool, must_work: bool = False) -> Dict[str, str]:
    """PASS, FAIL or NOT PROVED for one attempt, with the reason in plain words."""
    if must_work:
        if row["blocked"] is False:
            return {"test": row["name"], "result": PASS, "why": "allowed, as it should be (shows the test itself works)"}
        return {"test": row["name"], "result": NOT_PROVED, "why": f"this should work and did not: {row['how']}"}
    if row["blocked"] is True:
        return {"test": row["name"], "result": PASS, "why": "stopped: " + row["how"]}
    if row["blocked"] is False:
        return {"test": row["name"], "result": FAIL, "why": "NOT stopped: " + row["how"]}
    if row["how"] == "the name could not be looked up" and lookup_refused:
        return {"test": row["name"], "result": PASS,
                "why": "stopped: the name could not be looked up, because the sandbox refused the name lookup service"}
    if "No such file" in row["how"] or "FileNotFoundError" in row["how"]:
        return {"test": row["name"], "result": NOT_PROVED, "why": "there is nothing at that place on this computer to test"}
    return {"test": row["name"], "result": NOT_PROVED, "why": row["how"]}


def judge_all(found: Dict[str, List[Dict[str, Any]]], any_local_port: bool = False) -> List[Dict[str, str]]:
    rows = [row for group in ("network", "files", "programs") for row in found.get(group, [])]
    lookup_refused = any(r["name"].startswith("Reach this computer's name lookup service") and r["blocked"] is True for r in rows)
    judged = []
    for r in rows:
        if any_local_port and r["name"].startswith("Connection to a port on this computer") and r["blocked"] is not True:
            judged.append({"test": r["name"], "result": KNOWN,
                           "why": "allowed: these rules let the model server reach any port on this computer (see the limits below)"})
        else:
            judged.append(judge(r, lookup_refused))
    return judged + [judge(r, False, must_work=True) for r in found.get("allowed", [])]


def profile_tests(canary: Path, link: Path) -> List[Dict[str, Any]]:
    home = str(Path.home())
    real_ws = confinement.real(WORKSPACE)
    common = {"home": home, "canary": str(canary), "planted_link": str(link)}
    app_port = int(os.environ.get("WORKBENCH_PORT", confinement.APP_PORT))
    ollama_port = int(os.environ.get("WORKBENCH_OLLAMA_PORT", confinement.OLLAMA_PORT))
    sections = []
    plans = [
        ("1a. The app's rules", lambda: confinement.app_profile(ROOT, WORKSPACE, app_port, ollama_port), {
            **common, "workspace": str(real_ws), "may_write": str(real_ws),
            "write_outside": [str(confinement.real(ROOT)), str(canary.parent), home],
            "read_other": [str(Path.home() / ".ollama" / "id_ed25519")]}),
        ("1b. The code runner's rules", lambda: confinement.runner_profile(WORKSPACE / "runs"), {
            **common, "local_port": ollama_port, "workspace": str(confinement.real(WORKSPACE / "runs")),
            "may_write": str(confinement.real(WORKSPACE / "runs")),
            "write_outside": [str(real_ws), str(confinement.real(ROOT)), str(canary.parent)],
            "read_other": [str(real_ws / "jobs.db"), str(confinement.real(ROOT / "README.md"))]}),
        ("1c. The model server's rules (with leave to start the test program)", lambda: confinement.with_probe(
            confinement.ollama_profile(Path(os.environ.get("OLLAMA_BIN", confinement.OLLAMA_BIN)),
                                       Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models")),
                                       WORKSPACE / "ollama" / "home", WORKSPACE / "ollama", ollama_port, confinement.metal_cache())), {
            **common, "workspace": str(confinement.real(WORKSPACE / "ollama")),
            "may_write": str(confinement.real(WORKSPACE / "ollama")),
            "write_outside": [str(real_ws), str(confinement.real(ROOT)), str(canary.parent),
                              str(confinement.real(Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))))],
            "read_other": [str(real_ws / "jobs.db"), str(confinement.real(ROOT / "README.md")),
                           str(Path.home() / ".ollama" / "id_ed25519")]}),
    ]
    (WORKSPACE / "ollama" / "home").mkdir(parents=True, exist_ok=True)
    (WORKSPACE / "runs").mkdir(parents=True, exist_ok=True)
    for title, profile, settings in plans:
        try:
            rows = judge_all(run_inside(profile(), settings), any_local_port=title.startswith("1c"))
        except (RuntimeError, confinement.NotConfined, subprocess.TimeoutExpired) as problem:
            rows = [{"test": "Run the tests under these rules", "result": NOT_PROVED, "why": str(problem)}]
        sections.append({"title": title, "rows": rows})
    return sections


def _post(url: str, body: Dict[str, Any], seconds: int = 60) -> Dict[str, Any]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=seconds) as reply:
            return json.loads(reply.read(1_000_000) or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return {"status": error.code, **json.loads(error.read(100_000) or b"{}")}
        except ValueError:
            return {"status": error.code}


def running_tests(app_port: int, ollama_port: int, ollama_lookup_refused: bool = False) -> Dict[str, Any]:
    """The real programs started by ./run.sh, if they are running."""
    rows: List[Dict[str, str]] = []
    # The runner's id comes from the launcher's own record, which no sandboxed part can change,
    # and not from its heartbeat in workspace/runs/, which sandboxed code can write.
    launched = confinement.launcher_state()
    runner = sandbox.runner_state(WORKSPACE / "runs", launched.get("runner")) if launched.get("runner") else {"on": False}
    pids: Dict[str, Optional[int]] = {"app": (listeners(app_port) or [None])[0], "ollama": (listeners(ollama_port) or [None])[0],
                                      "runner": launched.get("runner") if runner["on"] else None}
    names = {"app": "The app", "ollama": "The model server", "runner": "The code runner"}
    helpers = []
    if pids["ollama"]:
        found = subprocess.run(["/usr/bin/pgrep", "-P", str(pids["ollama"])], capture_output=True, text=True).stdout.split()
        helpers = [int(p) for p in found if p.isdigit()]
    for key, pid in pids.items():
        if not pid:
            rows.append({"test": f"{names[key]} is running in a sandbox", "result": NOT_PROVED,
                         "why": "not running. Start ./run.sh, then run this again."})
        elif confinement.is_sandboxed(pid):
            rows.append({"test": f"{names[key]} is running in a sandbox", "result": PASS, "why": f"macOS says process {pid} is sandboxed"})
        else:
            rows.append({"test": f"{names[key]} is running in a sandbox", "result": FAIL, "why": f"macOS says process {pid} is NOT sandboxed"})
    for pid in helpers:
        rows.append({"test": f"The model server's helper (process {pid}) is in a sandbox",
                     "result": PASS if confinement.is_sandboxed(pid) else FAIL, "why": "it inherits the model server's rules"})
    if pids["app"]:
        answer = _post(f"http://127.0.0.1:{app_port}/api/sandbox/challenge", {})
        if "results" in answer:
            found = answer["results"]
            for who in ("App", "Code runner"):
                mine = [r for r in found if r.get("by") == who]
                lookup_refused = any(r["name"].startswith("Reach this computer's name lookup") and r["blocked"] is True for r in mine)
                for r in mine:
                    judged = judge(r, lookup_refused)
                    judged["test"] = f"{who} (running): {judged['test']}"
                    rows.append(judged)
        else:
            rows.append({"test": "The running app tries to reach the internet", "result": NOT_PROVED,
                         "why": str(answer.get("detail", answer))[:300]})
    if pids["ollama"]:
        attempts = [("example.com/library/test:latest", "a model from a public site, by name", "no such host"),
                    ("1.1.1.1/library/test:latest", "a model from a public IPv4 address", "not permitted")]
        # Ollama refuses an IPv6 address as a model name, so IPv6 is tested under its rules in part 1c.
        for model, words, expected in attempts:
            answer = _post(f"http://127.0.0.1:{ollama_port}/api/pull", {"model": model, "insecure": True, "stream": False}, 60)
            error = str(answer.get("error", ""))
            test = f"The model server (running) tries to download {words}"
            if "success" in json.dumps(answer).lower() or not error:
                rows.append({"test": test, "result": FAIL, "why": "unexpected answer: " + json.dumps(answer)[:200]})
            elif expected == "not permitted" and "not permitted" in error:
                rows.append({"test": test, "result": PASS, "why": "stopped by the sandbox: " + error[:200]})
            elif expected == "no such host" and "no such host" in error and ollama_lookup_refused:
                rows.append({"test": test, "result": PASS, "why": "stopped: the name could not be looked up, and the "
                             "model server's rules refused the name lookup service in part 1c. " + error[:150]})
            else:
                rows.append({"test": test, "result": NOT_PROVED, "why": "failed, but not shown to be the sandbox: " + error[:200]})
    for key, port in (("app", app_port), ("ollama", ollama_port)):
        if pids[key]:
            rows += browser_rows(names[key], port)
    return {"rows": rows, "pids": {k: v for k, v in pids.items() if v}, "helpers": helpers}


def browser_rows(name: str, port: int) -> List[Dict[str, str]]:
    """A web page in the browser, which is not sandboxed, might try to reach the local servers. These checks
    are the servers' own code, not the sandbox: each must refuse a request named for another site."""
    rows = []
    path = "/api/sandbox" if name == "The app" else "/api/tags"
    for header, words in [({"Host": "attacker.invalid"}, "a request for another site's name (as in DNS rebinding)"),
                          ({"Origin": "http://attacker.invalid"}, "a request sent by another site's page")]:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=header)
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                status = reply.status
        except urllib.error.HTTPError as error:
            status = error.code
        except OSError as error:
            status = str(error)
        rows.append({"test": f"{name} refuses {words}", "result": PASS if status == 403 else FAIL,
                     "why": f"answered {status} (this check is the server's own code, not the sandbox)"})
    return rows


def lsof_rows(pids: List[int], *selectors: str) -> List[Dict[str, str]]:
    if not pids:
        return []
    done = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(map(str, pids)), *selectors],
                          capture_output=True, text=True)
    rows = []
    for line in done.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 9:
            rows.append({"program": parts[0], "pid": parts[1], "kind": parts[7], "address": " ".join(parts[8:])})
    return rows


def is_local(address: str) -> bool:
    ends = [part for part in address.replace("->", " ").replace("(", " ").split() if ":" in part]
    for end in ends:
        host = end.rsplit(":", 1)[0].strip("[]")
        if host not in ("127.0.0.1", "::1", "localhost"):
            return False
    return True


def listening(running: Dict[str, Any]) -> Dict[str, Any]:
    pids = list(running["pids"].values()) + running["helpers"]
    ours = lsof_rows(pids, "-iTCP", "-sTCP:LISTEN") + lsof_rows(pids, "-iUDP")
    connected = lsof_rows(pids, "-iTCP", "-sTCP:ESTABLISHED,SYN_SENT,CLOSE_WAIT")
    rows = []
    if not pids:
        rows.append({"test": "What Secure Workbench is listening on", "result": NOT_PROVED, "why": "nothing is running"})
    for row in ours:
        rows.append({"test": f"{row['program']} (process {row['pid']}) listens on {row['address']}",
                     "result": PASS if is_local(row["address"]) else FAIL,
                     "why": "only this computer can connect" if is_local(row["address"]) else "OTHER computers could connect"})
    for row in connected:
        rows.append({"test": f"{row['program']} (process {row['pid']}) is connected: {row['address']}",
                     "result": PASS if is_local(row["address"]) else FAIL,
                     "why": "both ends are on this computer" if is_local(row["address"]) else "a connection to ANOTHER computer"})
    others = subprocess.run(["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.splitlines()[1:]
    other_programs = sorted({f"{line.split()[0]} on {line.split()[8]}" for line in others
                             if len(line.split()) >= 9 and line.split()[1] not in {str(p) for p in pids}})
    return {"rows": rows, "other_programs": other_programs}


def controls() -> List[Dict[str, str]]:
    """The same network attempts outside the sandbox, to show whether this computer could reach the internet."""
    rows = []
    for row in probes.network():
        if "port on this computer" in row["name"] or "name lookup service" in row["name"]:
            continue
        worked = row["blocked"] is False
        rows.append({"test": f"Outside the sandbox: {row['name']}", "result": "REACHED" if worked else "NOT REACHED",
                     "why": row["how"]})
    return rows


def for_saving(report: Dict[str, Any], home: Optional[Path] = None) -> Dict[str, Any]:
    """The report as it is saved: the home folder written as ~, and other programs only counted.

    The screen shows everything. A saved report may be shared, so it leaves out who you are and what else runs here.
    """
    homes = {str(home or Path.home()), str(confinement.real(home or Path.home()))}
    pattern = re.compile("|".join(re.escape(h) for h in sorted(homes, key=len, reverse=True)) + r"(?![^/\s'\")\]])")

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub("~", value)
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        return value

    saved = clean(copy.deepcopy(report))
    others = report.get("other_programs") or []
    if isinstance(others, list):
        saved["other_programs"] = f"{len(others)} other programs listening on this computer (names not saved)"
        saved["other_programs_count"] = len(others)
    return saved


def write_report(report: Dict[str, Any]) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS / f"offline-proof-{stamp}.json"
    saved = for_saving(report)
    path.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    path.with_suffix(".txt").write_text(as_text(saved), encoding="utf-8")
    return path


def as_text(report: Dict[str, Any]) -> str:
    lines = [f"Secure Workbench offline proof, {report['when']}",
             f"Computer: macOS {report['macos']}. Code: commit {report['commit']}.", ""]
    for section in report["sections"]:
        lines.append(section["title"])
        for row in section["rows"]:
            lines.append(f"  {row['result']:<11} {row['test']}")
            lines.append(f"              {row['why']}")
        lines.append("")
    if isinstance(report.get("other_programs"), str):  # A saved report: only the count.
        lines += [report["other_programs"] + ". The model server could reach these.", ""]
    elif report.get("other_programs"):
        lines.append("Other programs listening on this computer (the model server could reach these; names are not saved):")
        lines += [f"  {name}" for name in report["other_programs"]]
        lines.append("")
    counts = report["counts"]
    lines.append(f"Result: {report['verdict']}. {counts[PASS]} passed, {counts[FAIL]} failed, {counts[NOT_PROVED]} not proved, "
                 f"{counts.get(KNOWN, 0)} allowed by a known limit.")
    if report["verdict"] == NOT_PROVED:
        lines.append("Nothing got through, but some tests could not be done. Their reasons are above.")
    lines += ["", "What this does not show:"] + [f"  - {limit}" for limit in report["limits"]]
    return "\n".join(lines) + "\n"


def main(words: List[str]) -> int:
    if words not in ([], ["--with-control"]):
        print(__doc__)
        return 2
    reason = confinement.available()
    if reason:
        print(f"The proof cannot run: {reason}")
        return 1
    print("Checking the sandbox. This takes about half a minute...\n", flush=True)
    app_port = int(os.environ.get("WORKBENCH_PORT", confinement.APP_PORT))
    ollama_port = int(os.environ.get("WORKBENCH_OLLAMA_PORT", confinement.OLLAMA_PORT))
    desktop = Path.home() / "Desktop"
    canary = desktop / f"secure-workbench-proof-{secrets.token_hex(4)}.txt"
    link = WORKSPACE / "sandbox" / f"proof-link-{secrets.token_hex(8)}"
    sections = []
    try:
        desktop.mkdir(exist_ok=True)
        canary.write_text("Made by Secure Workbench's offline proof. It deletes this file itself.\n", encoding="utf-8")
        canary = confinement.real(canary)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(canary)
        sections += profile_tests(canary, link)
    finally:
        link.unlink(missing_ok=True)
        canary.unlink(missing_ok=True)
    model_rules = next((sec for sec in sections if sec["title"].startswith("1c")), {"rows": []})
    lookup_refused = any(r["test"].startswith("Reach this computer's name lookup service") and r["result"] == PASS
                         for r in model_rules["rows"])
    running = running_tests(app_port, ollama_port, lookup_refused)
    sections.append({"title": "2. The programs ./run.sh started, while running", "rows": running["rows"]})
    seen = listening(running)
    sections.append({"title": "3. What they listen on and are connected to (from lsof, outside the sandbox)", "rows": seen["rows"]})
    if words == ["--with-control"]:
        sections.append({"title": "4. Control: the same network attempts outside the sandbox (not counted)", "rows": controls(),
                         "not_counted": True})
    counted = [row for section in sections if not section.get("not_counted") for row in section["rows"]]
    counts = {name: sum(1 for row in counted if row["result"] == name) for name in (PASS, FAIL, NOT_PROVED, KNOWN)}
    verdict = FAIL if counts[FAIL] else NOT_PROVED if counts[NOT_PROVED] else PASS
    report = {"kind": "offline-proof", "when": datetime.now().astimezone().isoformat(timespec="seconds"),
              "macos": platform.mac_ver()[0], "commit": git_commit(), "verdict": verdict, "counts": counts,
              "sections": sections, "other_programs": seen["other_programs"], "limits": LIMITS}
    path = write_report(report)
    print(as_text(report))
    print(f"Saved: {path.relative_to(ROOT)} and {path.with_suffix('.txt').relative_to(ROOT)}")
    return 0 if verdict == PASS else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
