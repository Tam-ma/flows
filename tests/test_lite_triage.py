"""lite-triage: what the user answers reaches the triage decision, and a clear issue or skipped questions need no answer.

Follows the routes of the newest reference pack as Lite's engine takes them, and gives each step what the engine gives
it: the outputs of the stages in its `reads_stages` that completed in this run. A stage that didn't run stands in the
brief as not available, so a step that may meet that has to say what to use instead.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def newest() -> dict:
    packs = [json.loads(p.read_text("utf-8")) for p in (ROOT / "lite" / "reference").glob("*.json")]
    pack = max(packs, key=lambda d: tuple(int(n) for n in d["version"].split(".")))
    return next(w for w in pack["workflows"] if w["workflow_id"] == "lite-triage")


def run(workflow: dict, answers: dict[str, str]) -> dict[str, tuple[list[str], list[str]]]:
    """{step: (stages it reads that completed, stages it reads that didn't run)}; every step passes unless `answers`
    gives its verdict."""
    stages, at, done, seen = {s["stage_id"]: s for s in workflow["stages"]}, workflow["entry"], [], {}
    while True:
        stage, reads = stages[at], stages[at].get("reads_stages", [])
        seen[at] = [r for r in reads if r in done], [r for r in reads if r not in done]
        target = stage[{"pass": "on_pass", "revise": "on_revise"}[answers.get(at, "pass")]]
        done.append(at)
        if target == "complete":
            return seen
        at = target["goto"]


CLEAR, SKIPPED, ANSWERED = {}, {"ambiguity.score": "revise", "ambiguity.ask": "revise"}, {"ambiguity.score": "revise"}


class Triage(unittest.TestCase):
    def setUp(self):
        self.flow = newest()
        self.stages = {s["stage_id"]: s for s in self.flow["stages"]}

    def test_the_answers_reach_every_step_of_the_decision(self):
        seen = run(self.flow, ANSWERED)
        self.assertEqual(seen["ambiguity.fold"], (["ambiguity.ask"], []))
        self.assertEqual(seen["decision.ac"], (["ambiguity.fold"], []))
        self.assertEqual(seen["decision.draft"], (["ambiguity.fold", "decision.ac"], []))

    def test_a_clear_issue_and_skipped_questions_go_to_the_same_decision_without_a_clarified_requirement(self):
        for name, answers in (("clear", CLEAR), ("skipped", SKIPPED)):
            with self.subTest(name):
                seen = run(self.flow, answers)
                self.assertNotIn("ambiguity.fold", seen)
                self.assertEqual("ambiguity.ask" in seen, name == "skipped")
                self.assertEqual(seen["decision.ac"], ([], ["ambiguity.fold"]))
                self.assertEqual(seen["decision.draft"], (["decision.ac"], ["ambiguity.fold"]))
                self.assertEqual(list(seen)[-2:], ["labels.write", "triage.unmark"])

    def test_a_step_that_can_miss_what_it_reads_says_what_to_use_instead(self):
        missing = {sid for answers in (CLEAR, SKIPPED, ANSWERED) for sid, (_, gone) in run(self.flow, answers).items() if gone}
        self.assertEqual(missing, {"decision.ac", "decision.draft"})
        for sid in missing:
            text = self.stages[sid]["template"]
            self.assertIn("if there is one, otherwise the issue itself", text, sid)
            self.assertIn("no reason to fail", text, sid)

    def test_each_step_names_the_stages_it_reads(self):
        for sid, stage in self.stages.items():
            for read in stage.get("reads_stages", []):
                self.assertIn(f"`{read}`", stage["template"], sid)

    def test_it_asks_for_an_engine_that_passes_the_outputs_on(self):
        self.assertEqual(self.flow["requires"], {"engine": ">=5", "gateway": ">=0.5.0"})


if __name__ == "__main__":
    unittest.main()
