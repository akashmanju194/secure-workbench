"""The memory figure must never be below a peak that macOS itself recorded."""

import unittest
from types import SimpleNamespace
from unittest import mock

from scripts import measure_models
from scripts.measure_models import GB, MemoryWatch


class MemoryTests(unittest.TestCase):
    def test_peak_is_at_least_the_highest_of_any_process(self):
        def process(pid):
            return SimpleNamespace(pid=pid, memory_info=lambda: SimpleNamespace(rss=GB))

        for peaks, expected in [({1: 5}, 5), ({1: 5, 2: 10}, 10), ({1: 1, 2: 1}, 2)]:
            server = SimpleNamespace(children=lambda recursive: [process(pid) for pid in peaks])
            with self.subTest(peaks), mock.patch.object(
                    measure_models, "footprint", lambda pid: (GB, peaks[pid] * GB)):
                watch = MemoryWatch(server)
                watch.finished = mock.Mock(wait=mock.Mock(side_effect=[False, True]))
                watch.start()
                self.assertEqual(expected, watch.result()["footprint_gb"])


if __name__ == "__main__":
    unittest.main()
