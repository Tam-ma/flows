import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import cases  # noqa: E402


def flow(*stages) -> bytes:
    return json.dumps({"customProperties": {"tamma:catalogSpec": {"stages": list(stages)}}}).encode()


def stage(sid, **more):
    return {"stage_id": sid, "title": sid, "kind": "work", **more}


DECLARED = stage("profile", result=["found", "none"],
                 output={"report": {"profile_result": {"enum": ["found", "none"]}}, "result_from": "profile_result"})
PLAIN = stage("select", result=["some", "none"])
SEATS = stage("vote", seats={"reviewers": 3})
EACH = stage("each", for_each={"from": "select"})
AFTER = stage("send", after=[{"call": "x"}])


def case_file(cases_: dict) -> bytes:
    return json.dumps(cases_).encode()


def expected(runs: dict, directives: dict | None = None) -> bytes:
    return json.dumps({"directives": directives or {}, "receipts": {}, "runs": runs}).encode()


def tree(cases_: dict, runs=None, directives=None, **more) -> dict:
    t = {"brain/x/1.0.0.json": flow(DECLARED, PLAIN, SEATS, EACH, AFTER),
         "brain/part/1.0.0.json": flow(stage("check", result=["ok", "unknown"],
                                             output={"report": {"check_result": {}}, "result_from": "check_result"})),
         "expected/brain/x/cases/1.0.0.json": case_file(cases_), **more}
    if runs is not None:
        t["expected/brain/x/1.0.0.json"] = expected(runs, directives)
    return t


INVALID = {"profile #2": {"kind": "await_human", "body": {"stage_id": "profile", "reason_code": "output_invalid"}}}


class ReceiptKeys(unittest.TestCase):
    """A case sets only receipt keys the engine reads for that stage."""

    def test_result_on_a_stage_with_a_declared_output_names_the_report_field(self):
        found = cases.problems(tree({"no hotspot": {"profile": {"receipt": {"result": "none"}}}}))
        self.assertEqual(found, ["expected/brain/x/cases/1.0.0.json: case 'no hotspot': profile: the engine does not "
                                 "read receipt.result there; set receipt.report.profile_result"])

    def test_result_where_the_engine_reads_it(self):
        # A stage with results and no declared output takes receipt.result, and so does a stage with seats.
        ok = {"none": {"select": {"receipt": {"result": "none"}}},
              "rejected": {"vote": {"receipt": {"result": "rejected", "votes": {"approved": 1, "rejected": 2}}}},
              "via report": {"profile": [{"receipt": {"report": {"profile_result": "none"}}}, {}]}}
        self.assertEqual(cases.problems(tree(ok)), [])

    def test_keys_only_some_stages_read(self):
        bad = {"votes": {"select": {"receipt": {"votes": {"approved": 1}}}},
               "items": {"select": {"receipt": {"items": []}}},
               "calls": {"select": {"receipt": {"calls": []}}},
               "an undeclared field": {"profile": {"receipt": {"report": {"profile": "none"}}}}}
        found = cases.problems(tree(bad))
        self.assertEqual(len(found), 4, found)
        self.assertTrue(any("receipt.report.profile: set receipt.report.<field> only for profile_result" in f for f in found))
        ok = {"items": {"each": {"receipt": {"items": []}}}, "calls": {"send": {"receipt": {"calls": []}}}}
        self.assertEqual(cases.problems(tree(ok)), [])

    def test_a_report_value_the_stage_does_not_declare(self):
        # A wrong value is refused as output_invalid, and a failed route or a silent retry can hide that in the runs.
        bad = {"typo": {"profile": [{"receipt": {"report": {"profile_result": "nonee"}}}, {}]},
               "no report here": {"select": {"receipt": {"report": {"x": "y"}}}}}
        found = cases.problems(tree(bad))
        self.assertEqual(found, [
            "expected/brain/x/cases/1.0.0.json: case 'typo': profile: receipt.report.profile_result is not a value "
            "the stage declares for it",
            "expected/brain/x/cases/1.0.0.json: case 'no report here': select: the stage declares no report; leave "
            "receipt.report out"])

    def test_a_sub_flow_stage_by_flow_and_by_plain_id(self):
        bad = {"a": {"part/check": {"receipt": {"result": "unknown"}}}, "b": {"check": {"receipt": {"result": "unknown"}}}}
        found = cases.problems(tree(bad))
        self.assertEqual(len(found), 2, found)
        self.assertTrue(all("set receipt.report.check_result" in f for f in found))

    def test_stages_it_cannot_find_and_other_keys_are_left_alone(self):
        ok = {"a": {"elsewhere": {"receipt": {"result": "x"}}, "*": {"receipt": {"result": "x"}}, "$inputs": {"a": 1},
                    "$capabilities": ["result"]},
              "b": {"select": {"choice": "stop"}}, "c": {"profile": {"receipt": {"status": "failed"}}}}
        self.assertEqual(cases.problems(tree(ok)), [])

    def test_a_flows_shared_cases_file_counts_for_each_version(self):
        t = tree({}, **{"expected/brain/x/cases.json": case_file({"n": {"profile": {"receipt": {"result": "none"}}}})})
        del t["expected/brain/x/cases/1.0.0.json"]
        self.assertEqual(len(cases.problems(t)), 1)


class CasesReachTheirResult(unittest.TestCase):
    """A run of a case does not end its stubbed reply in output_invalid, unless the case says it is for that."""

    def test_an_output_invalid_run_is_refused(self):
        runs = {"v3, no hotspot": ["profile #1", "  -> profile succeeded #2", "profile #2"],
                "v3, no hotspot, sub-flows": ["profile #1"]}
        found = cases.problems(tree({"no hotspot": {"select": {"receipt": {"result": "none"}}}}, runs, INVALID))
        self.assertEqual(found, ["expected/brain/x/1.0.0.json: run 'v3, no hotspot': profile's reply was refused as "
                                 "output_invalid, so case 'no hotspot' does not reach the result it sets"])

    def test_a_case_for_output_invalid_and_runs_of_no_case_are_left_alone(self):
        runs = {"v3, a malformed reply gives output_invalid": ["profile #2"], "v3, everything passes": ["profile #2"],
                "v3, the token is invalid": ["profile #2"]}
        c = {"a malformed reply gives output_invalid": {"select": {"receipt": {"result": "none"}}},
             "the token is invalid": {"select": {"receipt": {"result": "none"}}}}
        found = cases.problems(tree(c, runs, INVALID))
        # Only a name that says output_invalid is for it; "invalid" alone is not.
        self.assertEqual(len(found), 1, found)
        self.assertIn("case 'the token is invalid'", found[0])

    def test_the_longest_case_name_owns_a_run(self):
        runs = {"v1, a, b": ["profile #2"]}
        c = {"a": {"select": {"receipt": {"result": "none"}}}, "a, b": {"select": {"receipt": {"result": "none"}}}}
        found = cases.problems(tree(c, runs, INVALID))
        self.assertEqual(len(found), 1)
        self.assertIn("case 'a, b'", found[0])

    def test_unreadable_files_are_left_to_the_other_checks(self):
        t = tree({}, **{"expected/brain/x/1.0.0.json": b"not json", "expected/brain/x/cases/1.0.0.json": b"[]"})
        self.assertEqual(cases.problems(t), [])


if __name__ == "__main__":
    unittest.main()
