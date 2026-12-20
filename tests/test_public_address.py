import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import public_address as pa  # noqa: E402
from layout import load_layout  # noqa: E402


class PublicAddress(unittest.TestCase):
    def ensure(self, *answers):
        self.calls = []
        left = list(answers)

        def call(method, path, body=None):
            self.calls.append((method, path, body))
            return left.pop(0)
        return pa.ensure("acct", "bucket", "flows.example.dev", call)

    def test_adds_a_missing_address_to_that_bucket_only(self):
        self.assertEqual(self.ensure((404, {}), (200, {"result": [{"id": "z"}]}), (200, {"result": {}})), "added")
        self.assertIn("name=example.dev", self.calls[1][1])
        method, path, body = self.calls[2]
        self.assertEqual((method, path), ("POST", "/accounts/acct/r2/buckets/bucket/domains/custom"))
        self.assertEqual(body, {"domain": "flows.example.dev", "zoneId": "z", "enabled": True, "minTLS": "1.2"})

    def test_leaves_an_existing_one_alone(self):
        self.ensure((200, {"result": {"enabled": True, "status": {"ssl": "active", "ownership": "active"}}}))
        self.assertEqual(len(self.calls), 1)

    def test_failures(self):
        no = (403, {"errors": [{"code": 10000, "message": "Authentication error"}]})
        for answers in ([no], [(404, {}), no], [(404, {}), (200, {"result": []})], [(404, {}), (200, {"result": [{"id": "z"}]}), no],
                        [(200, {"result": {"enabled": False}})]):
            with self.assertRaises(pa.Failed):
                self.ensure(*answers)

    def test_only_desktop_is_public(self):
        self.assertEqual([t for t, d in load_layout()["targets"].items() if d.get("public")], ["desktop"])


if __name__ == "__main__":
    unittest.main()
