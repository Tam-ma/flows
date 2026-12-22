"""review/status.yaml: the record of flow reviews (tools/review_status.py)."""
import contextlib
import io
import json
import sys
import unittest
import unittest.mock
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
LEGACY = b"schema_version: 2\nepic: D15\njobs:\n  triage:\n    status: pending\n"


def registry(engine: str) -> bytes:
    """engine-features.json pinning every product at this engine number."""
    return json.dumps({"schema": rs.features.SCHEMA, "features": {},
                       "targets": {"brain": {"engine": engine}, "lite": {"engine": engine, "gateway": "1.0.0"},
                                   "desktop": {"engine": engine, "release": "1.0.0", "floor": "1.0.0", "floor_engine": engine}}}).encode()


class Schema(unittest.TestCase):
    def found(self, data: bytes, tree=None):
        return rs.problems(tree or TREE, {**(tree or TREE), FILE: data})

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
        self.assertTrue(self.found(LEGACY))

    def test_duplicate_keys_and_anchors(self):
        twice = status(entry()).replace(b"    date:", b"    reviewer: gpt-6.3-astra\n    date:")
        for data in (twice, status(entry()).replace(b"reviewer: gpt", b"reviewer: &who gpt"),
                     status(entry()).replace(b"  - flow: brain", b"  - &e flow: brain"),
                     status(entry()) + b"  - *e\n", status(entry()) + b"  - <<: *e\n",
                     status(entry()).replace(b"    date:", b"    <<: *e\n    date:"),
                     status(entry()).replace(b"version: 1.1.0", b"version: *v")):
            found = self.found(data)
            self.assertTrue(found and all(p.startswith(f"{FILE}: ") for p in found), (data, found))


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

    def test_the_version_that_needs_a_review_is_the_active_one_not_the_newest(self):
        # The pinned tamma can't run 1.1.0 (it needs engine >=2), so 1.0.0 is the version that becomes active.
        tree = {**TREE, "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "engine-features.json": registry("1")}
        base = {**tree, "enabled.json": flags(research=False), FILE: status()}
        head = {**base, "enabled.json": flags(research=True)}
        self.assertEqual(rs.problems(base, head), [
            f"{FILE}: enabled.json opens brain research, and there is no entry with reviewed true for brain/research 1.0.0"])
        self.assertTrue(rs.problems(base, {**head, FILE: status(entry())}))
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(version="1.0.0"))}), [])

    def test_opening_a_flow_whose_versions_are_all_held_needs_its_newest_reviewed(self):
        tree = {**TREE, "brain/research/1.0.0.json": brain(v="1.0.0", requires={"engine": ">=2"}),
                "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "engine-features.json": registry("1")}
        base = {**tree, "enabled.json": flags(research=False), FILE: status()}
        head = {**base, "enabled.json": flags(research=True)}
        self.assertEqual(rs.problems(base, head), [
            f"{FILE}: enabled.json opens brain research, and there is no entry with reviewed true for brain/research 1.1.0"])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry())}), [])

    def test_a_pin_move_that_changes_an_open_flows_version_is_a_note(self):
        tree = {**TREE, "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "enabled.json": flags(research=True)}
        base = {**tree, "engine-features.json": registry("1"), FILE: status(entry(version="1.0.0"))}
        head = {**base, "engine-features.json": registry("2")}
        self.assertEqual(rs.problems(base, head), [])
        self.assertEqual(rs.notes(base, head), [
            f"{FILE}: brain research now runs 1.1.0, and there is no entry with reviewed true for brain/research 1.1.0"])
        self.assertEqual(rs.notes(base, {**head, FILE: status(entry(version="1.0.0"), entry())}), [])
        self.assertEqual(rs.notes(base, base), [])

    def test_a_new_flow_is_off_or_reviewed(self):
        base = {**TREE, FILE: status()}
        head = {**base, "brain/triage/1.0.0.json": brain(id="triage", v="1.0.0")}
        self.assertEqual(rs.problems(base, head), [
            f"{FILE}: brain triage is new and on, and there is no entry with reviewed true for brain/triage 1.0.0"])
        self.assertEqual(rs.problems(base, {**head, "enabled.json": flags(triage=False)}), [])
        self.assertEqual(rs.problems(base, {**head, "enabled.json": flags(triage=True)}), [
            f"{FILE}: enabled.json opens brain triage, and there is no entry with reviewed true for brain/triage 1.0.0"])
        reviewed = status(entry(flow="brain/triage", version="1.0.0"))
        self.assertEqual(rs.problems(base, {**head, FILE: reviewed}), [])
        new_lite = {**base, "lite/reference/1.1.0.json": pack("1.1.0", (("lite-coding", "1.2.0"), ("lite-fix", "1.0.0")))}
        self.assertEqual(rs.problems(base, new_lite), [
            f"{FILE}: lite lite-fix is new and on, and there is no entry with reviewed true for lite/lite-fix 1.0.0"])
        self.assertEqual(rs.problems(base, {**new_lite, "enabled.json": json.dumps({"lite": {"lite-fix": False}}).encode()}), [])

    def test_a_workflow_in_two_active_packs_needs_each_version_reviewed(self):
        tree = {**TREE, "lite/other/1.0.0.json": pack(workflows=(("lite-coding", "2.0.0"),))}
        base = {**tree, "enabled.json": json.dumps({"lite": {"lite-coding": False}}).encode(), FILE: status()}
        head = {**base, "enabled.json": b"{}"}
        self.assertEqual(rs.problems(base, head), [
            f"{FILE}: enabled.json opens lite lite-coding, and there is no entry with reviewed true for lite/lite-coding 1.2.0",
            f"{FILE}: enabled.json opens lite lite-coding, and there is no entry with reviewed true for lite/lite-coding 2.0.0"])
        one = status(entry(flow="lite/lite-coding", version="1.2.0"))
        self.assertEqual(len(rs.problems(base, {**head, FILE: one})), 1)
        both = status(entry(flow="lite/lite-coding", version="1.2.0"), entry(flow="lite/lite-coding", version="2.0.0"))
        self.assertEqual(rs.problems(base, {**head, FILE: both}), [])

    def test_flows_already_on_or_closing_are_not_touched(self):
        base = {**TREE, "enabled.json": flags(research=True), FILE: status()}
        self.assertEqual(rs.problems(base, base), [])
        self.assertEqual(rs.problems(base, {**base, "enabled.json": flags(research=False)}), [])


class AppendOnly(unittest.TestCase):
    MOVED = f"{FILE}: entry 1 of the base was changed, removed or moved; entries are only added at the end"

    def test_entries_are_only_added(self):
        base = {**TREE, FILE: status(entry(version="1.0.0"))}
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0"), entry())}), [])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry())}), [self.MOVED])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0", date="2026-12-21"))}), [self.MOVED])
        self.assertEqual(rs.problems(base, {k: v for k, v in base.items() if k != FILE}), [f"{FILE}: is missing"])

    def test_no_reordering_and_no_insert_in_the_middle(self):
        lite = entry(flow="lite/lite-coding", version="1.2.0")
        base = {**TREE, FILE: status(entry(version="1.0.0"), entry())}
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(), entry(version="1.0.0"))}), [self.MOVED])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0"), lite, entry())}),
                         [self.MOVED.replace("entry 1 ", "entry 2 ")])
        self.assertEqual(rs.problems(base, {**base, FILE: status(entry(version="1.0.0"), entry(), lite)}), [])

    def test_the_switch_from_the_old_tracker_is_allowed(self):
        base = {**TREE, FILE: LEGACY}
        self.assertEqual(rs.problems(base, {**base, FILE: status()}), [])

    def test_any_other_base_it_cannot_read_is_an_error(self):
        for bad in (b"schema: other\nreviews: []\n", b"jobs:\n  triage: {}\n", b"schema_version: 2\n", b"\xff"):
            base = {**TREE, FILE: bad}
            self.assertEqual(rs.problems(base, {**base, FILE: status()}),
                             [f"{FILE}: the base's file is neither this schema nor the old tracker, so what was added can't be told"], bad)


