"""requirement-question: who may answer, and that nobody answers for the person."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from refusal_flows import Contract, asks, ends, reachable  # noqa: E402


class RequirementQuestion(Contract, unittest.TestCase):
    FLOW, ENGINE, LEFT = "requirement-question", ">=22", "declined"
    OUTCOMES = {"answered", "declined"}
    CODES = ["question_code", "from_run_id"]
    ADDED = ["question", "subject_refs", "options"]

    def test_once_the_person_was_asked_nobody_else_answers(self):
        """The Orchestrator answers only in answer_question, and no way leads back there."""
        for stage in ("ask_person", "record_answer", "ask_follow_up"):
            self.assertNotIn("answer_question", reachable(self.spec, stage), stage)
        answered = {(s, k) for o, s, k, _ in ends(self.spec) if o == "answered"}
        self.assertEqual(answered, {("answer_question", "answered"), ("record_answer", "answered")})

    def test_an_ask_the_orchestrator_may_answer_has_a_capped_way_on_and_nothing_that_starts_over(self):
        marked = [a for a in asks(self.spec) if a.get("answers") == "orchestrator"]
        self.assertTrue(marked)
        for a in marked:
            on = [c for c in a["choices"].values() if isinstance(c, dict) and "goto" in c]
            self.assertTrue(on)
            for c in on:
                self.assertIn("max", self.spec["loops"][c["loop"]])
                self.assertNotIn("reset", c)
                self.assertNotIn("answers", c["else"]["ask"])

    def test_starting_a_loop_over_is_only_the_persons(self):
        for a in asks(self.spec):
            for c in a["choices"].values():
                if isinstance(c, dict) and ("reset" in c or self.spec["loops"].get(c.get("loop")) == {}):
                    self.assertNotIn("answers", a)


if __name__ == "__main__":
    unittest.main()
