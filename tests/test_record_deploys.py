import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from record_deploys import deployments  # noqa: E402


class Record(unittest.TestCase):
    def test_one_per_channel_tried(self):
        def t(channel, status, reason=None):
            return {"target": "lite", "channel": channel, "status": status, "reason": reason, "active": {"p": "1.0.0"}}
        report = {"commit": "c", "run_id": 1, "run_attempt": 2, "targets": [
            t("staging", "deployed"), t("production", "failed", "x" * 300), t("production", "skipped")]}
        got = deployments(report, "url")
        self.assertEqual([(b["environment"], s["state"]) for b, s in got],
                         [("lite-staging", "success"), ("lite-production", "failure")])
        self.assertEqual(got[0][0]["payload"]["active"], {"p": "1.0.0"})
        self.assertEqual(got[0][0]["payload"]["run_attempt"], 2)
        self.assertLessEqual(len(got[1][1]["description"]), 140)


if __name__ == "__main__":
    unittest.main()
