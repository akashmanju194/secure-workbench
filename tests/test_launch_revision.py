"""Test-run identity must distinguish work in progress and a committed checkout."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from server.launch import test_revision as revision


class TestRevision(unittest.TestCase):
    def test_local_commit_untracked_and_modified_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual("unknown", revision(root))
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            git("init", "-q")
            target = root / "fixture"
            target.write_text("Invented example")
            git("add", "fixture")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-qm", "Record an invented fixture")
            saved = git("rev-parse", "HEAD")
            self.assertEqual(saved, revision(root))
            target.write_text("Changed")
            self.assertEqual(saved + "-dirty", revision(root))
            target.write_text("Invented example")
            (root / "extra").write_text("Also new")
            self.assertEqual(saved + "-dirty", revision(root))