class InTheCheck(unittest.TestCase):
    def test_a_flow_branch_may_not_change_it(self):
        base = {FILE: status()}
        self.assertEqual(cr.beyond_a_publish("flow/brain-research-1.1.0", base, {FILE: status(entry())}, {}),
                         [f"{FILE}: a flow/* branch changes only flow versions, their sub-flow sources and pins, their expected results and own cases, "
                          "and engine-needs.json, as plain files"])

    RULE = "enabled.json: a flow/* branch changes only flow versions, their sub-flow sources and pins, their expected results and own cases, and engine-needs.json, as plain files"

    def test_a_flow_branch_may_add_its_own_new_id_as_false(self):
        base = {**TREE, "enabled.json": flags(research=True), FILE: status()}
        new = {**base, "brain/triage/1.0.0.json": brain(id="triage", v="1.0.0")}
        on = lambda **f: {**new, "enabled.json": flags(research=True, **f)}
        branch = "flow/brain-triage-1.0.0"
        self.assertEqual(cr.beyond_a_publish(branch, base, on(triage=False), {}), [])
        self.assertEqual(rs.problems(base, on(triage=False)), [])
        self.assertEqual(cr.beyond_a_publish(branch, base, on(triage=True), {}), [self.RULE])
        self.assertEqual(cr.beyond_a_publish("flow/brain-other-1.0.0", base,
                                             {**on(triage=False), "brain/other/1.0.0.json": brain(id="other", v="1.0.0")}, {}), [self.RULE])
        self.assertEqual(cr.beyond_a_publish(branch, base, {**on(triage=False), "enabled.json": flags(research=False, triage=False)}, {}),
                         [self.RULE])
        self.assertEqual(cr.beyond_a_publish(branch, base, {**new, "enabled.json": flags(triage=False)}, {}), [self.RULE])
        # Not a new id: a published flow's line is not the branch's to add.
        self.assertEqual(cr.beyond_a_publish("flow/brain-research-1.2.0", base,
                                             {**base, "brain/research/1.2.0.json": brain(v="1.2.0"),
                                              "enabled.json": flags(research=True, other=False)}, {}), [self.RULE])
        self.assertEqual(cr.beyond_a_publish(branch, base, on(triage=False), {"enabled.json": "120000"}), [self.RULE])

    def test_a_lite_branch_may_add_its_packs_new_workflows_as_false(self):
        base = {**TREE, FILE: status()}
        head = {**base, "lite/reference/1.1.0.json": pack("1.1.0", (("lite-coding", "1.2.0"), ("lite-fix", "1.0.0")))}
        lite = lambda **f: {**head, "enabled.json": json.dumps({"lite": f}).encode()}
        branch = "flow/lite-reference-1.1.0"
        self.assertEqual(cr.beyond_a_publish(branch, base, lite(**{"lite-fix": False}), {}), [])
        self.assertEqual(cr.beyond_a_publish(branch, base, lite(**{"lite-fix": True}), {}), [self.RULE])
        self.assertEqual(cr.beyond_a_publish(branch, base, lite(**{"lite-coding": False}), {}), [self.RULE])
        self.assertEqual(cr.beyond_a_publish("flow/lite-other-1.0.0", base,
                                             {**lite(**{"lite-fix": False}), "lite/other/1.0.0.json": pack()}, {}), [self.RULE])

    def run_check(self, base, head, *args):
        err = io.StringIO()
        with unittest.mock.patch.object(cr, "commit_tree", return_value=base), \
             unittest.mock.patch.object(cr, "work_tree", return_value=head), \
             unittest.mock.patch.object(cr, "problems", return_value=[]), \
             unittest.mock.patch.object(cr, "changed_modes", return_value={}), \
             unittest.mock.patch.object(cr, "step_output_problems", return_value=([], [])), \
             contextlib.redirect_stderr(err):
            code = cr.main(["--structure-only", *args])
        return code, err.getvalue()

    def test_the_structure_check_fails_on_it_and_prints_its_notes(self):
        base = {**TREE, "enabled.json": flags(research=False), FILE: status()}
        code, err = self.run_check(base, {**base, "enabled.json": flags(research=True)})
        self.assertEqual(code, 1)
        self.assertIn(f"FAIL  {FILE}: enabled.json opens brain research", err)
        code, err = self.run_check(base, {**base, "enabled.json": flags(research=True), FILE: status(entry())})
        self.assertEqual(code, 0, err)
        moved = {**TREE, "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "enabled.json": flags(research=True),
                 "engine-features.json": registry("1"), FILE: status(entry(version="1.0.0"))}
        code, err = self.run_check(moved, {**moved, "engine-features.json": registry("2")})
        self.assertEqual(code, 0, err)
        self.assertIn(f"note  {FILE}: brain research now runs 1.1.0", err)

    def test_the_committed_record_passes(self):
        tree = cr.work_tree(ROOT)
        self.assertEqual(rs.problems(tree, tree), [])
        self.assertTrue(tree[FILE].startswith(f"schema: {rs.SCHEMA}\n".encode()))


if __name__ == "__main__":
    unittest.main()
