"""A damaged, missing or different model must not pass the check."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.check_models import PUBLISHED, check


class CheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Path(folder.name)
        (self.store / "blobs").mkdir()
        parts = [self.blob(b"config"), self.blob(b"weights")]
        self.published = json.dumps({"config": parts[0], "layers": [parts[1]]}).encode()
        parts.append({**self.blob(self.published), "mediaType": PUBLISHED})
        self.manifest = self.store / "manifests/registry.ollama.ai/library/tiny/1b"
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({"config": parts[0], "layers": [parts[1], parts[1], parts[2]]}))
        self.weights = self.store / "blobs" / parts[1]["digest"].replace(":", "-")

    def blob(self, data):
        digest = hashlib.sha256(data).hexdigest()
        (self.store / "blobs" / f"sha256-{digest}").write_bytes(data)
        return {"mediaType": "x", "digest": f"sha256:{digest}", "size": len(data)}

    def problems(self, **model):
        return " ".join(check({"id": "tiny:1b", **model}, self.store)["problems"])

    def test_whole_model_passes(self):
        found = check({"id": "tiny:1b"}, self.store)
        self.assertEqual(([], 3), (found["problems"], found["files"]))
        self.assertEqual(hashlib.sha256(self.published).hexdigest(), found["version"])
        self.assertEqual("", self.problems(exact_version=found["version"]))

    def test_file_dropped_from_the_local_list_is_still_missed(self):
        content = json.loads(self.manifest.read_text())
        content["layers"] = content["layers"][2:]
        self.manifest.write_text(json.dumps(content))
        self.assertIn("not the ones the publisher listed", self.problems())

    def test_swapped_weights_are_found(self):
        content = json.loads(self.manifest.read_text())
        content["layers"][:2] = [self.blob(b"other weights")]
        self.manifest.write_text(json.dumps(content))
        self.assertIn("not the ones the publisher listed", self.problems())

    def test_damaged_lists_are_reported_and_do_not_stop_the_check(self):
        digest = hashlib.sha256(self.published).hexdigest()
        (self.store / "blobs" / f"sha256-{digest}").write_text("{")
        self.assertIn("damaged", self.problems())
        self.manifest.write_text("[]")
        self.assertIn("damaged", self.problems())

    def test_files_in_each_other_s_place_are_found(self):
        content = json.loads(self.manifest.read_text())
        config, weights = content["config"], content["layers"][0]
        content["config"], content["layers"][:2] = weights, [config]
        self.manifest.write_text(json.dumps(content))
        self.assertIn("not the ones the publisher listed", self.problems())

    def test_damaged_entries_are_reported_and_do_not_stop_the_check(self):
        whole = self.manifest.read_text()
        for damage in [lambda c: c["config"].pop("size"), lambda c: c["layers"].append(None),
                       lambda c: c["config"].update(size="6"), lambda c: c["config"].update(digest=5)]:
            content = json.loads(whole)
            damage(content)
            self.manifest.write_text(json.dumps(content))
            self.assertIn("damaged", self.problems())

    def test_every_fault_is_found(self):
        self.assertIn("not the recorded one", self.problems(exact_version="0" * 64))
        self.weights.write_bytes(b"weightz")
        self.assertIn("damaged", self.problems())
        self.weights.write_bytes(b"w")
        self.assertIn("wrong size", self.problems())
        self.weights.unlink()
        self.assertIn("missing file", self.problems())
        self.manifest.unlink()
        self.assertEqual("not installed", self.problems())


if __name__ == "__main__":
    unittest.main()
