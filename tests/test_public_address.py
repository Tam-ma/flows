import io
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import public_address as pa  # noqa: E402
from layout import load_layout  # noqa: E402

NAME = "flows.example.dev"
DENIED = (403, {"errors": [{"code": 10000, "message": "no access to acct"}]})
ZONE = (200, {"result": [{"id": "z"}]})


def listed(*domains):
    return 200, {"result": {"domains": list(domains)}}


def domain(ownership="active", ssl="active", enabled=True, name=NAME):
    return {"domain": name, "enabled": enabled, "status": {"ownership": ownership, "ssl": ssl}}


class PublicAddress(unittest.TestCase):
    def ensure(self, *answers):
        self.calls, left = [], list(answers)

        def call(method, path, body=None):
            self.calls.append((method, path, body))
            return left.pop(0) if len(left) > 1 else left[0]
        return pa.ensure("acct", "bucket", NAME, call, lambda s: None)

    def test_adds_a_missing_address_to_that_bucket_and_waits_until_it_works(self):
        got = self.ensure(listed(domain(name="other.example.dev")), ZONE, (200, {"result": {}}), listed(),
                          listed(domain("pending", "initializing")), listed(domain("active", "pending")), listed(domain()))
        self.assertEqual(got, "added and active")
        posts = [c for c in self.calls if c[0] == "POST"]
        self.assertEqual(posts, [("POST", "/accounts/acct/r2/buckets/bucket/domains/custom",
                                  {"domain": NAME, "zoneId": "z", "enabled": True, "minTLS": "1.2"})])

    def test_leaves_a_working_one_alone(self):
        self.assertEqual(self.ensure(listed(domain())), "active")
        self.assertEqual(len(self.calls), 1)

    def test_failures(self):
        for answers in ([DENIED], [listed(), DENIED], [listed(), (200, {"result": []})], [listed(), ZONE, DENIED],
                        [listed(domain(enabled=False))], [listed(domain(ownership="blocked"))], [listed(domain(ssl="error"))],
                        [listed(domain(ssl="pending"))]):  # the last one for ever
            with self.subTest(answers=answers), self.assertRaises(pa.Failed) as e:
                self.ensure(*answers)
            self.assertNotIn("acct", str(e.exception))

    def test_serves_what_the_store_holds(self):
        class Store:
            def __init__(self, data):
                self.data = data

            def get(self, key):
                return self.data and (self.data, "tag")

        def down(*a, **k):
            raise urllib.error.URLError("x")
        self.assertIn("no index", pa.served(NAME, Store(None), down))
        self.assertIn("serves", pa.served(NAME, Store(b"a"), lambda *a, **k: io.BytesIO(b"a")))
        for fetch in (down, lambda *a, **k: io.BytesIO(b"old")):
            with self.assertRaises(pa.Failed):
                pa.served(NAME, Store(b"a"), fetch)

    def test_only_desktop_is_public(self):
        self.assertEqual([t for t, d in load_layout()["targets"].items() if d.get("public")], ["desktop"])


if __name__ == "__main__":
    unittest.main()
