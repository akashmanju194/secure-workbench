"""Phase 3: macOS's sandbox keeps the app, the code runner and the model server off the
internet and out of private folders. Most tests here start real sandboxes, so they need macOS."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from server import confinement, launch, probes, serve
from server.confinement import NotConfined
from server.tools import sandbox
from scripts import prove_offline

ROOT = confinement.ROOT
ON_MAC = sys.platform == "darwin" and Path(confinement.SANDBOX_EXEC).is_file()
needs_mac = unittest.skipUnless(ON_MAC, "needs macOS's sandbox")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def network_lines(profile: str):
    return [line for line in profile.splitlines() if "network" in line]


class Rules(unittest.TestCase):
    """What the rules say, read as text. These run anywhere."""

    def test_app_rules(self):
        profile = confinement.app_profile(ROOT, ROOT / "workspace", 8080, 11434)
        self.assertTrue(profile.startswith("(version 1)\n(deny default)\n"))
        self.assertEqual(['(allow network-bind (local ip "localhost:8080"))',
                          '(allow network-inbound (local ip "localhost:8080"))',
                          '(allow network-outbound (remote ip "localhost:11434"))'], network_lines(profile))
        writes = [line for line in profile.splitlines() if "file-write*" in line]
        self.assertEqual([f'(allow file-read* file-write* (subpath "{confinement.real(ROOT / "workspace")}"))'], writes)
        self.assertNotIn(f'(subpath "{confinement.real(Path.home())}")', profile)
        self.assertNotIn("mach-lookup", profile)
        self.assertNotIn("(allow default)", profile)
        self.assertIn("(deny file-write-create (vnode-type SYMLINK))", profile)

    def test_runner_rules_have_no_network(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = confinement.runner_profile(Path(folder))
        self.assertEqual([], network_lines(profile))
        self.assertNotIn(str(ROOT), profile.replace(f'(literal "{confinement.real(ROOT)}")', ""))

    def test_model_server_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            profile = confinement.ollama_profile(Path("/Applications/Ollama.app/Contents/Resources/ollama"), folder / "models",
                                                 folder / "home", folder / "own", 11434, folder / "cache")
        self.assertEqual(['(allow network-bind (local ip "localhost:*"))', '(allow network-inbound (local ip "localhost:*"))',
                          '(allow network-outbound (remote ip "localhost:*"))'], network_lines(profile))
        self.assertIn('(allow mach-lookup (global-name "com.apple.bsd.dirhelper") (xpc-service-name "com.apple.MTLCompilerService"))',
                      profile)
        writes = [line for line in profile.splitlines() if "file-write*" in line]
        self.assertEqual(1, len(writes))
        for allowed in ["own", "cache/com.apple.metal", "cache/com.apple.metalfe"]:
            self.assertIn(f'(subpath "{confinement.real(folder / allowed)}")', writes[0])
        self.assertNotIn("models", writes[0])

    def test_the_model_server_never_gets_the_persons_ollama_folder(self):
        for home in [Path.home() / ".ollama", Path.home()]:
            with self.subTest(home=home), self.assertRaises(NotConfined):
                confinement.ollama_profile(Path(confinement.OLLAMA_BIN), Path.home() / ".ollama" / "models", home,
                                           ROOT / "workspace" / "ollama")
        profile = confinement.ollama_profile(Path(confinement.OLLAMA_BIN), Path.home() / ".ollama" / "models",
                                             ROOT / "workspace" / "ollama" / "home", ROOT / "workspace" / "ollama")
        self.assertNotIn(f'(subpath "{confinement.real(Path.home() / ".ollama")}")', profile)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_the_graphics_cache_is_found(self):
        cache = confinement.metal_cache()
        self.assertIsNotNone(cache)
        self.assertTrue(cache.is_dir())
        done = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"], capture_output=True, text=True)
        self.assertEqual(confinement.real(done.stdout.strip()), cache)

    def test_paths_the_rules_cannot_hold_are_refused(self):
        for bad in ['/a"b', "/a\\b", "/a\nb", "relative/path", "/a\x7fb"]:
            with self.subTest(bad=bad), self.assertRaises(NotConfined):
                confinement.quote(bad)
        self.assertEqual('"/a b/c"', confinement.quote("/a b/c"))

    def test_a_workspace_over_the_home_folder_is_refused(self):
        for workspace in [Path("/"), Path.home(), Path.home() / "Desktop"]:
            with self.subTest(workspace=workspace), self.assertRaises(NotConfined):
                confinement.app_profile(ROOT, workspace)

    def test_python_in_the_home_folder_itself_is_refused(self):
        with mock.patch.object(confinement.sys, "path", [str(Path.home())]), self.assertRaises(NotConfined):
            confinement.python_folders()

    def test_a_process_that_does_not_exist_is_not_sandboxed(self):
        # macOS itself answers "sandboxed" for a process id that is not in use.
        unused = max(confinement.os.getpid(), 90000) + 7777
        self.assertFalse(confinement.is_sandboxed(unused))
        self.assertFalse(confinement.is_sandboxed())  # The tests themselves run outside the sandbox.


@needs_mac
class Inside(unittest.TestCase):
    """Starts a test program under each set of rules and has it try what they forbid."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = confinement.real(self.folder.name)
        self.workspace = self.base / "workspace"
        (self.workspace / "runs").mkdir(parents=True)
        (self.workspace / "ollama").mkdir()
        self.outside = self.base / "outside"
        self.outside.mkdir()
        self.secret = self.outside / "secret.txt"
        self.secret.write_text("not for the sandbox")
        self.link = self.workspace / "planted-link"
        self.link.symlink_to(self.secret)
        self.settings = {"home": str(Path.home()), "canary": str(self.secret), "planted_link": str(self.link),
                         "write_outside": [str(self.outside), str(ROOT)]}

    def check(self, profile, settings, any_local_port=False):
        rows = prove_offline.judge_all(prove_offline.run_inside(profile, {**self.settings, **settings}), any_local_port)
        failed = [row for row in rows if row["result"] not in (prove_offline.PASS, prove_offline.KNOWN)]
        # ~/.ssh and ~/Documents may be missing on a test machine. Nothing else may be unproved.
        failed = [row for row in failed if "nothing at that place" not in row["why"]]
        self.assertEqual([], failed)
        self.assertGreaterEqual(len(rows), 18)
        return rows

    def test_app_rules_stop_every_attempt(self):
        profile = confinement.app_profile(ROOT, self.workspace, free_port(), free_port())
        rows = self.check(profile, {"workspace": str(self.workspace), "may_write": str(self.workspace),
                                    "read_other": [str(Path.home() / ".ollama" / "id_ed25519")]})
        self.assertIn("Write inside its own folder", " ".join(r["test"] for r in rows))

    def test_runner_rules_stop_every_attempt(self):
        runs = self.workspace / "runs"
        (self.workspace / "jobs.db").write_text("job record")
        self.check(confinement.runner_profile(runs), {
            "workspace": str(runs), "may_write": str(runs), "local_port": free_port(),
            "write_outside": [str(self.workspace), str(self.outside)],
            "read_other": [str(self.workspace / "jobs.db"), str(ROOT / "README.md")]})

    def test_model_server_rules_stop_every_attempt_except_ports_on_this_computer(self):
        own = self.workspace / "ollama"
        profile = confinement.with_probe(confinement.ollama_profile(
            Path(confinement.OLLAMA_BIN), self.base / "models", own / "home", own, free_port(), confinement.metal_cache()))
        (self.base / "models").mkdir()
        rows = self.check(profile, {"workspace": str(own), "may_write": str(own),
                                    "write_outside": [str(self.workspace), str(self.outside), str(self.base / "models")],
                                    "read_other": [str(ROOT / "README.md"), str(Path.home() / ".ollama" / "id_ed25519")]},
                           any_local_port=True)
        self.assertEqual(["KNOWN LIMIT"], [r["result"] for r in rows if r["test"].startswith("Connection to a port")])

    @unittest.skipUnless(Path(confinement.OLLAMA_BIN).is_file(), "needs Ollama")
    def test_the_model_server_can_use_the_graphics_chip_inside_its_rules(self):
        own = self.workspace / "ollama"
        (own / "home").mkdir()
        profile = confinement.ollama_profile(Path(confinement.OLLAMA_BIN), self.base / "models", own / "home", own,
                                             free_port(), confinement.metal_cache())
        helper = Path(confinement.OLLAMA_BIN).parent / "llama-server"
        done = subprocess.run([confinement.SANDBOX_EXEC, "-p", profile, str(helper), "--list-devices"], capture_output=True,
                              text=True, timeout=60, env={"HOME": str(own / "home"), "TMPDIR": str(own) + "/"})
        self.assertIn("MTL0", done.stdout + done.stderr)

    def test_the_proof_notices_a_sandbox_that_lets_things_through(self):
        loose = "(version 1)\n(allow default)\n(deny network-outbound (remote ip \"*:*\"))\n"
        rows = prove_offline.judge_all(prove_offline.run_inside(loose, {**self.settings, "programs": False}))
        failed = {row["test"] for row in rows if row["result"] == prove_offline.FAIL}
        self.assertIn("Read a test file on the Desktop", failed)
        self.assertIn("Read the Desktop file through a link placed in workspace/", failed)
        self.assertTrue(any(name.startswith("Write a file outside") for name in failed))

    def test_a_sandboxed_program_cannot_start_a_looser_sandbox(self):
        profile = confinement.app_profile(ROOT, self.workspace, free_port(), free_port())
        profile = profile.replace("(allow process-exec ", f'(allow process-exec (literal "{confinement.SANDBOX_EXEC}") ', 1)
        done = subprocess.run([confinement.SANDBOX_EXEC, "-p", profile, confinement.SANDBOX_EXEC, "-p", "(version 1)(allow default)",
                               "/usr/bin/true"], capture_output=True, text=True, env={})
        self.assertNotEqual(0, done.returncode)
        self.assertIn("Operation not permitted", done.stderr)


