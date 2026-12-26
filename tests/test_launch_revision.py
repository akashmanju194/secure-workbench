"""Test-run identity must distinguish work in progress and a committed checkout."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from server.launch import test_revision as revision


class TestRevision(unittest.TestCase):
    def test_offline_proof_uses_the_workspace_chosen_at_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.check_output(
                [sys.executable, "-c", "from scripts.prove_offline import WORKSPACE; print(WORKSPACE)"],
                cwd=Path(__file__).resolve().parents[1], text=True, env=dict(os.environ, WORKBENCH_WORKSPACE=folder))
            self.assertEqual(folder, result.strip())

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
