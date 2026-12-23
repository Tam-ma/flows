import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ci_report  # noqa: E402

GOOD, DIFFERENT, BAD = ({"ok": ok, "only_results_differ": only} for ok, only in ((True, False), (False, True), (False, False)))


class Report(unittest.TestCase):
    def combine(self, *reports, others=("success",)):
        with tempfile.TemporaryDirectory() as tmp:
            jobs = [{"n": n, "tier": "brain", "product": "main", "part": f"a@{n}.0.0"} for n in range(len(reports))]
            for n, r in enumerate(reports):
                new = Path(tmp) / f"check-part-{n}/actual/brain/a/{n}.0.0.json"
                new.parent.mkdir(parents=True)
                if r:
                    (Path(tmp) / f"check-part-{n}/report.json").write_text(json.dumps(r), encoding="utf-8")
                if r is DIFFERENT:
                    new.write_text("{}", encoding="utf-8")
            out = Path(tmp) / "out"
            got = ci_report.combine(jobs, Path(tmp), list(others), out)
            self.assertEqual(json.loads((out / "check-report.json").read_text(encoding="utf-8")), got)
            self.assertEqual(sorted(Path(x).name for x in got["results"]), sorted(f.name for f in out.rglob("brain-results/**/*.json")))
            return got["ok"], got["only_results_differ"], sorted(f.name for f in out.rglob("brain-results/**/*.json"))

    def test_only_different_results(self):
        self.assertEqual(self.combine(GOOD, GOOD), (True, False, []))
        self.assertEqual(self.combine(GOOD, DIFFERENT, DIFFERENT), (False, True, ["1.0.0.json", "2.0.0.json"]))

    def test_anything_else_wrong(self):
        for reports, others in (((DIFFERENT, BAD), ["success"]), ((DIFFERENT, None), ["success"]), ((DIFFERENT, GOOD), ["failure"]),
                                ((GOOD, GOOD), ["cancelled"])):
            self.assertEqual(self.combine(*reports, others=others)[:2], (False, False))

    def test_a_job_reports_the_main_it_really_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            part = Path(tmp) / "check-part-0"
            part.mkdir()
            checks = [{"product": "released", "commit": "r"}, {"product": "main", "commit": "kept"}]
            (part / "report.json").write_text(json.dumps({**GOOD, "product_checks": checks}), encoding="utf-8")
            got = ci_report.combine([{"n": 0, "tier": "brain", "main": "live"}], Path(tmp), ["success"], Path(tmp) / "out")
            self.assertEqual(got["jobs"][0]["main"], "kept")
            # Without a report, it says the main it was given.
            (part / "report.json").unlink()
            got = ci_report.combine([{"n": 0, "tier": "brain", "main": "live"}], Path(tmp), ["success"], Path(tmp) / "out")
            self.assertEqual(got["jobs"][0]["main"], "live")


if __name__ == "__main__":
    unittest.main()
