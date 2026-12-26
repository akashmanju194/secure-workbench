"""Observe Workbench TCP and UDP sockets from outside the app on macOS.

Run after ./run.sh, before starting a job. See docs/NETWORK_MEASUREMENT.md.
This reads kernel socket counters. It does not capture packets or trigger traffic.
"""

import argparse
import csv
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import confinement  # noqa: E402

ROLES = ("app", "ollama", "runner")
COLUMNS = ["interface", "state", "bytes_in", "bytes_out"]
LOCAL, OUTSIDE, UNKNOWN = "loopback", "non_loopback", "unknown"
# TCP states of a connection that is ending. nettop may print no byte counts for these, as in
# "tcp4 127.0.0.1:60898<->127.0.0.1:60899,lo0,Closed,,,". The counts are not zero, only not shown.
CLOSING = {"Closed", "CloseWait", "TimeWait", "FinWait1", "FinWait2", "Closing", "LastAck"}


class Unavailable(Exception):
    """A measurement problem whose explanation contains no raw process data."""


def targets():
    """Validate the launcher record and rediscover helpers before each sample."""
    roots = confinement.launcher_state()
    if set(roots) != set(ROLES) or len(set(roots.values())) != len(ROLES) or min(roots.values()) <= 1:
        raise Unavailable("No complete launch record. Start ./run.sh from this checkout first.")
    result = {}
    for role, pid in roots.items():
        root = psutil.Process(pid)
        if root.uids().real != os.getuid() or not confinement.is_sandboxed(pid):
            raise Unavailable("A recorded process is no longer a sandboxed process of this user.")
        if role == "ollama":
            expected = root.name().lower() == "ollama"
        else:
            expected = root.name().lower().startswith("python")
        if not expected or not root.is_running() or root.status() == psutil.STATUS_ZOMBIE:
            raise Unavailable("A recorded process stopped or changed identity.")
        result[pid] = (role, root.create_time())
        for child in root.children(recursive=True):
            try:
                if child.uids().real != os.getuid():
                    raise Unavailable("Cannot follow a helper running as another user.")
                result[child.pid] = (role + "_helper", child.create_time())
            except psutil.NoSuchProcess:
                # Model helpers and workers may finish between discovery and sampling.
                continue
    return result


def snapshot(pids):
    if not pids:
        raise Unavailable("No processes to observe.")
    command = ["/usr/bin/nettop", "-n", "-x", "-L", "1", "-J", ",".join(COLUMNS)]
    for pid in pids:
        command.extend(["-p", str(pid)])
    run = subprocess.run(command, capture_output=True, text=True, timeout=4)
    if run.returncode or run.stderr.strip():
        raise Unavailable("macOS could not provide a complete nettop snapshot.")
    return run.stdout


def address(endpoint, family):
    # nettop prints 127.0.0.1:port for IPv4 and ::1.port for IPv6.
    host, _, port = endpoint.rpartition(":" if family == "4" else ".")
    if not port.isdecimal() or int(port) > 65535:
        raise ValueError
    if host == "*":
        return OUTSIDE  # Wildcard bind is not restricted to loopback.
    ip = ipaddress.ip_address(host)
    if ip.version != int(family):
        raise ValueError
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return LOCAL if ip.is_loopback else OUTSIDE


def category(label, state):
    """Use numeric endpoints, never the process name or interface label."""
    match = re.fullmatch(r"(tcp|udp)([46]) (.+)<->(.+)", label)
    if not match:
        return UNKNOWN
    protocol, family, local, peer = match.groups()
    try:
        if address(local, family) == OUTSIDE:
            return OUTSIDE
        if peer in ("*:*", "*.*") and (protocol == "udp" or state == "Listen"):
            return LOCAL  # Bound to loopback with no peer, so it can reach only this computer.
        return address(peer, family)
    except ValueError:
        return UNKNOWN


def sockets(raw, processes):
    """Yield role, transient socket identity, scope, state and byte counters."""
    rows = csv.reader(raw.splitlines(), strict=True)
    header = next(rows, [])
    if not header or header[0] or header[-1] or sorted(header[1:-1]) != sorted(COLUMNS):
        raise Unavailable("Unrecognised nettop columns.")
    pid = None
    for row in rows:
        if len(row) != len(header) or row[-1]:
            raise Unavailable("An incomplete nettop row was returned.")
        label = row[0]
        if "<->" not in label:
            _, dot, suffix = label.rpartition(".")
            if not dot or not suffix.isdecimal() or int(suffix) not in processes:
                raise Unavailable("A socket could not be attributed to the selected processes.")
            pid = int(suffix)
            continue
        if pid is None:
            raise Unavailable("A socket has no process identifier.")
        role, born = processes[pid]
        state, incoming, outgoing = (row[header.index(c)] for c in COLUMNS[1:])
        scope = category(label, state)
        if state == "Listen" and incoming == outgoing == "":
            counts = (0, 0)
        elif state in CLOSING and label.startswith("tcp") and incoming == outgoing == "":
            # A terminal TCP record can retain its endpoints without counters.
            # Missing final counts do not mean either counter fell to zero.
            counts = None
        elif incoming.isdecimal() and outgoing.isdecimal():
            counts = (int(incoming), int(outgoing))
        else:
            counts = (0, 0)
            scope = UNKNOWN if scope == LOCAL else scope
        yield role, (pid, born, label), scope, state, counts


