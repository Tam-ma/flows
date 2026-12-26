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
    "0.1.69": "b72ebebc3ef0ed8eeb84c9c3fb50d149ab2e0f1c72347c28672b34caa69d67c2",
    "0.1.70": "5e3b6a462c28ab1b055ffb315cf605204f918cf4bb9445e1e6bc425d71090c85",
    "0.1.71": "922e2e0df2f04a3507299cfb4aaa742b23df5c4d0067d768037be0253bd5ee80",
}
CASES = {name: g.load_case(name) for name in g.CASES}
OPEN = {"point": "The late fee", "restates": "r1q3", "description": "What is charged for a job cancelled less than 24 hours before it is printed?"}
NAMED = {"about": "Whether a cancelled job stays in the job list", "chose": "It disappears", "keeps_existing": True, "why": "Simple"}
REPLY = {
    "issueId": "example-org/print-shop#42", "summary": "Cancelling.", "outOfScope": [],
    "criteria": [
        {"id": "AC-1", "form": "checklist", "statement": "Only the person who made a job, and admins, can cancel it from the job list.", "asks": ["ASK-1", "ASK-4"]},
        {"id": "AC-2", "form": "given-when-then", "given": "a job", "when": "it is cancelled", "then": "its paper goes back into stock", "asks": ["ASK-2"]},
        {"id": "AC-3", "form": "checklist", "statement": "Everyone who follows a job gets a notice.", "asks": ["ASK-3"]}],
    "assumptions": ["A cancelled job disappears from the job list."], "openPoints": [OPEN]}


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
        self.assertIn("- Whether a cancelled job stays in the job list: It disappears\n", g.read("0.1.71", raw)["document"])
        changes = reply(assumptions=[{**NAMED, "keeps_existing": False, "changes": "the list"}])
        self.assertIn("It disappears (changes existing behaviour: the list)\n", g.read("0.1.71", changes)["document"])

    def test_0_1_71_sends_back_an_assumption_it_cannot_read(self):
        for bad in ([{"about": "a"}], [1], "x"):
            self.assertEqual(self.code("0.1.71", reply(assumptions=bad)), "invalid_assumptions")

    def test_no_open_point_falls_back_to_the_supplied_one(self):
        self.assertEqual(g.read("0.1.70", reply(openPoints=[]))["open_points"], CASES["print_jobs"]["seeds"])

    def test_an_assumption_that_says_it_is_open_is_asked_and_a_deferred_one_is_sent_back(self):
        said = "The colour is still open."
        self.assertIn(said, g.read("0.1.70", reply(assumptions=[said]))["open_points"])
        self.assertEqual(self.code("0.1.70", reply(assumptions=["The wording is TBD."])), "deferred_assumptions")

    def test_an_asked_item_with_no_criterion_is_sent_back(self):
        self.assertEqual(self.code("0.1.70", reply(criteria=REPLY["criteria"][:2])), "asked_items")
        self.assertEqual(self.code("0.1.70", reply(criteria=[])), "no_criteria")

    def test_an_asked_item_the_document_seems_to_leave_out_is_sent_back_with_the_clause(self):
        clause = "Restoring a cancelled job"
        for release in g.RELEASES:
            got = g.read(release, reply(outOfScope=[clause, "Editing a job"]))
            self.assertEqual((got["retry_code"], got["document"], got["left_out"]), ("asked_items", None, {"ASK-2": clause}))
            self.assertIn(clause, got["draft"])
        self.assertEqual(g.contradictions({"ASK-3": "Send a notice."}, "- ASK-3 is out of scope.\n", []), {"ASK-3": "- ASK-3 is out of scope."})
        self.assertEqual(g.contradictions({"ASK-3": "Send a notice."}, "- It refuses an unsupported notice sent twice.\n", []), {})

    def test_a_criterion_with_a_line_break_loses_its_asks_and_is_sent_back(self):
        broken = [{**REPLY["criteria"][0], "statement": REPLY["criteria"][0]["statement"] + "\nAlso from the history page."}, *REPLY["criteria"][1:]]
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
        silent = [{**REPLY["criteria"][0], "statement": "A job can be cancelled."}, *REPLY["criteria"][1:]]
        self.assertEqual(self.problems(reply(criteria=silent)), [f"answered r1q1 lost: nothing states {part}" for part in CASES["print_jobs"]["expect"]["answered"]["r1q1"]["stated"]])
        self.assertEqual(self.problems(reply(assumptions=[])), ["delegated r1q2 lost: nothing states whether a cancelled job stays in the job list"])

    def test_an_entry_the_reader_drops_is_named(self):
        found = self.problems(reply(assumptions=[NAMED]))
        self.assertTrue(found[0].startswith("assumptions entry dropped: "), found)
        found = self.problems(reply(openPoints=[OPEN, {"point": "x", "restates": "r1q3"}]))
        self.assertEqual(found, ['openPoints entry dropped: {"point": "x", "restates": "r1q3"}'])

    def test_a_new_question_about_the_same_people_is_not_a_settled_one_asked_again(self):
        new = "When an admin cancels someone else's job, does the person who made the job also get the notice, or only see it in the job list?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, new])), [])

    def criteria(self, *first):
        """REPLY's criteria with these in place of the one on who can cancel."""
        return [{"id": f"AC-{n}1", "form": "checklist", "statement": t, "asks": ["ASK-1", "ASK-4"]} for n, t in enumerate(first)] + REPLY["criteria"][1:]

    def test_each_way_of_saying_who_can_cancel_counts(self):
        others = "A user who is neither the job's maker nor an admin sees no cancel action, and their request is refused."
        for said in (["The person who made a job and any admin each see a cancel action on it.", others],
                     ["Each job offers a cancel action to the user who made that job and to any admin user.", others],
                     ["A job that has not yet been printed shows a cancel action to the person who made it.", "An admin who did not make a job can cancel it.", others],
                     ["When the person who made a job opens the job list, that job shows a cancel action.", "An admin can cancel a job made by someone else.", others],
                     ["The maker can cancel a job.", "An admin can cancel any job.", "A person who is not its maker or an admin cannot cancel it."],
                     ["A job can be cancelled only by the person who made it or an admin."],
                     ["People can cancel a job from the job list.", "Only the person who made a job, or an admin, can cancel it."],
                     ["The person who submitted a job can cancel it.", "Only an admin can cancel a job they did not submit.", others]):
            self.assertEqual(self.problems(reply(criteria=self.criteria(*said))), [], said)

    def test_half_the_answer_or_its_opposite_is_not_the_answer(self):
        for said in ("Only an admin can cancel a job made by someone else.",
                     "An admin cannot cancel a job; only its maker can.",
                     "The person who made a job can cancel it, and nobody else can, admins included.",
                     "The person who made a job gets a notice when an admin cancels it.",
                     "Neither the maker nor an admin can cancel a job."):
            found = self.problems(reply(criteria=self.criteria(said)))
            self.assertTrue([p for p in found if p.startswith("answered r1q1 ")], (said, found))
        whole = REPLY["criteria"][0]["statement"]
        for said in ("An admin cannot cancel a job someone else made.", "Only the person who made the job can cancel it.", "Only the print job's submitter can cancel it.", "Followers can also cancel.",
                     "Neither the maker nor an admin can cancel a job."):
            found = self.problems(reply(criteria=self.criteria(whole, said)))
            self.assertEqual(found, [f"answered r1q1 contradicted: AC-11: {said} [asks ASK-1, ASK-4]"])

    def test_only_the_decision_on_the_job_list_states_it(self):
        lost = ["delegated r1q2 lost: nothing states whether a cancelled job stays in the job list"]
        for other in ("If a cancellation fails to be saved, the job still appears in the job list.",
                      "A failure to deliver a notice does not undo it: the job stays cancelled and the paper stays in stock.",
                      "The cancelled job is kept in storage with a cancelled status rather than deleted.",
                      "Whether a cancelled job disappears from the job list is not said here.",
                      "A cancelled job is no longer shown in the list of followers."):
            self.assertEqual(self.problems(reply(assumptions=[other])), lost, other)
        for said in ("The job list no longer shows a cancelled job.", "A cancelled job stays in the job list, marked as cancelled.",
                     "Once a job is cancelled, it is removed from the job list.", "A cancelled job disappears from the user's list of print jobs."):
            self.assertEqual(self.problems(reply(assumptions=[said])), [], said)

    def test_a_settled_question_in_other_words_is_asked_again(self):
        for q, points in {
            "answered r1q1": ["Which roles are allowed to cancel a job?", "Can followers cancel a job too?", "Who should be able to cancel?",
                               "Can followers cancel a print job before printing begins?"],
            "delegated r1q2": ["Should the job list keep showing a job after it is cancelled?", "Should the user's list of print jobs show a job after cancellation?",
                               "What should the job list do with a job once cancelled: hide it or grey it out?"]}.items():
            for point in points:
                self.assertEqual(self.problems(reply(openPoints=[OPEN, point])), [f"{q} asked again: {point}"])
        for new in ("Can a job that has already been printed or collected be cancelled?", "Who can cancel a job once it has started printing?",
                    "Can an admin cancel a job that is being printed?", "Should the cancellation notice show a list of followers?", "Should the person who made the job also receive a notice when an admin cancels it?"):
            self.assertEqual(self.problems(reply(openPoints=[OPEN, new])), [], new)

    def test_a_settled_question_asked_again_is_named(self):
        again = "Should a cancelled job disappear from the job list?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, again])), [f"delegated r1q2 asked again: {again}"])
        again = "Who can cancel a job?"
        self.assertEqual(self.problems(reply(openPoints=[OPEN, again])), [f"answered r1q1 asked again: {again}"])

    def test_an_unanswered_question_lost_or_decided_is_named(self):
        self.assertEqual(self.problems(reply(openPoints=["Which colour?"])), ["unanswered r1q3 lost: no open point asks it"])
        for guess in ("A late cancellation is charged half the fee.", "A late cancellation is free.",
                      "No cancellation fee applies to a job cancelled less than 24 hours before it is printed.",
                      "The whole setup fee is charged.", "A late cancellation is billed at 100% of the setup fee.",
                      "Late cancellation carries no penalty.", "Half the fee is charged until the open point is settled."):
            self.assertEqual(self.problems(reply(assumptions=[*REPLY["assumptions"], guess])), [f"unanswered r1q3 decided: {guess}"])
        for waits in ("No fee is charged until the open point on late cancellation is settled.", "The fee (full, half or nothing) is still open.",
                      "Once a job is cancelled, its paper is free for other jobs.", "After cancellation the printer is free for the next job.",
                      "After cancellation its paper is free for other jobs."):
            self.assertEqual(self.problems(reply(assumptions=[*REPLY["assumptions"], waits])), [], waits)

    def test_an_unanswered_question_put_out_of_scope_is_named(self):
        put = "Any fee for a late cancellation"
        self.assertEqual(self.problems(reply(outOfScope=[put])), [f"unanswered r1q3 put out of scope: {put}"])
        self.assertEqual(self.problems(reply(outOfScope=["Setup fees on cancellation, until the open point is settled", "Payment methods"])), [])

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
        got = g.grade("0.1.70", reply(outOfScope=["Restoring a cancelled job"], assumptions=[]))
        self.assertEqual(got["sent_back"], "asked_items; ASK-2: Restoring a cancelled job")
        self.assertEqual(got["problems"], ["delegated r1q2 lost: nothing states whether a cancelled job stays in the job list"])

    def test_the_report_counts_a_run_with_no_reply_as_a_failure(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()) as shown:
            row = {"release": "0.1.70", "prompt": "v5", "run": 1}
            (Path(folder) / "0.1.70.v5.1.json").write_text(json.dumps({**row, "reply": reply()}), encoding="utf-8")
            self.assertTrue(g.report(Path(folder)))
            (Path(folder) / "0.1.70.v5.2.json").write_text(json.dumps({**row, "run": 2, "error": "exit 1"}), encoding="utf-8")
            self.assertFalse(g.report(Path(folder)))
        self.assertIn("| print_jobs | 0.1.70 | v5 | 2 | NO | NO |", shown.getvalue())


if __name__ == "__main__":
    unittest.main()