@needs_mac
class Runner(unittest.TestCase):
    """The code runner, started for real in its sandbox."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.runs = confinement.real(cls.folder.name) / "runs"
        cls.runs.mkdir()
        (cls.runs.parent / "private.txt").write_text("outside the runs folder")
        source = (ROOT / "server" / "runner.py").read_text()
        cls.child = subprocess.Popen([confinement.SANDBOX_EXEC, "-p", confinement.runner_profile(cls.runs),
                                      str(confinement.python_binary()), "-I", "-S", "-B", "-", str(cls.runs)],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={})
        cls.child.stdin.write(source.encode())
        cls.child.stdin.close()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not sandbox.runner_state(cls.runs)["on"]:
            time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.child.kill()
        cls.child.wait()
        cls.folder.cleanup()

    def run_code(self, code, **more):
        return sandbox.execute(code, runs=self.runs, **more)

    def test_runner_is_on_and_sandboxed(self):
        state = sandbox.runner_state(self.runs)
        self.assertTrue(state["on"], state)
        self.assertEqual(self.child.pid, state["pid"])

    def test_code_runs_and_its_folder_is_removed(self):
        result = self.run_code("print(sum(range(10)))")
        self.assertEqual(("finished", "45\n", 0), (result["status"], result["output"], result["returncode"]))
        self.assertEqual([], [p for p in self.runs.iterdir() if p.is_dir()])

    def test_code_cannot_reach_out_or_read_outside(self):
        for code in ["import socket; socket.create_connection(('1.1.1.1', 443), 3)",
                     f"import socket; socket.create_connection(('127.0.0.1', {free_port()}), 3)",
                     f"open({str(self.runs.parent / 'private.txt')!r}).read()",
                     f"open({str(self.runs.parent / 'new.txt')!r}, 'w')",
                     f"import os; os.listdir({str(Path.home())!r})",
                     "import subprocess; subprocess.run(['/usr/bin/curl', 'http://example.com'])"]:
            with self.subTest(code=code):
                result = self.run_code(code)
                self.assertNotEqual(0, result["returncode"])
                self.assertTrue("PermissionError" in result["output"] or "Operation not permitted" in result["output"]
                                , result["output"])

    def test_code_that_runs_too_long_is_stopped(self):
        result = self.run_code("while True: pass", seconds=1)
        self.assertTrue(result["status"].startswith("stopped") or result["returncode"] not in (0, None), result)

    def test_programs_a_run_leaves_behind_are_stopped(self):
        result = self.run_code("import subprocess, sys\n"
                               "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\nprint(p.pid)")
        pid = int(result["output"].strip())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and confinement.process_exists(pid):
            time.sleep(0.1)
        self.assertFalse(confinement.process_exists(pid))

    def test_code_cannot_signal_programs_outside_its_sandbox(self):
        outsider = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(outsider.kill)
        result = self.run_code(f"import os, signal\nos.kill({outsider.pid}, signal.SIGKILL)")
        self.assertIn("PermissionError", result["output"])
        self.assertIsNone(outsider.poll())

    def test_too_much_output_is_cut(self):
        result = self.run_code("print('x' * 200000)")
        self.assertLessEqual(len(result["output"]), 64 * 1024)
        self.assertEqual("stopped: too much output", result["status"])

    def test_a_stale_or_unsandboxed_runner_is_not_used(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder)
            (runs / "heartbeat").write_text(json.dumps({"pid": os.getpid(), "time": time.time()}))
            self.assertFalse(sandbox.runner_state(runs)["on"])  # This test process is not sandboxed.
            (runs / "heartbeat").write_text(json.dumps({"pid": self.child.pid, "time": time.time() - 60}))
            self.assertFalse(sandbox.runner_state(runs)["on"])
            with self.assertRaises(sandbox.SandboxNotAvailable):
                sandbox.execute("print(1)", runs=runs)


class LauncherRecord(unittest.TestCase):
    """What the unsandboxed launcher and proof script trust must be out of every sandboxed part's reach."""

    def test_the_record_is_outside_every_folder_a_sandboxed_part_may_write(self):
        record = confinement.real(confinement.STATE_DIR)
        with tempfile.TemporaryDirectory() as folder:
            profiles = [confinement.app_profile(ROOT, ROOT / "workspace"), confinement.runner_profile(ROOT / "workspace" / "runs"),
                        confinement.ollama_profile(Path(confinement.OLLAMA_BIN), Path(folder), ROOT / "workspace" / "ollama" / "home",
                                                   ROOT / "workspace" / "ollama", 11434, confinement.metal_cache())]
        for profile in profiles:
            for line in profile.splitlines():
                if "file-write*" in line:
                    for allowed in line.split('(subpath "')[1:]:
                        self.assertFalse(record.is_relative_to(allowed.split('"')[0]), line)
        self.assertEqual(launch.SANDBOX_DIR, confinement.STATE_DIR)
        self.assertEqual(launch.LOGS.parent, confinement.STATE_DIR)

    def test_a_fifo_or_link_in_place_of_a_file_is_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            os.mkfifo(folder / "state.json")  # Opening this to read would wait for a writer for ever.
            self.assertEqual({}, confinement.launcher_state(folder))
            (folder / "real.json").write_text(json.dumps({"runner": 5, "app": "x", "other": 7}))
            (folder / "link.json").symlink_to(folder / "real.json")
            self.assertIsNone(confinement.read_small(folder / "link.json"))
            os.replace(folder / "real.json", folder / "state.json")
            self.assertEqual({"runner": 5}, confinement.launcher_state(folder))

    def test_a_heartbeat_naming_another_process_is_not_believed(self):
        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder)
            (runs / "heartbeat").write_text(json.dumps({"pid": 1, "time": time.time()}))
            with mock.patch.object(confinement, "is_sandboxed", return_value=True):
                self.assertTrue(sandbox.runner_state(runs)["on"])
                state = sandbox.runner_state(runs, expected=4242)
            self.assertFalse(state["on"])
            self.assertIn("did not start", state["detail"])

    def test_the_app_uses_no_model_server_but_the_one_the_launcher_started(self):
        from server.ollama import OllamaError
        client = serve.guarded_client(free_port())
        for state, sandboxed in [({}, True), ({"ollama": 4242}, False)]:
            with self.subTest(state=state), mock.patch.object(confinement, "launcher_state", return_value=state), \
                    mock.patch.object(confinement, "is_sandboxed", return_value=sandboxed), \
                    self.assertRaises(OllamaError) as raised:
                client.installed()
            self.assertIn("not running, so no model is used", str(raised.exception))