class Observation:
    def __init__(self):
        self.started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.samples = 0
        self.roots = None
        self.previous = {}
        self.roles = Counter()
        self.scopes = {scope: Counter(observations=0, bytes_in=0, bytes_out=0)
                       for scope in (LOCAL, OUTSIDE, UNKNOWN)}
        self.issues = set()
        self.last = self.longest_gap = 0.0
        self.first_outside = None
        self.activity = {}
        self.closed_without_counts = 0

    def record(self, elapsed, processes, raw):
        roots = {pid: item for pid, item in processes.items() if item[0] in ROLES}
        if self.roots is not None and self.roots != roots:
            raise Unavailable("The running stack changed during measurement.")
        self.roots = roots
        self.longest_gap = max(self.longest_gap, elapsed - self.last)
        self.last = elapsed
        listeners, current = set(), {}
        for role, key, scope, state, counts in sockets(raw, processes):
            if state == "Listen":
                listeners.add(role)
            if scope == OUTSIDE and self.first_outside is None:
                self.first_outside = {"role": role, "seconds": round(elapsed, 3), "listener": state == "Listen"}
            totals = self.scopes[scope]
            totals["observations"] += 1
            if key in current:
                self.issues.add("Some sockets could not be distinguished.")
            if counts is None:
                self.closed_without_counts += 1
                current[key] = self.previous.get(key, (0, 0))
                continue
            current[key] = counts
            if self.samples:
                prior = self.previous.get(key, (0, 0))
                for field, new, old in zip(("bytes_in", "bytes_out"), counts, prior):
                    if new < old:
                        self.issues.add("A socket counter reset between samples.")
                    if new > old:
                        totals[field] += new - old
                        activity = self.activity.setdefault(role, {
                            "first_change_seconds": round(elapsed, 3), "bytes_in": 0, "bytes_out": 0,
                        })
                        activity[field] += new - old
                        activity["last_change_seconds"] = round(elapsed, 3)
        if not {"app", "ollama"} <= listeners:
            self.issues.add("An app or model listener was missing from a snapshot.")
        self.roles.update(role for role, _ in processes.values())
        self.previous = current
        self.samples += 1

    def report(self):
        if self.samples < 2:
            self.issues.add("Fewer than two snapshots completed.")
        if self.scopes[UNKNOWN]["observations"]:
            self.issues.add("Some socket details could not be classified.")
        if self.longest_gap > 2:
            self.issues.add("A sampling gap exceeded two seconds.")
        if not any(t["bytes_in"] or t["bytes_out"] for t in self.scopes.values()):
            self.issues.add("No traffic was measured. Run a model-backed task during observation.")
        elif "ollama" not in self.activity:
            self.issues.add("No change in model server counters was observed.")
        if self.first_outside:
            verdict, code = "NON_LOOPBACK_OBSERVED", 1
        elif self.issues:
            verdict, code = "INCONCLUSIVE", 2
        else:
            verdict, code = "ONLY_LOOPBACK_OBSERVED", 0
        return {
            "verdict": verdict, "issues": sorted(self.issues), "started_utc": self.started,
            "samples": self.samples, "through_seconds": round(self.last, 3),
            "longest_gap_seconds": round(self.longest_gap, 3),
            "closed_without_counts": self.closed_without_counts,
            "process_samples": dict(self.roles), "socket_samples": self.scopes,
            "traffic_by_role": self.activity, "first_non_loopback": self.first_outside,
            "method": "External macOS nettop TCP/UDP socket snapshots. Positive counter changes after the initial sample.",
            "limits": "No packet capture. Short connections or helpers may be missed. Both ends may be counted. "
                      "A non-loopback bind need not transmit. Browser, local relays and unrelated processes are excluded.",
        }, code


def measure(seconds):
    observation = Observation()
    start = time.monotonic()
    try:
        while True:
            processes = targets()
            raw = snapshot(processes)
            elapsed = time.monotonic() - start
            observation.record(elapsed, processes, raw)
            if observation.samples == 1:
                print("Watching Workbench. Start the job now. Press Ctrl-C to finish early.", file=sys.stderr, flush=True)
            if elapsed >= seconds:
                break
            time.sleep(min(0.25, seconds - elapsed))
    except KeyboardInterrupt:
        pass
    except Unavailable as exc:
        observation.issues.add(str(exc))
    except (csv.Error, ValueError, psutil.Error, OSError, subprocess.SubprocessError):
        observation.issues.add("Process or network details became unavailable.")
    return observation.report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--output", type=Path, help="Save the same JSON in a new file.")
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error("--seconds must be positive")
    report, code = measure(args.seconds)
    body = json.dumps(report, indent=2) + "\n"
    print(body, end="")
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(body)
        except OSError:
            parser.error("Cannot create the report. Choose a new file inside a writable directory.")
    return code


if __name__ == "__main__":
    sys.exit(main())
