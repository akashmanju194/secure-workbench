"""A rehearsal must refuse a normal or mismatched server before creating a job."""

import unittest

import httpx

from evals.rehearse import ready


class RehearsalPreconditions(unittest.TestCase):
    def check(self, automated, launch, sandboxed=True):
        def reply(request):
            self.assertEqual("GET", request.method)
            if request.url.path == "/api/status":
                return httpx.Response(200, json={"automated": automated, "test_revision": launch})
            self.assertEqual("/api/sandbox", request.url.path)
            return httpx.Response(200, json={"parts": [{"on": True}, {"on": True}, {"on": sandboxed}]})
        with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(reply)) as client:
            ready(client, "example")

    def test_only_matching_automated_sandboxed_server(self):
        self.check(True, "example")
        for setup in [(False, "example"), (True, None), (True, "example-dirty"), (True, "earlier"),
                      (True, "example", False)]:
            with self.subTest(setup), self.assertRaises(RuntimeError):
                self.check(*setup)
