"""The requirements write step's stored prompt (product_owner/define-acceptance-criteria) links every open point that
covers a question already asked to that question's id, `restates`. Desktop keeps a linked point on an answered question as
Tamma's assumption and asks only the rest; it never matches an unlinked rewording by its text, so the prompt has to require the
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

    def test_a_linked_answered_point_becomes_an_assumption_the_person_approves(self):
        # tamma-desktop#1109: the answer no longer settles the point by itself.
        self.assertIn("A linked point on an answered question is not asked again once you state your decision for it under "
                      "`assumptions`: that decision is Tamma's assumption, shown with the answer it rests on, and the person "
                      "still approves the document.", body())
        self.assertNotIn("the person's answer settles it", body())

    def test_the_link_is_the_question_the_point_repeats_and_an_unlinked_point_is_asked_again(self):
        self.assertIn("`restates` holds the id of the round question the point repeats, and a point without that link is "
                      "asked again.", body())

    def test_an_assumption_that_decides_an_asked_point_copies_it_and_names_the_question(self):
        # Only where the contract asks for objects: a release that asks for plain strings drops an object that has no
        # `description`.
        self.assertIn("Where the step's own contract asks for each assumption as an object with `about`, an assumption "
                      "that decides a linked point has that point's exact text as `about`, copied and not reworded, and as "
                      "`ask_id` the id of the question the person answered. Where it asks for plain strings, write the "
                      "assumption as one.", body())

    def test_an_out_of_scope_line_names_an_asked_item_only_when_it_cannot_be_built(self):
        # tamma-desktop#1240. Releases without it ask for strings, so the sentence waits for the contract to name `drops`.
        self.assertIn("Where the step's own contract describes an `outOfScope` entry with `drops`, name an asked item there "
                      "only when it cannot be built, because the person is then asked about it.", body())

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


def strings_0_1_70(value) -> list[str]:
    """Desktop 0.1.70's `strings()` (crates/tamma-workflows/src/requirements/stages.rs:712 at v0.1.70, 343b46f), which
    reads `openPoints` at stages.rs:1288: each entry is kept as the string it is, or by its string `description`; an
    entry with neither, or an empty one, is dropped. Each kept point is clipped to 1000 characters."""
    out = []
    for x in value if isinstance(value, list) else []:
        s = x if isinstance(x, str) else x.get("description") if isinstance(x, dict) else None
        if isinstance(s, str) and s[:1000]:
            out.append(s[:1000])
    return out


# A write reply as the prompt asks for it: a new point as a string, and a point that asks again an asked question as
# an object with point, restates and description.
SAMPLE = {
    "issueId": "local",
    "criteria": [{"id": "AC-1", "form": "checklist", "statement": "the exported file has a header row", "verifiable": True}],
    "assumptions": ["an empty report exports a file with only its header row"],
    "openPoints": [
        "Should the export include hidden columns?",
        {"point": "Which date format should the export use?", "restates": "r1q3",
         "description": "Which date format should the export use?"},
    ],
}


class Desktop0170(unittest.TestCase):
    """0.1.70 does not know `restates`; it ignores the key and must still keep every open point."""

    def test_the_prompt_gives_every_linked_point_its_description(self):
        text = body()
        self.assertIn("Write such an open point as an object with `point` (the point), `restates` (that id) and "
                      "`description` (the point again, in one sentence); always give `description`", text)
        self.assertIn("Write every other open point as a plain string", text)

    def test_0_1_70_keeps_every_open_point_of_the_sample(self):
        self.assertEqual(strings_0_1_70(SAMPLE["openPoints"]),
                         ["Should the export include hidden columns?",
                          "Which date format should the export use?"])

    def test_0_1_70_would_drop_a_linked_point_without_its_description(self):
        # Why the prompt insists on `description`: 0.1.70 drops the entry, and the point is never asked.
        self.assertEqual(strings_0_1_70([{"point": "p", "restates": "r1q3"}]), [])

    def test_the_sample_matches_the_prompt_reply_shape(self):
        sample = pr.json_samples(PATH.read_text(encoding="utf-8").split("---", 2)[2])[0]
        self.assertLessEqual(set(sample), set(SAMPLE))
        for point in SAMPLE["openPoints"]:
            if isinstance(point, dict):
                self.assertEqual(set(point), {"point", "restates", "description"})


if __name__ == "__main__":
    unittest.main()