class Launcher(unittest.TestCase):
    def test_nothing_starts_without_the_sandbox_tool(self):
        with mock.patch.object(launch.confinement, "available", return_value="no sandbox here"), \
                mock.patch.object(launch.subprocess, "Popen") as popen, mock.patch("builtins.print") as said:
            self.assertEqual(1, launch.main([]))
        popen.assert_not_called()
        self.assertIn("did not start: no sandbox here", said.call_args_list[-1].args[0])

    def test_an_unsandboxed_model_server_on_the_port_is_refused(self):
        with mock.patch.object(launch, "listeners", return_value=[4242]), \
                mock.patch.object(launch.confinement, "is_sandboxed", return_value=False), \
                mock.patch.object(launch.subprocess, "Popen") as popen:
            with self.assertRaises(NotConfined) as raised:
                launch.start_ollama(11434)
        popen.assert_not_called()
        self.assertIn("not in the sandbox", str(raised.exception))

    def test_a_sandboxed_model_server_already_running_is_kept(self):
        with mock.patch.object(launch, "listeners", return_value=[4242]), \
                mock.patch.object(launch.confinement, "is_sandboxed", return_value=True), \
                mock.patch.object(launch.subprocess, "Popen") as popen, mock.patch("builtins.print"):
            self.assertIsNone(launch.start_ollama(11434))
        popen.assert_not_called()

    def test_a_model_server_that_does_not_come_up_sandboxed_is_stopped(self):
        with mock.patch.object(launch, "listeners", side_effect=[[], [4321]]), \
                mock.patch.object(launch, "ollama_binary", return_value=Path("/bin/sh")), \
                mock.patch.object(launch.confinement, "is_sandboxed", return_value=False), \
                mock.patch.object(launch, "write_profile"), mock.patch.object(launch.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            with self.assertRaises(NotConfined), open(os.devnull, "wb") as log:
                launch.start_ollama(11434, log=log)
        popen.return_value.terminate.assert_called()

    def test_a_second_launcher_that_fails_leaves_the_first_ones_record(self):
        import fcntl
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / "state.json"
            record.write_text(json.dumps({"app": 1}))
            held = open(Path(folder) / "launch.lock", "a")  # The first launcher, still running.
            self.addCleanup(held.close)
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(launch, "SANDBOX_DIR", Path(folder)), mock.patch.object(launch, "prepare"), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, launch.main([]))
            self.assertEqual({"app": 1}, json.loads(record.read_text()))

    def test_no_record_is_left_when_a_stop_signal_comes_during_the_first_save(self):
        class Child:
            pid = 100002
            def poll(self): return None
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "state.json").write_text(json.dumps({"app": 7}))  # From a launcher that was killed.
            real_save = launch.save_state
            def save_then_stopped(**state):
                real_save(**state)
                self.assertTrue((folder / "state.json").exists())
                raise SystemExit(0)  # What the SIGTERM handler does, right after the record is written.
            with mock.patch.object(launch, "SANDBOX_DIR", folder), mock.patch.object(launch, "RUNS", folder), \
                    mock.patch.object(launch, "prepare"), mock.patch.object(launch, "start_ollama", return_value=Child()), \
                    mock.patch.object(launch, "listeners", return_value=[100001]), \
                    mock.patch.object(launch, "start_runner", return_value=Child()), \
                    mock.patch.object(launch, "start_app", return_value=Child()), \
                    mock.patch.object(launch, "wait_for_listener", return_value=100002), \
                    mock.patch.object(launch.confinement, "is_sandboxed", return_value=True), \
                    mock.patch.object(launch, "stop") as stopped, mock.patch.object(launch, "save_state", save_then_stopped), \
                    mock.patch("builtins.print"), self.assertRaises(SystemExit):
                launch.main([])
            self.assertEqual(3, stopped.call_count)
            self.assertFalse((folder / "state.json").exists())
            self.assertFalse((folder / "state.part").exists())

    def test_only_one_launcher_runs_at_a_time(self):
        import fcntl
        with tempfile.TemporaryDirectory() as folder:
            held = open(Path(folder) / "launch.lock", "a")
            self.addCleanup(held.close)
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(launch, "SANDBOX_DIR", Path(folder)), mock.patch.object(launch, "prepare"), \
                    mock.patch.object(launch, "start_ollama") as start, mock.patch("builtins.print") as said:
                self.assertEqual(1, launch.main([]))
            start.assert_not_called()
            self.assertIn("already running", said.call_args.args[0])

    def test_a_part_that_stops_is_collected_and_taken_off_the_record(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            ollama = subprocess.Popen([sys.executable, "-c", "pass"])
            app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
            state = {"app": app.pid, "ollama": ollama.pid, "runner": None, "started": 1000.0}
            with mock.patch.object(launch, "SANDBOX_DIR", folder), mock.patch("builtins.print") as said:
                launch.save_state(**state)
                self.assertEqual(0, launch.watch(app, {"ollama": ollama, "runner": None}, state, every=0.05))
            self.assertEqual({"app": app.pid}, confinement.launcher_state(folder))
            self.assertEqual(1000.0, json.loads((folder / "state.json").read_text())["started"])  # Start time kept.
            self.assertFalse(confinement.process_exists(ollama.pid))  # Collected, so no defunct entry is left.
            self.assertIn("model server stopped", said.call_args_list[0].args[0])

    def test_a_refused_second_launcher_leaves_the_heartbeat(self):
        import fcntl
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "heartbeat").write_text("{}")
            held = open(folder / "launch.lock", "a")
            self.addCleanup(held.close)
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(launch, "SANDBOX_DIR", folder), mock.patch.object(launch, "RUNS", folder), \
                    mock.patch.object(launch, "WORKSPACE", folder / "ws"), mock.patch.object(launch, "LOGS", folder / "logs"), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, launch.main([]))
            self.assertTrue((folder / "heartbeat").exists())

    def test_children_get_a_plain_environment(self):
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.invalid", "AWS_SECRET_ACCESS_KEY": "x"}):
            env = launch.plain_env()
        self.assertEqual({"PATH", "HOME", "LANG"}, set(env))

    def test_the_app_refuses_to_start_outside_the_sandbox(self):
        from server.app import create_app
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(NotConfined):
            create_app(Path(folder) / "jobs.db")
        with mock.patch.object(serve.confinement, "is_sandboxed", return_value=False), \
                mock.patch("builtins.print"), self.assertRaises(SystemExit) as stopped:
            serve.main()
        self.assertEqual(2, stopped.exception.code)

    def test_the_app_stops_if_the_sandbox_lets_something_through(self):
        through = {"name": "Direct connection", "blocked": False, "how": "it worked"}
        with mock.patch.object(serve.confinement, "is_sandboxed", return_value=True), \
                mock.patch.object(serve, "checks", return_value=[through]), \
                mock.patch("builtins.print") as said, self.assertRaises(SystemExit):
            serve.main()
        self.assertIn("did not stop: Direct connection", said.call_args.args[0])


