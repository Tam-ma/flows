import http.client
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import lite_live  # noqa: E402


class LiteLive(unittest.TestCase):
    def wait(self, *answers, status="deployed"):
        left, time = list(answers), [0]

        def fetch(req, timeout):
            self.assertEqual(req.full_url, lite_live.URL)
            a = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(a, Exception):
                raise a
            return io.BytesIO(a if isinstance(a, bytes) else json.dumps(a).encode())

        def sleep(s):
            time[0] += s
        report = {"targets": [{"target": "lite", "channel": c, "status": status, "seq": s} for c, s in (("staging", 99), ("production", 7))]}
        return lite_live.wait(report, fetch, lambda: time[0], sleep)

    def at(self, seq, channel="production"):
        return {"channel": channel, "seq": seq, "commit": "c", "packs": {"reference": "1.1.0"}}

    def test_waits_for_the_deployed_index(self):
        gone = urllib.error.HTTPError(lite_live.URL, 503, "", None, None)
        for answers in ([self.at(7)], [self.at(8)], [self.at(6), gone, b"<html>", http.client.IncompleteRead(b""), self.at(7)]):
            with self.subTest(answers=answers):
                self.assertTrue(self.wait(*answers)[0])
        self.assertTrue(self.wait(self.at(7), status="unchanged")[0])
        self.assertFalse(self.wait(self.at(6), status="unchanged")[0])

    def test_fails_when_it_never_gets_there(self):
        for answer in (self.at(6), self.at(7, "staging"), b"[]", b"no", {**self.at(7), "seq": 7.5}, {**self.at(7), "packs": "private"},
                       {**self.at(7), "packs": {}}, {**self.at(7), "packs": {"private text": "1.0.0"}}, urllib.error.URLError("x")):
            with self.subTest(answer=answer):
                ok, what = self.wait(answer)
                self.assertFalse(ok)
                self.assertIn("number 7 after 180 s", what)
                self.assertNotIn("private", what)

    def test_waits_for_nothing_that_was_not_deployed(self):
        self.assertTrue(self.wait(b"", status="failed")[0])
