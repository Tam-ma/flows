"""review/status.yaml: the record of flow reviews (tools/review_status.py)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
import review_status as rs  # noqa: E402

FILE = rs.FILE


def brain(id="research", v="1.1.0", **more) -> bytes:
    return json.dumps({"definitionId": id, "name": "Research", "requires": {"engine": ">=1"},
                       "customProperties": {"tamma:flowVersion": v}, **more}).encode()


def pack(v="1.0.0", workflows=(("lite-coding", "1.2.0"),)) -> bytes:
    return json.dumps({"pack_id": "reference", "version": v,
                       "workflows": [{"workflow_id": w, "version": wv, "requires": {"engine": ">=1"}} for w, wv in workflows]}).encode()


def entry(flow="brain/research", version="1.1.0", reviewed="true", reviewer="gpt-6.3-astra", date="2026-12-22", **more) -> str:
    fields = {"flow": flow, "version": version, "reviewed": reviewed, "reviewer": reviewer, "date": date, **more}
    lines = [f"{k}: {v}" for k, v in fields.items() if v is not None]
    return "  - " + "\n    ".join(lines) + "\n"


def status(*entries: str) -> bytes:
    body = "".join(entries)
    return (f"schema: {rs.SCHEMA}\n" + ("reviews:\n" + body if body else "reviews: []\n")).encode()


def flags(**brain_flags) -> bytes:
    return json.dumps({"brain": brain_flags}).encode()


TREE = {"brain/research/1.0.0.json": brain(v="1.0.0"), "brain/research/1.1.0.json": brain(),
        "lite/reference/1.0.0.json": pack()}


class Schema(unittest.TestCase):
    def found(self, data: bytes, tree=None):
        return rs.problems({}, {**(tree or TREE), FILE: data})

    def test_an_empty_record_and_a_good_entry_pass(self):
        self.assertEqual(self.found(status()), [])
        self.assertEqual(self.found(status(entry(), entry(version="1.0.0"))), [])
        self.assertEqual(self.found(status(entry(flow="lite/lite-coding", version="1.2.0"))), [])

    def test_exactly_the_five_keys(self):
        for bad, field in ((entry(notes="fine"), "notes"), (entry(grade="A"), "grade"), (entry(reviewer=None), "reviewer"),
                           (entry(date=None), "date")):
            found = self.found(status(bad))
            self.assertTrue(any(f"entry 1: {field}" in p or "entry 1: has exactly" in p for p in found), (field, found))

    def test_each_value(self):
        for kw, field in (({"reviewed": "false"}, "reviewed"), ({"reviewed": "yes"}, "reviewed"), ({"date": "2026-13-01"}, "date"),
                          ({"date": "2026-02-30"}, "date"), ({"date": "22/12/2026"}, "date"), ({"version": "1.1"}, "version"),
                          ({"reviewer": "has spaces in it"}, "reviewer"), ({"flow": "research"}, "flow")):
            found = self.found(status(entry(**kw)))
            self.assertEqual(found, [f"{FILE}: entry 1: {field} " + rs.WANT[field]], kw)

    def test_the_flow_and_version_exist(self):
        self.assertEqual(self.found(status(entry(version="9.9.9"))), [f"{FILE}: entry 1: no flow version here has this flow and version"])
        self.assertEqual(self.found(status(entry(flow="brain/gone"))), [f"{FILE}: entry 1: no flow version here has this flow and version"])
        self.assertEqual(self.found(status(entry(flow="lite/lite-coding", version="9.0.0"))),
                         [f"{FILE}: entry 1: no flow version here has this flow and version"])

    def test_one_entry_per_flow_and_version(self):
        self.assertEqual(self.found(status(entry(), entry(reviewer="other-model"))),
                         [f"{FILE}: entry 2: the same flow and version as entry 1"])

    def test_the_shape(self):
        for data in (b"reviews: []\n", b"schema: other\nreviews: []\n", status() + b"extra: 1\n", b"schema: x\n  - flow: a\n",
                     status(entry()).replace(b"  - flow", b"- flow"), status(entry()) + b"# a note\n"):
            found = self.found(data)
            self.assertTrue(found and all(p.startswith(f"{FILE}: ") for p in found), (data, found))

    def test_messages_hold_no_value_from_the_file(self):
        found = self.found(status(entry(flow="brain/SECRET-ID", reviewer="SECRET MODEL", date="SECRET", notes="SECRET")))
        self.assertTrue(found)
        self.assertNotIn("SECRET", json.dumps(found))

    def test_the_old_tracker_is_not_this_schema(self):
        self.assertTrue(self.found(b"schema_version: 2\nepic: D15\njobs:\n  triage:\n    status: pending\n"))


class Opening(unittest.TestCase):
    """A Brain or Lite flow that goes from false to on needs a review of the version that becomes active."""

    def test_opening_needs_the_active_version_reviewed(self):
        base = {**TREE, "enabled.json": flags(research=False), FILE: status()}
        for opened in (flags(research=True), flags()):  # set true, or its line removed
            head = {**base, "enabled.json": opened}
            self.assertEqual(rs.problems(base, head), [
                f"{FILE}: enabled.json opens brain research, and there is no entry with reviewed true for brain/research 1.1.0"])
            self.assertEqual(rs.problems(base, {**head, FILE: status(entry())}), [])
            # A review of an older version is not one of the version that becomes active.
            self.assertTrue(rs.problems(base, {**head, FILE: status(entry(version="1.0.0"))}))

    def test_a_lite_workflow_needs_its_version_in_the_active_pack(self):
        base = {**TREE, "enabled.json": json.dumps({"lite": {"lite-coding": False}}).encode(), FILE: status()}
        head = {**base, "enabled.json": json.dumps({"lite": {"lite-coding": True}}).encode()}
        self.assertEqual(rs.problems(base, head), [
            f"{FILE}: enabled.json opens lite lite-coding, and there is no entry with reviewed true for lite/lite-coding 1.2.0"])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(flow="lite/lite-coding", version="1.2.0"))}), [])

    def test_flows_already_on_or_closing_are_not_touched(self):
        base = {**TREE, "enabled.json": flags(research=True), FILE: status()}
        self.assertEqual(rs.problems(base, base), [])
        self.assertEqual(rs.problems(base, {**base, "enabled.json": flags(research=False)}), [])


class AppendOnly(unittest.TestCase):
    def test_entries_are_only_added(self):
        base = {**TREE, FILE: status(entry(version="1.0.0"))}
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0"), entry())}), [])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry())}),
                         [f"{FILE}: entry 1 of the base was changed or removed; entries are only added"])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0", date="2026-12-21"))}),
                         [f"{FILE}: entry 1 of the base was changed or removed; entries are only added"])
        self.assertEqual(rs.problems(base, {k: v for k, v in base.items() if k != FILE}), [f"{FILE}: is missing"])

    def test_the_switch_from_the_old_tracker_is_allowed(self):
        base = {**TREE, FILE: b"schema_version: 2\njobs:\n  triage:\n    status: pending\n"}
        self.assertEqual(rs.problems(base, {**base, FILE: status()}), [])


class InTheCheck(unittest.TestCase):
    def test_a_flow_branch_may_not_change_it(self):
        base = {FILE: status()}
        self.assertEqual(cr.beyond_a_publish("flow/brain-research-1.1.0", base, {FILE: status(entry())}, {}),
                         [f"{FILE}: a flow/* branch changes only flow versions, their expected results and engine-needs.json, "
                          "as plain files"])

    def test_the_check_runs_it_and_the_committed_record_passes(self):
        self.assertIn("review_status.problems(", (ROOT / "tools/check.py").read_text())
        tree = cr.work_tree(ROOT)
        self.assertEqual(rs.problems(tree, tree), [])
        self.assertTrue(tree[FILE].startswith(f"schema: {rs.SCHEMA}\n".encode()))


if __name__ == "__main__":
    unittest.main()