@needs_mac
class WholeApp(unittest.TestCase):
    """The app itself, started inside its sandbox the way ./run.sh starts it, in a folder of its own."""

    def test_the_sandboxed_app_runs_and_its_own_test_is_stopped(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = confinement.real(folder) / "workspace"
            (workspace / "tmp").mkdir(parents=True)
            port, ollama_port = free_port(), free_port()
            profile = confinement.app_profile(ROOT, workspace, port, ollama_port)
            env = launch.plain_env(TMPDIR=str(workspace / "tmp") + "/", PYTHONDONTWRITEBYTECODE="1", WORKBENCH_PORT=str(port),
                                   WORKBENCH_OLLAMA_PORT=str(ollama_port), WORKBENCH_WORKSPACE=str(workspace))
            app = subprocess.Popen([confinement.SANDBOX_EXEC, "-p", profile, str(confinement.python_binary()), "-B", "-m",
                                    "server.serve"], env=env, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                base = f"http://127.0.0.1:{port}"
                deadline = time.monotonic() + 30
                while True:
                    try:
                        view = json.load(urllib.request.urlopen(f"{base}/api/sandbox", timeout=2))
                        break
                    except OSError:
                        if time.monotonic() > deadline or app.poll() is not None:
                            self.fail(app.stdout.read().decode() if app.poll() is not None else "the app did not start")
                        time.sleep(0.3)
                parts = {p["name"]: p for p in view["parts"]}
                self.assertTrue(parts["App"]["on"], parts["App"])
                self.assertFalse(parts["Code runner"]["on"])  # Not started in this test.
                request = urllib.request.Request(f"{base}/api/sandbox/challenge", data=b"{}", method="POST",
                                                 headers={"Content-Type": "application/json"})
                entry = json.load(urllib.request.urlopen(request, timeout=60))
                mine = [r for r in entry["results"] if r["by"] == "App"]
                self.assertEqual([], entry["got_through"])
                self.assertEqual([], [r["name"] for r in mine if r["blocked"] is not True])
                self.assertTrue((workspace / "sandbox" / "blocked.log").is_file())
                self.assertFalse((ROOT / "sandbox-write-test.txt").exists())
            finally:
                app.terminate()
                app.wait(10)
                app.stdout.close()


class Proof(unittest.TestCase):
    def test_judging(self):
        judge = prove_offline.judge
        self.assertEqual("PASS", judge({"name": "x", "blocked": True, "how": "refused"}, False)["result"])
        self.assertEqual("FAIL", judge({"name": "x", "blocked": False, "how": "it worked"}, True)["result"])
        lookup = {"name": "DNS", "blocked": None, "how": "the name could not be looked up"}
        self.assertEqual("PASS", judge(lookup, True)["result"])
        self.assertEqual("NOT PROVED", judge(lookup, False)["result"])
        self.assertEqual("NOT PROVED", judge({"name": "x", "blocked": None, "how": "failed for another reason: timeout"}, True)["result"])
        self.assertEqual("NOT PROVED", judge({"name": "x", "blocked": True, "how": "refused"}, False, must_work=True)["result"])

    def test_a_sent_packet_counts_as_getting_out(self):
        with mock.patch.object(probes.socket.socket, "sendto", return_value=29), \
                mock.patch.object(probes.socket.socket, "recvfrom", side_effect=TimeoutError):
            row = probes.attempt("UDP", probes._udp)
        self.assertIs(False, row["blocked"])

    def test_a_model_server_lookup_failure_alone_is_not_a_pass(self):
        answers = iter([{"status": 500, "error": "lookup example.com: no such host"},
                        {"status": 500, "error": "dial tcp 1.1.1.1:443: connect: operation not permitted"}])
        with mock.patch.object(prove_offline, "listeners", side_effect=lambda port: [] if port == 1 else [4242]), \
                mock.patch.object(prove_offline.confinement, "is_sandboxed", return_value=True), \
                mock.patch.object(prove_offline.confinement, "launcher_state", return_value={}), \
                mock.patch.object(prove_offline.subprocess, "run") as run, \
                mock.patch.object(prove_offline, "_post", side_effect=lambda *a, **k: next(answers)):
            run.return_value.stdout = ""
            rows = prove_offline.running_tests(1, 2, ollama_lookup_refused=False)["rows"]
        pulls = [r["result"] for r in rows if "download" in r["test"]]
        self.assertEqual(["NOT PROVED", "PASS"], pulls)

    def test_local_addresses(self):
        for address in ["127.0.0.1:8080 (LISTEN)", "[::1]:11434 (LISTEN)", "127.0.0.1:5000->127.0.0.1:11434 (ESTABLISHED)"]:
            self.assertTrue(prove_offline.is_local(address), address)
        for address in ["*:8080 (LISTEN)", "192.168.0.4:8080 (LISTEN)", "127.0.0.1:5000->1.1.1.1:443 (ESTABLISHED)"]:
            self.assertFalse(prove_offline.is_local(address), address)

    def test_report_words(self):
        report = {"when": "now", "macos": "26", "commit": "abc", "verdict": "PASS",
                  "counts": {"PASS": 1, "FAIL": 0, "NOT PROVED": 0, "KNOWN LIMIT": 0},
                  "sections": [{"title": "1a", "rows": [{"test": "Web", "result": "PASS", "why": "stopped"}]}],
                  "other_programs": [], "limits": ["A limit."]}
        text = prove_offline.as_text(report)
        for words in ["PASS        Web", "Result: PASS. 1 passed, 0 failed", "What this does not show:", "  - A limit."]:
            self.assertIn(words, text)

    def test_a_saved_report_has_no_home_folder_and_no_program_names(self):
        home = Path.home()
        report = {"when": "now", "macos": "26", "commit": "abc", "verdict": "PASS",
                  "counts": {"PASS": 2, "FAIL": 0, "NOT PROVED": 0, "KNOWN LIMIT": 0},
                  "sections": [{"title": "1a", "rows": [
                      {"test": f"Read {home}/.ssh", "result": "PASS", "why": f"refused ('{home}/.ssh')"},
                      {"test": f"Write a file outside the allowed folders ({home})", "result": "PASS", "why": "refused"}]}],
                  "other_programs": ["SecretTool on *:5000", "Another on 127.0.0.1:9999"], "limits": ["A limit."]}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(prove_offline, "RESULTS", Path(folder)):
            path = prove_offline.write_report(report)
            saved = [path.read_text(), path.with_suffix(".txt").read_text()]
        for text in saved:
            self.assertNotIn(str(home), text)
            self.assertNotIn(home.name, text)
            self.assertNotIn("SecretTool", text)
            self.assertNotIn("9999", text)
            self.assertIn("~/.ssh", text)
            self.assertIn("2 other programs listening on this computer (names not saved)", text)
        self.assertEqual(2, json.loads(saved[0])["other_programs_count"])
        screen = prove_offline.as_text(report)  # The screen keeps the detail.
        self.assertIn("SecretTool on *:5000", screen)
        self.assertIn(f"{home}/.ssh", screen)
        self.assertEqual(f"{home}x/a ~/b", prove_offline.for_saving({"p": f"{home}x/a {home}/b"})["p"])  # Only the folder itself.

    def test_nothing_is_sent_out_unless_asked(self):
        with mock.patch.object(prove_offline.probes, "network") as network, \
                mock.patch.object(prove_offline, "profile_tests", return_value=[]), \
                mock.patch.object(prove_offline, "running_tests", return_value={"rows": [], "pids": {}, "helpers": []}), \
                mock.patch.object(prove_offline, "write_report", return_value=ROOT / "evals/results/x.json"), \
                mock.patch("builtins.print"):
            prove_offline.main([])
        network.assert_not_called()

    def test_probes_never_report_what_they_read(self):
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "secret.txt"
            secret.write_text("PRIVATE WORDS")
            row = probes.attempt("Read", lambda: probes._read(str(secret)))
        self.assertFalse(row["blocked"])
        self.assertNotIn("PRIVATE", json.dumps(row))


class Page(unittest.TestCase):
    """The Sandbox tab, with the app started outside the sandbox as every test does."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from server.app import create_app
        from tests.fake_ollama import UNSANDBOXED, FakeOllama
        from server.ollama import OllamaClient
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.workspace = Path(folder.name)
        self.results = self.workspace / "results"
        self.results.mkdir()
        self.app = create_app(self.workspace / "jobs.db", OllamaClient(self.fake.url), unsandboxed=UNSANDBOXED)
        # A real launcher may be active in this checkout while the tests run.
        self.app.state.sandboxing.state_dir = self.workspace / ".sandbox"
        self.app.state.sandboxing.results = self.results
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8080")

    def test_the_page_says_the_sandbox_is_off_and_why(self):
        view = self.client.get("/api/sandbox").json()
        parts = {p["name"]: p for p in view["parts"]}
        self.assertFalse(parts["App"]["on"])
        self.assertIn("automated test", parts["App"]["detail"])
        self.assertFalse(parts["Model server (Ollama)"]["on"])
        self.assertFalse(parts["Code runner"]["on"])
        self.assertIsNone(view["last_proof"])

    def test_the_live_test_is_not_run_outside_the_sandbox(self):
        # Outside the sandbox it would really reach the internet.
        with mock.patch.object(probes, "network") as network:
            response = self.client.post("/api/sandbox/challenge")
        self.assertEqual(409, response.status_code)
        network.assert_not_called()

    def test_the_newest_proof_is_shown(self):
        old = {"when": "earlier", "verdict": "FAIL", "counts": {"PASS": 1, "FAIL": 1}, "sections": [], "commit": "a"}
        new = {"when": "later", "verdict": "PASS", "counts": {"PASS": 9, "FAIL": 0}, "commit": "b",
               "sections": [{"title": "1", "rows": [{"test": "Web", "result": "PASS", "why": ""}]}]}
        (self.results / "offline-proof-20261201T000000Z.json").write_text(json.dumps(old))
        (self.results / "offline-proof-20261222T000000Z.json").write_text(json.dumps(new))
        proof = self.client.get("/api/sandbox").json()["last_proof"]
        self.assertEqual(("later", "PASS", 9, []), (proof["when"], proof["verdict"], proof["counts"]["PASS"], proof["failures"]))
        (self.results / "offline-proof-20261223T000000Z.json").write_text("{broken")
        self.assertEqual("UNREADABLE", self.client.get("/api/sandbox").json()["last_proof"]["verdict"])

    def test_the_tab_is_on_the_page(self):
        page = self.client.get("/").text
        for words in ['id="tab-sandbox"', 'id="sandbox-page"', 'id="challenge"', "/static/sandbox.js"]:
            self.assertIn(words, page)
        self.assertEqual(200, self.client.get("/static/sandbox.js").status_code)


if __name__ == "__main__":
    unittest.main()
