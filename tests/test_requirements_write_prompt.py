"""The requirements write step's stored prompt (product_owner/define-acceptance-criteria) links every open point that
covers a question already asked to that question's id, `restates`. Desktop settles a linked point with the person's
answer and asks only the rest; it never matches an unlinked rewording by its text, so the prompt has to require the
link and forbid an answered question coming back as an open point without it."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import prompts as pr  # noqa: E402

PATH = ROOT / "prompts/product_owner/define-acceptance-criteria.md"


def body() -> str:
    return " ".join(PATH.read_text(encoding="utf-8").split("---", 2)[2].split())


class OpenPointsRestate(unittest.TestCase):
    def test_an_open_point_on_an_asked_question_must_name_it(self):
        text = body()
        self.assertIn("`openPoints`", text)
        self.assertIn("An open point that asks again a question already asked, in any wording, must name that question's id in `restates`", text)
        self.assertIn("`Question <id>:`", text)
        self.assertIn("`r1q5`", text)

    def test_an_answered_question_never_comes_back_unlinked(self):
        self.assertIn("Never list a question already asked as an open point in new words without `restates`", body())

    def test_an_answer_left_to_tamma_is_settled(self):
        self.assertIn('an answer that leaves it to Tamma included ("no preference", "use your judgment"): apply that answer, '
                      "and for one left to Tamma state the concrete decision you take, in line with the project's existing "
                      "behaviour, under `assumptions`", body())

    def test_an_unanswered_question_stays_open_and_linked(self):
        self.assertIn("A question asked but not answered stays an open point, with `restates`", body())

    def test_a_follow_up_the_answer_raised_is_new(self):
        self.assertIn("A new question that an answer raised, and that the answer does not settle, is a new open point "
                      "without `restates`", body())

    def test_only_where_the_step_asks_for_open_points(self):
        self.assertIn("Only when the step's own contract asks for `openPoints` and `assumptions`", body())

    def test_an_unlinked_point_is_new(self):
        self.assertIn("An open point without `restates` is one no earlier question covered", body())

    def test_the_reply_sample_is_unchanged(self):
        # The reply's shape stays the one tamma's server validates; Desktop's own contract gives openPoints' shape.
        samples = pr.json_samples(PATH.read_text(encoding="utf-8").split("---", 2)[2])
        self.assertEqual(len(samples), 1)
        self.assertEqual(set(samples[0]), {"issueId", "criteria"})


if __name__ == "__main__":
    unittest.main()
