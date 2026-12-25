import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import flow_pages  # noqa: E402
import review_status  # noqa: E402


class FlowPagesTest(unittest.TestCase):
    def test_the_decision_of_a_page_never_changes(self):
        """A changed key or wording turns an answer already given stale."""
        self.assertEqual(flow_pages.decision("CI health"), {
            "key": "flow-review", "question": "Is the CI health flow right?",
            "context": "Look at the order of the steps, what each one does, and where it asks for approval. "
                       "To change a step, comment on its heading.",
            "options": [{"id": "right", "label": "Looks right", "detail": "Keep it as written."},
                        {"id": "changes", "label": "Needs changes",
                         "detail": "Say what to change in a comment on the step."}]})

    def test_every_listed_flow_gets_a_page_with_its_diagram(self):
        with tempfile.TemporaryDirectory() as out:
            flow_pages.main(["--out", out])
            for fid in flow_pages.LEAD:
                page = (Path(out) / f"flow-{fid}" / "up" / "index.html").read_text(encoding="utf-8")
                self.assertEqual(page.count('class="flow-diagram"'), 1, fid)
                self.assertEqual(page.count('<section class="step '),
                                 len(flow_pages.FL[fid]["customProperties"]["tamma:catalogSpec"]["stages"]), fid)
                made = json.loads((Path(out) / f"flow-{fid}" / "decisions.json").read_text(encoding="utf-8"))
                self.assertEqual(made, [flow_pages.decision(flow_pages.FL[fid]["name"])])

    def test_a_named_version_is_the_one_shown(self):
        with tempfile.TemporaryDirectory() as out:
            flow_pages.main(["--out", out, "--version", "plan=1.0.0"])
            page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
            self.assertIn("<dt>Version</dt><dd>1.0.0</dd>", page)
            made = json.loads((Path(out) / "flow-plan" / "decisions.json").read_text(encoding="utf-8"))
            self.assertEqual(made[0]["question"], f"Is the {flow_pages.LEAD['plan']['name']} flow right?")

    def test_reviewed_by_a_second_model_means_this_exact_content(self):
        digest = flow_pages.sha256((flow_pages.ROOT / "brain/plan/1.0.0.json").read_bytes())
        e = {"flow": "brain/plan", "version": "1.0.0", "reviewed": "true"}
        for more, line in (({"date": "2026-12-22"}, "Reviewed by a second model on 2026-12-22, before reviews recorded the exact content; "
                                                    "a new review is needed to switch it on again."),
                           ({"sha256": "0" * 64}, "No second-model review is recorded for this version."),
                           ({"sha256": digest}, "Reviewed by a second model.")):
            with tempfile.TemporaryDirectory() as out, \
                 unittest.mock.patch.object(review_status, "parse", return_value=[{**e, **more}]):
                flow_pages.main(["--out", out, "--version", "plan=1.0.0"])
                page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
                self.assertIn(f"<dt>Status</dt><dd>{line}</dd>", page, more)

    def test_a_copy_of_a_version_that_was_live_says_so(self):
        real = flow_pages.review_status.already_live
        with tempfile.TemporaryDirectory() as out, unittest.mock.patch.object(
                review_status, "already_live", side_effect=lambda *a: {**real(*a), ("brain/plan", "1.0.0", "x"): ("0.9.0", "c")}):
            flow_pages.main(["--out", out, "--version", "plan=1.0.0"])
            page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Same content as 0.9.0, which was already live.", page)

    def test_a_page_says_only_what_its_flow_file_says(self):
        with tempfile.TemporaryDirectory() as out:
            flow_pages.main(["--out", out])
            read = lambda f: (Path(out) / f"flow-{f}" / "up" / "index.html").read_text(encoding="utf-8")
            self.assertIn("No second-model review is recorded for this version.", read("plan"))  # 1.2.0; 1.1.0 has an old entry
            # Both choices of this ask are the person's.
            self.assertIn("failed: asks you (retry \u00b7 abort)", read("api-migration"))
            self.assertIn("The run ends: declined.", read("cloud-architecture"))
            self.assertIn("If it fails</b>: Stop and hand the run to the person.", read("verify-citations"))
            for fid in flow_pages.LEAD:
                spec = flow_pages.FL[fid]["customProperties"]["tamma:catalogSpec"]
                approvals = sum(1 for x in spec["stages"] if x.get("human_approval_question"))
                self.assertEqual(read(fid).count(flow_pages.WHO_APPROVES), approvals, fid)
                self.assertIn(".fd svg{width:100%;height:auto}}</style>", read(fid), fid)
                self.assertNotRegex(read(fid), r"\nsvg path\{", fid)


if __name__ == "__main__":
    unittest.main()
