import contextlib
import io
import json
import re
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
                self.assertEqual(made, [])

    def test_a_named_version_is_the_one_shown(self):
        with tempfile.TemporaryDirectory() as out:
            flow_pages.main(["--out", out, "--version", "plan=1.0.0", "--ask", "plan"])
            page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
            self.assertIn("<dt>Version</dt><dd>1.0.0</dd>", page)
            made = json.loads((Path(out) / "flow-plan" / "decisions.json").read_text(encoding="utf-8"))
            self.assertEqual(made[0]["question"], f"Is the {flow_pages.LEAD['plan']['name']} flow right?")

    def test_only_a_page_named_with_ask_is_in_review_and_asks_the_owner(self):
        drawn = next(iter(flow_pages.DRAWN_LEAD))
        with tempfile.TemporaryDirectory() as out:
            flow_pages.main(["--out", out, "--ask", "plan", "--ask", drawn])
            for fid in [*flow_pages.LEAD, *flow_pages.DRAWN_LEAD]:
                with self.subTest(fid):
                    made = [json.loads((Path(out) / f"flow-{fid}" / f).read_text(encoding="utf-8"))
                            for f in ("meta.json", "decisions.json")]
                    name = {**flow_pages.LEAD, **flow_pages.DRAWN_LEAD}[fid]["name"]
                    asked = fid in ("plan", drawn)
                    self.assertEqual(made[0]["status"], "in_review" if asked else "draft")
                    self.assertEqual(made[1], [flow_pages.decision(name)] if asked else [])

    def test_a_page_to_ask_about_must_exist(self):
        with tempfile.TemporaryDirectory() as out, self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            flow_pages.main(["--out", out, "--ask", "no-such-flow"])

    def test_reviewed_by_a_second_model_means_this_exact_content(self):
        digest = flow_pages.sha256((flow_pages.ROOT / "brain/plan/1.0.0.json").read_bytes())
        e = {"flow": "brain/plan", "version": "1.0.0", "reviewed": "true"}
        whole = {"reviewer": "a", "author": "b", "date": "2026-12-25", "prompts": "none"}
        for more, line in (({"date": "2026-12-22"}, "Reviewed by a second model on 2026-12-22, before reviews recorded the exact content; "
                                                    "a new review is needed to switch it on again."),
                           ({**whole, "sha256": "0" * 64}, "No second-model review is recorded for this version."),
                           ({**whole, "sha256": digest}, "Reviewed by a second model.")):
            with tempfile.TemporaryDirectory() as out, \
                 unittest.mock.patch.object(review_status, "parse", return_value=[{**e, **more}]):
                flow_pages.main(["--out", out, "--version", "plan=1.0.0"])
                page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
                self.assertIn(f"<dt>Status</dt><dd>{line}</dd>", page, more)

    def test_a_withdrawn_version_says_so(self):
        digest = flow_pages.sha256((flow_pages.ROOT / "brain/plan/1.0.0.json").read_bytes())
        e = {"flow": "brain/plan", "version": "1.0.0", "withdrawn": "true", "date": "2026-12-25", "sha256": digest}
        with tempfile.TemporaryDirectory() as out, unittest.mock.patch.object(review_status, "parse", return_value=[e]):
            flow_pages.main(["--out", out, "--version", "plan=1.0.0"])
            page = (Path(out) / "flow-plan" / "up" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Withdrawn for a problem; a new review is needed to use it again.", page)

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


class DrawnPagesTest(unittest.TestCase):
    """A flow whose order is in engine code has a page too, made from its drawings in review/drawn."""

    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.out.cleanup)
        flow_pages.main(["--out", cls.out.name])
        root = Path(flow_pages.ROOT)
        cls.drawn = {}
        for f in sorted((root / "review" / "drawn").glob("*/*.json")):
            cls.drawn.setdefault(f.parent.name, {})[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        cls.pages = {fid: (Path(cls.out.name) / f"flow-{fid}" / "up" / "index.html").read_text(encoding="utf-8")
                     for fid in cls.drawn}

    def test_a_page_is_a_draft_with_the_same_summary_as_the_others(self):
        for fid in self.drawn:
            with self.subTest(fid):
                name = flow_pages.DRAWN_LEAD[fid]["name"]
                folder = Path(self.out.name) / f"flow-{fid}"
                self.assertEqual(json.loads((folder / "decisions.json").read_text(encoding="utf-8")), [])
                self.assertEqual(json.loads((folder / "meta.json").read_text(encoding="utf-8")),
                                 {"title": "Flow: " + name, "summary": flow_pages.DRAWN_LEAD[fid]["lead"],
                                  "status": "draft"})

    def test_no_flow_has_two_pages(self):
        self.assertFalse(set(flow_pages.LEAD) & set(flow_pages.DRAWN_LEAD))
        self.assertEqual(set(self.drawn), set(flow_pages.DRAWN_LEAD))

    def test_every_drawn_version_has_its_diagram_and_says_where_it_comes_from(self):
        for fid, versions in self.drawn.items():
            with self.subTest(fid):
                page = self.pages[fid]
                self.assertEqual(page.count('class="flow-diagram"'), len(versions))
                for version, d in versions.items():
                    said = (f"Drawn from the engine code, {version}, {d['drawn_from']['repo']} "
                            f"{d['drawn_from']['commit']}; not generated")
                    self.assertIn(said, page)
                    self.assertLess(page.index(said), page.index("<svg"), "at the top, before any diagram")
                    self.assertIn(f'id="version-{version}"', page)
                    for stage in d["stages"]:
                        self.assertIn(f'id="step-{version}-{stage["stage_id"]}"', page)

    def test_a_page_says_which_version_is_live(self):
        for fid, versions in self.drawn.items():
            with self.subTest(fid):
                on = flow_pages.ENABLED.get(fid, True)  # the switch today: a flow can be switched off after it was drawn
                live = [v for v, d in versions.items() if d["live"] and on]
                self.assertIn(f"<dt>Live version</dt><dd>{live[0]}" if live else "<dt>Live version</dt><dd>None: the flow’s switch is off", self.pages[fid])

    def test_a_flow_switched_off_since_it_was_drawn_is_not_called_live(self):
        self.assertEqual(flow_pages.live_line({"1.0.0": {"live": True}}, on=False), "None: the flow’s switch is off.")
        self.assertEqual(flow_pages.live_line({"1.0.0": {"live": True}}, on=True), "1.0.0")
        self.assertIn("Not known", flow_pages.live_line({"1.0.0": {"live": False, "switched_off": True}}, on=True))

    def test_every_approval_says_who_answers(self):
        for fid, versions in self.drawn.items():
            with self.subTest(fid):
                gates = [s for d in versions.values() for s in d["stages"] if s["kind"] == "gate"]
                either = sum(s.get("orchestrator_can_today", False) for s in gates)
                self.assertEqual(self.pages[fid].count(flow_pages.WHO_APPROVES), len(gates) - either)
                self.assertEqual(self.pages[fid].count(flow_pages.WHO_APPROVES_TOO), either)

    def test_every_note_for_the_owner_is_told_beside_its_step_too(self):
        found = set()
        for fid, versions in self.drawn.items():
            text = self.pages[fid]
            for d in versions.values():
                for note in (n for s in d["stages"] for n in s.get("notes", ()) if n.startswith(flow_pages.TOLD)):
                    found.add(note.split(":")[0])
                    self.assertIn(f"<li>{flow_pages.E(note)}</li>", text)
        self.assertEqual(found, {"Bug", "In the app", "Known problem, being fixed", "Note"})

    def test_the_legend_explains_every_way_a_run_ends(self):
        ends = set()

        def walk(x):
            if isinstance(x, dict):
                ends.update([x["end"]] if isinstance(x.get("end"), str) else [])
                x = list(x.values())
            for y in x if isinstance(x, list) else ():
                walk(y)
        walk([d["stages"] for versions in self.drawn.values() for d in versions.values()])
        self.assertIn("not_delivered", ends)
        for end in ends:
            self.assertIn(f"<i>{end}</i>:", flow_pages.HOW_DRAWN)

    def test_what_the_app_does_wrong_today_is_not_told_as_design(self):
        """Both are being fixed in the app: any answer from the Orchestrator, and a stuck review that takes no answer."""
        self.assertIn("Known problem, being fixed:", flow_pages.WHO_APPROVES_TOO)
        self.assertIn("<b>Known problem, being fixed</b>", flow_pages.HOW_DRAWN)
        said = {"with any choice": 0, "refuses every answer": 0}
        for fid, versions in self.drawn.items():
            for note in (n for d in versions.values() for s in d["stages"] for n in s.get("notes", ()) if n.startswith(flow_pages.TOLD)):
                for words in said:
                    if words in note:
                        said[words] += 1
                        self.assertTrue(note.startswith("Known problem, being fixed:"), f"{fid}: {note}")
        self.assertTrue(all(said.values()), said)

    def test_a_triage_says_which_label_each_ending_leaves(self):
        page = self.pages["desktop-triage"]
        steps = page[page.index('id="step-1.0.0-labels.write"'):page.index('id="step-1.0.0-triage.unmark"')]
        for label in ("tamma:error", "tamma:needs-human"):
            self.assertIn(label, steps)

    def test_the_orchestrator_is_named_only_with_the_choices_it_may_pick(self):
        page = self.pages["desktop-debug"]
        self.assertIn("<b>Blocked</b>: Ask you (the Orchestrator may answer only with retry): <ul>", page)
        self.assertIn("<b>Same result right after your answer</b>: Ask you: <ul>", page)
        self.assertNotIn("the Orchestrator may answer [", page)

    def test_a_page_stands_alone_with_unique_ids_and_links_that_work(self):
        for fid, page in self.pages.items():
            with self.subTest(fid):
                ids = re.findall(r'\bid="([^"]+)"', page)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertLessEqual(set(re.findall(r'href="#([^"]+)"', page)) | set(re.findall(r"url\(#([^)]+)\)", page)), set(ids))
                self.assertNotRegex(page, r'(src|href)="(?!#)')
                self.assertNotIn("GWpx", page)


if __name__ == "__main__":
    unittest.main()
