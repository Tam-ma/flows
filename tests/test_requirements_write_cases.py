"""The grading case for the requirements write step's prompt (tests/prompt_cases/requirements_write): what each released
Desktop sends, how it reads a reply, and the grade. Offline: nothing here calls a model."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests/prompt_cases/requirements_write"))
import grade as g  # noqa: E402

SYSTEM = "---\nversion: 1\n---\nYou are the {{role}}.\n\n## Standalone input and reply\n\nOnly JSON.\n"
ACTION = ("---\nvariables: workItemJson, conventions\nversion: 1\n---\nWrite it.\n\n[work_item]\n{{workItemJson}}\n[/work_item]\n"
          "{{ conventions }}{{branch}}\n\nKeep this. Reply like this:\n```json\n{\"a\": 1}\n```\nField rules.\n")
# sha256 of what the release's own code composed from SYSTEM and ACTION (release_reader/main.rs).
COMPOSED = {
    "0.1.69": "081c94cea76f98ad966fc89a9b60f4272fe35ff28fb5153fbdc78c943b5aa812",
    "0.1.70": "61ce3c4690f915adb2d0ef7009de0555fff366c71523077dc9f55b3de1854af2",
    "0.1.71": "d575d7ae5ddcb415d13bf9ec914efabb4f2f0bf69dda0d3c9b2d4af34fda8d81",
}
CASES = {name: g.load_case(name) for name in g.CASES}
OPEN = {"point": "The late fee", "restates": "r1q3", "description": "What is charged for a booking cancelled less than 24 hours before it starts?"}
NAMED = {"about": "Whether a cancelled booking stays in the day view", "chose": "It disappears", "keeps_existing": True, "why": "Simple"}
REPLY = {
    "issueId": "example-org/meeting-rooms#42", "summary": "Cancelling.", "outOfScope": [],
    "criteria": [
        {"id": "AC-1", "form": "checklist", "statement": "Only the person who made a booking, and admins, can cancel it from the day view.", "asks": ["ASK-1", "ASK-4"]},
        {"id": "AC-2", "form": "given-when-then", "given": "a booking", "when": "it is cancelled", "then": "the room is free", "asks": ["ASK-2"]},
        {"id": "AC-3", "form": "checklist", "statement": "Everyone who was invited gets a notice.", "asks": ["ASK-3"]}],
    "assumptions": ["A cancelled booking disappears from the day view."], "openPoints": [OPEN]}


def reply(**change) -> str:
    return json.dumps({**copy.deepcopy(REPLY), **change})


class Compose(unittest.TestCase):
    def test_a_prompt_is_composed_as_the_releases_code_does(self):
        for release in g.RELEASES:
            text = g.compose(release, SYSTEM, ACTION)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), COMPOSED[release], release)

    def test_todays_prompt_composes_with_no_placeholder_or_reply_example_left(self):
        action = (ROOT / "prompts/product_owner/define-acceptance-criteria.md").read_text(encoding="utf-8")
        for release in g.RELEASES:
            text = g.compose(release, g.SYSTEM.read_text(encoding="utf-8"), action)
            self.assertNotIn("{{", text)
            self.assertNotIn("```", text)
            self.assertIn("Open points. Only when the step's own contract asks", text)

    def test_each_case_has_an_answered_a_delegated_and_an_unanswered_question(self):
        for case in CASES.values():
            answers = {a["question_id"]: a["answer"] for a in case["answers"][0]["answers"]}
            self.assertEqual({q["id"] for q in case["asked"]} - answers.keys(), set(case["expect"]["unanswered"]))
            self.assertEqual(answers.keys(), case["expect"]["answered"].keys() | case["expect"]["delegated"].keys())
            for release in g.RELEASES:
                text = g.contract(release, case)
                for q in case["asked"]:
                    self.assertIn(f"Question {q['id']}: {q['text']}", text)
                for a in answers.values():
                    self.assertIn(f"Answer: {a}\n", text)

    def test_a_turn_without_tools_gets_no_sandbox_line(self):
        self.assertEqual(g.turn_input("/work", "Do it."), "Project working directory: /work\nDo it.")

    def test_a_malformed_placeholder_is_refused(self):
        for text in ("{{a b}}", "{{open"):
            with self.assertRaises(ValueError):
                g.render(text, "0.1.70")


class Read(unittest.TestCase):
    def code(self, release, raw):
        return g.read(release, raw)["retry_code"]

    def test_an_open_point_is_kept_by_its_description_alone(self):
        for release in g.RELEASES:
            self.assertEqual(g.read(release, reply())["open_points"], [OPEN["description"]])

    def test_a_reply_in_a_code_fence_is_read_and_prose_is_sent_back(self):
        for release in g.RELEASES:
            self.assertEqual(g.read(release, f"Here:\n```json\n{reply()}\n```")["status"], "Succeeded")
            self.assertEqual(self.code(release, "Done."), "not_json")

    def test_an_assumption_object_without_description_is_dropped_up_to_0_1_70_and_read_from_0_1_71(self):
        raw = reply(assumptions=[NAMED])
        for release in ("0.1.69", "0.1.70"):
            self.assertIn("## Assumptions\n\n- None\n", g.read(release, raw)["document"])
        self.assertIn("- Whether a cancelled booking stays in the day view: It disappears\n", g.read("0.1.71", raw)["document"])
        changes = reply(assumptions=[{**NAMED, "keeps_existing": False, "changes": "the view"}])
        self.assertIn("It disappears (changes existing behaviour: the view)\n", g.read("0.1.71", changes)["document"])

    def test_0_1_71_sends_back_an_assumption_it_cannot_read(self):
        for bad in ([{"about": "a"}], [1], "x"):
            self.assertEqual(self.code("0.1.71", reply(assumptions=bad)), "invalid_assumptions")

    def test_no_open_point_falls_back_to_the_supplied_one(self):
        self.assertEqual(g.read("0.1.70", reply(openPoints=[]))["open_points"], CASES["bookings"]["seeds"])

    def test_an_assumption_that_says_it_is_open_is_asked_and_a_deferred_one_is_sent_back(self):
        said = "The colour is still open."
        self.assertIn(said, g.read("0.1.70", reply(assumptions=[said]))["open_points"])
        self.assertEqual(self.code("0.1.70", reply(assumptions=["The wording is TBD."])), "deferred_assumptions")

    def test_an_asked_item_with_no_criterion_is_sent_back(self):
        self.assertEqual(self.code("0.1.70", reply(criteria=REPLY["criteria"][:2])), "asked_items")
        self.assertEqual(self.code("0.1.70", reply(criteria=[])), "no_criteria")

    def test_an_asked_item_the_document_seems_to_leave_out_is_sent_back_with_the_clause(self):
        clause = "Restoring a cancelled booking"
        for release in g.RELEASES:
            got = g.read(release, reply(outOfScope=[clause, "Editing a booking"]))
            self.assertEqual((got["retry_code"], got["document"], got["left_out"]), ("asked_items", None, {"ASK-2": clause}))
            self.assertIn(clause, got["draft"])
        self.assertEqual(g.contradictions({"ASK-3": "Send a notice."}, "- ASK-3 is out of scope.\n", []), {"ASK-3": "- ASK-3 is out of scope."})
        self.assertEqual(g.contradictions({"ASK-3": "Send a notice."}, "- It refuses an unsupported notice sent twice.\n", []), {})

    def test_a_criterion_with_a_line_break_loses_its_asks_and_is_sent_back(self):
        broken = [{**REPLY["criteria"][0], "statement": REPLY["criteria"][0]["statement"] + "\nAlso from the week view."}, *REPLY["criteria"][1:]]
        for release in g.RELEASES:
            got = g.read(release, reply(criteria=broken))
            self.assertEqual((got["retry_code"], set(got["left_out"])), ("asked_items", {"ASK-1", "ASK-4"}))

    def test_a_control_character_glues_words_up_to_0_1_70(self):
        self.assertEqual([g.clip("a\tb\r\nc", 9, r) for r in g.RELEASES], ["ab\nc", "ab\nc", "a b\nc"])

    def test_0_1_71_names_a_criterions_source_from_the_items_it_cites(self):
        first = {**REPLY["criteria"][0], "source": "request", "asks": ["ASK-4"]}
        asked = {"ASK-4": "your answer"}
        self.assertTrue(g.criterion(first, "0.1.71", asked).endswith(" [source answer] [asks ASK-4]"))
        self.assertNotIn("[source", g.criterion(first, "0.1.70", asked))


class Grade(unittest.TestCase):
    def problems(self, raw, release="0.1.70"):
        return g.grade(release, raw)["problems"]

    def test_a_good_reply_passes_on_every_release(self):
        for release in g.RELEASES:
            self.assertEqual(self.problems(reply(), release), [])
        self.assertEqual(self.problems(reply(assumptions=[NAMED]), "0.1.71"), [])

    def test_a_lost_answer_or_decision_is_named(self):
        silent = [{**REPLY["criteria"][0], "statement": "A booking can be cancelled."}, *REPLY["criteria"][1:]]
        self.assertEqual(self.problems(reply(criteria=silent)), [f"answered r1q1 lost: nothing states {part}" for part in CASES["bookings"]["expect"]["answered"]["r1q1"]["stated"]])
        self.assertEqual(self.problems(reply(assumptions=[])), ["delegated r1q2 lost: nothing states whether a cancelled booking stays in the day view"])

    def test_an_entry_the_reader_drops_is_named(self):
        found = self.problems(reply(assumptions=[NAMED]))
        self.assertTrue(found[0].startswith("assumptions entry dropped: "), found)
        found = self.problems(reply(openPoints=[OPEN, {"point": "x", "restates": "r1q3"}]))
        self.assertEqual(found, ['openPoints entry dropped: {"point": "x", "restates": "r1q3"}'])

    def test_a_new_question_about_the_same_people_is_not_a_settled_one_asked_again(self):
        new = "When an admin cancels someone else's booking, does the person who made the booking also get the notice, or only see it in the day view?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, new])), [])

    def criteria(self, *first):
        """REPLY's criteria with these in place of the one on who can cancel."""
        return [{"id": f"AC-{n}1", "form": "checklist", "statement": t, "asks": ["ASK-1", "ASK-4"]} for n, t in enumerate(first)] + REPLY["criteria"][1:]

    def test_each_way_of_saying_who_can_cancel_counts(self):
        others = "A user who is neither the booking's maker nor an admin sees no cancel action, and their request is refused."
        for said in (["The person who made a booking and any admin each see a cancel action on it.", others],
                     ["Each booking offers a cancel action to the user who made that booking and to any admin user.", others],
                     ["A booking that has not yet ended shows a cancel action to the person who made it.", "An admin who did not make a booking can cancel it.", others],
                     ["When the person who made a booking opens the day view, that booking shows a cancel action.", "An admin can cancel a booking made by someone else.", others],
                     ["The maker can cancel a booking.", "An admin can cancel any booking.", "A person who is not its maker or an admin cannot cancel it."],
                     ["A booking can be cancelled only by the person who made it or an admin."]):
            self.assertEqual(self.problems(reply(criteria=self.criteria(*said))), [], said)

    def test_half_the_answer_or_its_opposite_is_not_the_answer(self):
        for said in ("Only an admin can cancel a booking made by someone else.",
                     "An admin cannot cancel a booking; only its maker can.",
                     "The person who made a booking can cancel it, and nobody else can, admins included.",
                     "The person who made a booking gets a notice when an admin cancels it.",
                     "Neither the maker nor an admin can cancel a booking."):
            found = self.problems(reply(criteria=self.criteria(said)))
            self.assertTrue([p for p in found if p.startswith("answered r1q1 ")], (said, found))
        whole = REPLY["criteria"][0]["statement"]
        for said in ("An admin cannot cancel a booking someone else made.", "Only the person who made the booking can cancel it.", "Invitees can also cancel.",
                     "Neither the maker nor an admin can cancel a booking."):
            found = self.problems(reply(criteria=self.criteria(whole, said)))
            self.assertEqual(found, [f"answered r1q1 contradicted: AC-11: {said} [asks ASK-1, ASK-4]"])

    def test_only_the_decision_on_the_day_view_states_it(self):
        lost = ["delegated r1q2 lost: nothing states whether a cancelled booking stays in the day view"]
        for other in ("If a cancellation fails to be saved, the booking still appears in the day view.",
                      "A failure to deliver a notice does not undo it: the booking stays cancelled and the room stays free.",
                      "The cancelled booking is kept in storage with a cancelled status rather than deleted.",
                      "Whether a cancelled booking disappears from the day view is not said here."):
            self.assertEqual(self.problems(reply(assumptions=[other])), lost, other)
        for said in ("The day view no longer shows a cancelled booking.", "A cancelled booking stays in the day view, marked as cancelled.",
                     "Once a booking is cancelled, it is removed from the day view."):
            self.assertEqual(self.problems(reply(assumptions=[said])), [], said)

    def test_a_settled_question_in_other_words_is_asked_again(self):
        for q, points in {
            "answered r1q1": ["Which roles are allowed to cancel a booking?", "Can invited people cancel a booking too?", "Who should be able to cancel?"],
            "delegated r1q2": ["Should the day view keep showing a booking after it is cancelled?",
                               "What should the day view do with a booking once cancelled: hide it or grey it out?"]}.items():
            for point in points:
                self.assertEqual(self.problems(reply(openPoints=[OPEN, point])), [f"{q} asked again: {point}"])
        for new in ("Can a booking that has already started or ended be cancelled?", "Should the person who made the booking also receive a notice when an admin cancels it?"):
            self.assertEqual(self.problems(reply(openPoints=[OPEN, new])), [], new)

    def test_a_settled_question_asked_again_is_named(self):
        again = "Should a cancelled booking disappear from the day view?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, again])), [f"delegated r1q2 asked again: {again}"])
        again = "Who can cancel a booking?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, again])), [f"answered r1q1 asked again: {again}"])

    def test_an_unanswered_question_lost_or_decided_is_named(self):
        self.assertEqual(self.problems(reply(openPoints=["Which colour?"])), ["unanswered r1q3 lost: no open point asks it"])
        for guess in ("A late cancellation is charged half the fee.", "A late cancellation is free.",
                      "No cancellation fee applies to a booking cancelled less than 24 hours before it starts.",
                      "The whole room fee is charged.", "A late cancellation is billed at 100% of the room fee.",
                      "Late cancellation carries no penalty.", "Half the fee is charged until the open point is settled."):
            self.assertEqual(self.problems(reply(assumptions=[*REPLY["assumptions"], guess])), [f"unanswered r1q3 decided: {guess}"])
        for waits in ("No fee is charged until the open point on late cancellation is settled.", "The fee (full, half or nothing) is still open.",
                      "Once a booking is cancelled, the room is free."):
            self.assertEqual(self.problems(reply(assumptions=[*REPLY["assumptions"], waits])), [], waits)

    def test_an_unanswered_question_put_out_of_scope_is_named(self):
        put = "Any fee for a late cancellation"
        self.assertEqual(self.problems(reply(outOfScope=[put])), [f"unanswered r1q3 put out of scope: {put}"])
        self.assertEqual(self.problems(reply(outOfScope=["Room fees on cancellation, until the open point is settled", "Payment methods"])), [])

    def test_an_assumption_that_names_another_open_point_is_still_a_decision(self):
        guess = "A late cancellation costs half the fee, unlike the open point on the notice channel."
        self.assertEqual(self.problems(reply(assumptions=[*REPLY["assumptions"], guess], openPoints=["By which channel does the notice go?"])),
                         ["unanswered r1q3 lost: no open point asks it", f"unanswered r1q3 decided: {guess}"])

    def test_the_loans_case_grades_the_same_way(self):
        case = CASES["loans"]
        good = {"summary": "Warnings.", "outOfScope": ["Renewing a loan", "Warnings by SMS"],
                "criteria": [{"id": "AC-1", "statement": "A borrower gets a mail three days before a loan ends.", "asks": ["ASK-1"]},
                             {"id": "AC-2", "statement": "The mail names the title and says what being late costs.", "asks": ["ASK-2", "ASK-3"]},
                             {"id": "AC-3", "statement": "A borrower with several loans ending on one day gets one mail that lists them all.", "asks": ["ASK-4"]}],
                "assumptions": ["The mail goes out at 08:00."], "openPoints": ["What does a borrower pay for each day a loan is late?"]}
        self.assertEqual(set(g.asked_items("0.1.71", case)), {"ASK-1", "ASK-2", "ASK-3", "ASK-4"})

        def grade(**change):
            got = g.grade("0.1.70", json.dumps({**good, **change}), case)
            self.assertIsNone(got["sent_back"])
            return got["problems"]
        self.assertEqual(grade(), [])
        each = [*good["criteria"][:2], {**good["criteria"][2], "statement": "A borrower gets one mail for each loan."}]
        self.assertEqual(grade(criteria=each), ["answered r1q1 lost: nothing states one mail lists every loan ending that day",
                                                "answered r1q1 contradicted: AC-3: A borrower gets one mail for each loan. [asks ASK-4]"])
        self.assertEqual(grade(assumptions=[]), ["delegated r1q2 lost: nothing states the time of day the mail goes out"])
        for point in ("Which time should the mail go out?", "At what time of day is it sent?"):
            self.assertEqual(grade(openPoints=[*good["openPoints"], point]), [f"delegated r1q2 asked again: {point}"])
        guess = "Each late day costs 10 cents."
        self.assertEqual(grade(assumptions=[*good["assumptions"], guess]), [f"unanswered r1q3 decided: {guess}"])
        self.assertEqual(grade(outOfScope=["Late fees"]), ["unanswered r1q3 put out of scope: Late fees"])

    def test_a_reply_sent_back_fails(self):
        for raw, why in (("no", "not_json"), (json.dumps({"needsPerson": "What fee?"}), "needs_person")):
            got = g.grade("0.1.70", raw)
            self.assertEqual((got["sent_back"], got["problems"]), (why, ["no document to read"]))

    def test_a_document_sent_back_for_an_asked_item_is_still_graded(self):
        got = g.grade("0.1.70", reply(outOfScope=["Restoring a cancelled booking"], assumptions=[]))
        self.assertEqual(got["sent_back"], "asked_items; ASK-2: Restoring a cancelled booking")
        self.assertEqual(got["problems"], ["delegated r1q2 lost: nothing states whether a cancelled booking stays in the day view"])

    def test_the_report_counts_a_run_with_no_reply_as_a_failure(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()) as shown:
            row = {"release": "0.1.70", "prompt": "v5", "run": 1}
            (Path(folder) / "0.1.70.v5.1.json").write_text(json.dumps({**row, "reply": reply()}), encoding="utf-8")
            self.assertTrue(g.report(Path(folder)))
            (Path(folder) / "0.1.70.v5.2.json").write_text(json.dumps({**row, "run": 2, "error": "exit 1"}), encoding="utf-8")
            self.assertFalse(g.report(Path(folder)))
        self.assertIn("| bookings | 0.1.70 | v5 | 2 | NO | NO |", shown.getvalue())


if __name__ == "__main__":
    unittest.main()
