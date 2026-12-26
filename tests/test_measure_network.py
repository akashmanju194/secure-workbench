"""The external observer must distinguish unseen, local and non-local sockets."""

import json
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

from scripts import measure_network as watch


# Invented process labels and nettop CSV records. No outside connection is made.
PIDS = {11: ("app", 1), 12: ("ollama", 2), 13: ("runner", 3)}
SAMPLE = """,interface,state,bytes_in,bytes_out,
Python.11,,,0,0,
tcp4 127.0.0.1:8080<->*:*,lo0,Listen,,,
ollama.12,,,0,0,
tcp6 ::1.11435<->*.*,lo0,Listen,,,
"""
FLOW = "tcp4 127.0.0.1:11435<->127.0.0.1:5000,lo0,Established,{},{},\n"


class MeasureTests(unittest.TestCase):
    def test_ipv6_and_mapped_loopback(self):
        for name in ["tcp6 ::1.5<->::1.9", "udp6 ::ffff:127.0.0.1.999<->::ffff:7f00:1.4",
                     "tcp4 127.0.0.2:123<->127.0.0.3:3000"]:
            self.assertEqual(watch.LOCAL, watch.category(name, "Established"))

    def test_local_label_does_not_hide_a_remote_peer_or_wildcard_listener(self):
        for label in ["tcp4 127.0.0.1:8080<->192.0.2.13:443", "udp6 ::1.506<->2001:db8::7.4",
                      "tcp4 *:8000<->*:*", "tcp6 *.600<->*.*", "tcp4 192.168.0.2:1<->127.0.0.1:2"]:
            self.assertEqual(watch.OUTSIDE, watch.category(label, "Listen"))
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE)
        obs.record(.3, {**PIDS, 15: ("ollama_helper", 4)}, SAMPLE + "Local.15,,,0,5000,\n"
                   "tcp4 127.0.0.1:8080<->192.0.2.13:443,lo0,Established,0,5000,\n")
        report, status = obs.report()
        self.assertEqual(1, status)
        self.assertEqual(5000, report["socket_samples"][watch.OUTSIDE]["bytes_out"])
        self.assertEqual("ollama_helper", report["first_non_loopback"]["role"])
        self.assertNotIn("192.0.2.13", json.dumps(report))
        self.assertNotIn("Local.15", json.dumps(report))

    def test_listeners_or_historical_traffic_alone_inconclusive(self):
        for raw in [SAMPLE, SAMPLE + FLOW.format(70, 1)]:
            obs = watch.Observation()
            obs.record(0, PIDS, raw)
            obs.record(1, PIDS, raw)
            self.assertEqual(2, obs.report()[1])

    def test_multiple_snapshots_do_not_recount_connections(self):
        obs = watch.Observation()
        for n, size in enumerate([2, 50, 50, 57]):
            obs.record(n, PIDS, SAMPLE + FLOW.format(size, 15))
        report, status = obs.report()
        self.assertEqual(0, status)
        self.assertEqual(55, report["socket_samples"][watch.LOCAL]["bytes_in"])
        self.assertEqual(0, report["socket_samples"][watch.LOCAL]["bytes_out"])
        self.assertEqual(55, report["traffic_by_role"]["ollama"]["bytes_in"])
        self.assertEqual(4, report["process_samples"]["runner"])

    def test_closed_tcp_rows_have_endpoints_but_can_lack_counters(self):
        closed = FLOW.replace("Established", "Closed").format("", "")
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE)
        obs.record(.3, PIDS, SAMPLE + FLOW.format(25, 4))
        obs.record(.6, PIDS, SAMPLE + closed)
        obs.record(.9, PIDS, SAMPLE + FLOW.format(25, 4))
        report, status = obs.report()
        self.assertEqual(0, status)
        self.assertEqual(1, report["closed_without_counts"])
        self.assertEqual(25, report["traffic_by_role"]["ollama"]["bytes_in"])
        obs.record(1.2, PIDS, SAMPLE + closed.replace("127.0.0.1:5000", "192.0.2.3:5000"))
        self.assertEqual(1, obs.report()[1])

    def test_real_closing_rows_keep_their_last_counts_and_their_address(self):
        # Rows as nettop printed them on the demo Mac during a real Ask documents job, with invented ports.
        open_row = "tcp4 127.0.0.1:60898<->127.0.0.1:60899,lo0,Established,{},{},\n"
        closed_row = "tcp4 127.0.0.1:60898<->127.0.0.1:60899,lo0,Closed,,,\n"
        waiting_row = "tcp4 127.0.0.1:60899<->127.0.0.1:60898,lo0,TimeWait,339,22073,\n"
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE + FLOW.format(4, 3) + open_row.format(300, 22000))
        obs.record(.3, PIDS, SAMPLE + FLOW.format(9, 3) + open_row.format(339, 22073))
        obs.record(.6, PIDS, SAMPLE + FLOW.format(9, 3) + closed_row + waiting_row)
        obs.record(.9, PIDS, SAMPLE + FLOW.format(9, 3) + closed_row + waiting_row.replace("TimeWait", "FinWait2").replace("339,22073", ","))
        obs.record(1.2, PIDS, SAMPLE + FLOW.format(9, 3) + "tcp4 127.0.0.1:11435<->127.0.0.1:49771,lo0,Closed,,,\n")
        report, status = obs.report()
        self.assertEqual((0, []), (status, report["issues"]), report)
        self.assertEqual(0, report["socket_samples"][watch.UNKNOWN]["observations"])
        self.assertEqual(5 + 39 + 339, report["socket_samples"][watch.LOCAL]["bytes_in"])

    def test_a_counter_reset_needs_both_counts_and_a_lower_one(self):
        row = "tcp4 127.0.0.1:60898<->127.0.0.1:60899,lo0,{},{},{},\n"
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE + row.format("Established", 300, 22000))
        obs.record(.3, PIDS, SAMPLE + row.format("Closed", "", ""))
        self.assertNotIn("A socket counter reset between samples.", obs.report()[0]["issues"])
        obs.record(.6, PIDS, SAMPLE + row.format("TimeWait", 10, 22000))
        self.assertIn("A socket counter reset between samples.", obs.report()[0]["issues"])

    def test_a_udp_socket_bound_to_loopback_with_no_peer_is_loopback(self):
        for label in ["udp4 127.0.0.1:52011<->*:*", "udp6 ::1.52011<->*.*"]:
            self.assertEqual(watch.LOCAL, watch.category(label, ""))
        for label in ["udp4 *:52011<->*:*", "udp4 192.168.0.2:52011<->*:*", "udp4 127.0.0.1:52011<->192.0.2.8:53"]:
            self.assertEqual(watch.OUTSIDE, watch.category(label, ""))
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE + FLOW.format(4, 3) + "udp4 127.0.0.1:52011<->*:*,lo0,,0,0,\n")
        obs.record(.3, PIDS, SAMPLE + FLOW.format(9, 3) + "udp4 127.0.0.1:52011<->*:*,lo0,,0,0,\n")
        self.assertEqual(0, obs.report()[1])

    def test_browser_activity_alone_cannot_verify_a_model_job(self):
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE)
        obs.record(.3, PIDS, SAMPLE.replace("ollama.12", FLOW.format(18, 1) + "ollama.12"))
        self.assertEqual(2, obs.report()[1])

    def test_unknown_and_incomplete_details_are_never_silent(self):
        for additional in ["udp4 127.0.0.1:8111<->*:*,lo0,,?,0,\n", "unknown<->unparsed,lo0,,1,1,\n",
                           "tcp4 127.0.0.1:1<->127.0.0.1:2,lo0,Established,,,\n",
                           "tcp4 127.0.0.1:1<->127.0.0.1:2,lo0,Established,?,1,\n"]:
            obs = watch.Observation()
            obs.record(0, PIDS, SAMPLE)
            obs.record(.5, PIDS, SAMPLE + FLOW.format(10, 2) + additional)
            self.assertEqual(2, obs.report()[1])
        for raw in ["", "wrong header", SAMPLE + "Other.999,,,1,1,\n", SAMPLE + "partial\n"]:
            with self.assertRaises(watch.Unavailable):
                list(watch.sockets(raw, PIDS))

    def test_missing_or_replaced_components(self):
        with patch.object(watch.confinement, "launcher_state", return_value={}):
            self.assertEqual(2, watch.measure(1)[1])
        obs = watch.Observation()
        obs.record(0, PIDS, SAMPLE)
        with self.assertRaises(watch.Unavailable):
            obs.record(1, {**PIDS, 12: ("ollama", 3)}, SAMPLE)

    def test_gap_reset_or_missing_listener_is_inconclusive_even_with_activity(self):
        for delay, raw in [(5, SAMPLE + FLOW.format(12, 4)), (.4, SAMPLE + FLOW.format(1, 5)),
                           (.4, SAMPLE.replace("Listen", "Other") + FLOW.format(12, 4))]:
            obs = watch.Observation()
            obs.record(0, PIDS, SAMPLE + FLOW.format(4, 3))
            obs.record(delay, PIDS, raw)
            self.assertEqual(2, obs.report()[1])

    @unittest.skipUnless(sys.platform == "darwin", "nettop is specific to macOS")
    def test_mac_reads_real_counters_for_an_isolated_loopback_socket(self):
        # A separate process owns the measured endpoint, so the test only sees that socket.
        client = """import socket, sys
with socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=10) as sock:
    sock.sendall(b'ready')
    sock.recv(1)
    sock.sendall(b'x' * 100)
    sock.recv(1)
"""
        with socket.socket() as listener:
            listener.settimeout(10)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with subprocess.Popen([sys.executable, "-I", "-S", "-c", client, str(listener.getsockname()[1])]) as child:
                sock, _ = listener.accept()
                with sock:
                    sock.settimeout(10)
                    processes = {child.pid: ("app_helper", 1)}
                    self.assertEqual(b"ready", sock.recv(5, socket.MSG_WAITALL))
                    first = list(watch.sockets(watch.snapshot(processes), processes))
                    sock.sendall(b"!")
                    self.assertEqual(100, len(sock.recv(100, socket.MSG_WAITALL)))
                    second = list(watch.sockets(watch.snapshot(processes), processes))
                    self.assertEqual([watch.LOCAL], [row[2] for row in second])
                    self.assertEqual(100, second[0][-1][1] - first[0][-1][1])


if __name__ == "__main__":
    unittest.main()
