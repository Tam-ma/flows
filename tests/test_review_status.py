"""review/status.yaml: the record of flow reviews (tools/review_status.py)."""
import contextlib
import hashlib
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


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def entry(flow="brain/research", version="1.1.0", reviewed="true", reviewer="gpt-6.3-astra", date="2026-12-22", of=None, **more) -> str:
    """An entry whose hash is that of `of`, the version's file, or of what TREE has at that flow and version."""
    if "sha256" not in more:
        path = f"{flow}/{version}.json"
        more["sha256"] = sha(of) if of else sha(TREE[path]) if path in TREE else LITE if flow == "lite/lite-coding" else "0" * 64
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
LITE = rs.playbook_sha256(json.loads(pack())["workflows"][0])
LEGACY = b"schema_version: 2\nepic: D15\njobs:\n  triage:\n    status: pending\n"


def registry(engine: str) -> bytes:
    """engine-features.json pinning every product at this engine number."""
    return json.dumps({"schema": rs.features.SCHEMA, "features": {},
                       "targets": {"brain": {"engine": engine}, "lite": {"engine": engine, "gateway": "1.0.0"},
                                   "desktop": {"engine": engine, "release": "1.0.0", "floor": "1.0.0", "floor_engine": engine}}}).encode()


def missing(why: str, flow: str, version: str, digest: str) -> str:
    return f"{FILE}: {why}, and there is no entry with reviewed true for {flow} {version} with sha256 {digest}"


class Schema(unittest.TestCase):
    def found(self, data: bytes, tree=None):
        return rs.problems(tree or TREE, {**(tree or TREE), FILE: data})

    def test_an_empty_record_and_a_good_entry_pass(self):
        self.assertEqual(self.found(status()), [])
        self.assertEqual(self.found(status(entry(), entry(version="1.0.0"))), [])
        self.assertEqual(self.found(status(entry(flow="lite/lite-coding", version="1.2.0"))), [])

    def test_exactly_these_keys(self):
        for bad, field in ((entry(notes="fine"), "notes"), (entry(grade="A"), "grade"), (entry(reviewer=None), "reviewer"),
                           (entry(date=None), "date")):
            found = self.found(status(bad))
            self.assertTrue(any(f"entry 1: {field}" in p or "entry 1: has exactly" in p for p in found), (field, found))

    def test_each_value(self):
        for kw, field in (({"reviewed": "false"}, "reviewed"), ({"reviewed": "yes"}, "reviewed"), ({"date": "2026-13-01"}, "date"),
                          ({"date": "2026-02-30"}, "date"), ({"date": "22/12/2026"}, "date"), ({"version": "1.1"}, "version"),
                          ({"reviewer": "has spaces in it"}, "reviewer"), ({"flow": "research"}, "flow"), ({"sha256": "ABC"}, "sha256"), ({"sha256": "a" * 63}, "sha256")):
            found = self.found(status(entry(**kw)))
            self.assertEqual(found, [f"{FILE}: entry 1: {field} " + rs.WANT[field]], kw)

    def test_the_flow_and_version_exist(self):
        self.assertEqual(self.found(status(entry(version="9.9.9"))), [f"{FILE}: entry 1: no flow version here has this flow and version"])
        self.assertEqual(self.found(status(entry(flow="brain/gone"))), [f"{FILE}: entry 1: no flow version here has this flow and version"])
        self.assertEqual(self.found(status(entry(flow="lite/lite-coding", version="9.0.0"))),
                         [f"{FILE}: entry 1: no flow version here has this flow and version"])

    def test_one_entry_per_content(self):
        self.assertEqual(self.found(status(entry(), entry(reviewer="other-model"))),
                         [f"{FILE}: entry 2: the same flow, version and sha256 as entry 1"])

    def test_an_entry_without_a_hash_is_history_only(self):
        old = {**TREE, FILE: status(entry(sha256=None))}
        self.assertEqual(rs.problems(old, old), [])
        self.assertEqual(rs.problems(old, {**old, FILE: status(entry(sha256=None), entry())}), [])
        self.assertEqual(self.found(status(entry(sha256=None))), [f"{FILE}: entry 1: a new entry has the sha256 of the content reviewed"])
        self.assertEqual(rs.problems(old, {**old, FILE: status(entry(sha256=None), entry(sha256=None))}),
                         [f"{FILE}: entry 2: a new entry has the sha256 of the content reviewed"])

    def test_a_new_entry_is_for_the_content_here(self):
        """A version changed after its review, before it is published: the entry no longer stands, even while it is off."""
        base = {**TREE, FILE: status(), "enabled.json": flags(triage=False)}
        first, second = brain(id="triage", v="1.0.0"), brain(id="triage", v="1.0.0", more=1)
        good = status(entry(flow="brain/triage", version="1.0.0", of=first))
        self.assertEqual(rs.problems(base, {**base, "brain/triage/1.0.0.json": first, FILE: good}), [])
        self.assertEqual(rs.problems(base, {**base, "brain/triage/1.0.0.json": second, FILE: good}),
                         [f"{FILE}: entry 1: its sha256 is not that of this flow version's content here"])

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
                missing("enabled.json opens brain research", "brain/research", "1.1.0", sha(TREE["brain/research/1.1.0.json"]))])
            self.assertEqual(rs.problems(base, {**head, FILE: status(entry())}), [])
            # A review of an older version is not one of the version that becomes active.
            self.assertTrue(rs.problems(base, {**head, FILE: status(entry(version="1.0.0"))}))

    def test_a_lite_workflow_needs_its_version_in_the_active_pack(self):
        base = {**TREE, "enabled.json": json.dumps({"lite": {"lite-coding": False}}).encode(), FILE: status()}
        head = {**base, "enabled.json": json.dumps({"lite": {"lite-coding": True}}).encode()}
        self.assertEqual(rs.problems(base, head), [
            missing("enabled.json opens lite lite-coding", "lite/lite-coding", "1.2.0", LITE)])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(flow="lite/lite-coding", version="1.2.0"))}), [])

    def test_the_version_that_needs_a_review_is_the_active_one_not_the_newest(self):
        # The pinned tamma can't run 1.1.0 (it needs engine >=2), so 1.0.0 is the version that becomes active.
        tree = {**TREE, "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "engine-features.json": registry("1")}
        base = {**tree, "enabled.json": flags(research=False), FILE: status()}
        head = {**base, "enabled.json": flags(research=True)}
        self.assertEqual(rs.problems(base, head), [
            missing("enabled.json opens brain research", "brain/research", "1.0.0", sha(TREE["brain/research/1.0.0.json"]))])
        self.assertEqual(len(rs.problems(base, {**head, FILE: status(entry(of=tree["brain/research/1.1.0.json"]))})), 1)
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(version="1.0.0"))}), [])

    def test_opening_a_flow_whose_versions_are_all_held_needs_its_newest_reviewed(self):
        tree = {**TREE, "brain/research/1.0.0.json": brain(v="1.0.0", requires={"engine": ">=2"}),
                "brain/research/1.1.0.json": brain(requires={"engine": ">=2"}), "engine-features.json": registry("1")}
        base = {**tree, "enabled.json": flags(research=False), FILE: status()}
        head = {**base, "enabled.json": flags(research=True)}
        self.assertEqual(rs.problems(base, head), [
            missing("enabled.json opens brain research", "brain/research", "1.1.0", sha(tree["brain/research/1.1.0.json"]))])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(of=tree["brain/research/1.1.0.json"]))}), [])

    def test_a_pin_move_that_changes_an_open_flows_version_fails(self):
        later = brain(requires={"engine": ">=2"})
        tree = {**TREE, "brain/research/1.1.0.json": later, "enabled.json": flags(research=True)}
        base = {**tree, "engine-features.json": registry("1"), FILE: status(entry(version="1.0.0"))}
        head = {**base, "engine-features.json": registry("2")}
        self.assertEqual(rs.problems(base, head), [missing("brain research now runs 1.1.0", "brain/research", "1.1.0", sha(later))])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(version="1.0.0"), entry(of=later))}), [])
        self.assertEqual(rs.problems(base, base), [])
        # And back: what an older pin makes active again is a version that becomes active too.
        self.assertEqual(len(rs.problems({**head, FILE: status()}, {**base, FILE: status()})), 1)

    def test_an_old_entry_without_a_hash_opens_nothing(self):
        base = {**TREE, "enabled.json": flags(research=False), FILE: status(entry(sha256=None))}
        head = {**base, "enabled.json": flags(research=True)}
        self.assertEqual(len(rs.problems(base, head)), 1)
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(sha256=None), entry())}), [])

    def test_a_new_version_of_a_flow_that_is_on(self):
        base = {**TREE, FILE: status(entry())}
        new = brain(v="1.2.0")
        head = {**base, "brain/research/1.2.0.json": new}
        self.assertEqual(rs.problems(base, head), [missing("brain research now runs 1.2.0", "brain/research", "1.2.0", sha(new))])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(), entry(version="1.2.0", of=new))}), [])
        # Changed after the review: the entry is for other content.
        changed = {**head, "brain/research/1.2.0.json": brain(v="1.2.0", more=1), FILE: status(entry(), entry(version="1.2.0", of=new))}
        self.assertEqual(len(rs.problems(base, changed)), 2)
        self.assertEqual(rs.problems(base, {**head, "enabled.json": flags(research=False)}), [])

    def test_a_held_new_version_is_a_note_until_it_becomes_active(self):
        base = {**TREE, "engine-features.json": registry("1"), FILE: status()}
        held = brain(v="1.2.0", requires={"engine": ">=2"})
        head = {**base, "brain/research/1.2.0.json": held}
        self.assertEqual(rs.review(base, head), ([], [
            f"{FILE}: brain research 1.2.0 is held back; the change that makes it active fails without an entry with its sha256 {sha(held)}"]))
        self.assertEqual(rs.review(base, {**head, FILE: status(entry(version="1.2.0", of=held))}), ([], []))
        self.assertEqual(len(rs.problems(head, {**head, "engine-features.json": registry("2")})), 1)

    def test_a_flag_that_lets_in_a_version_of_a_caller(self):
        """1.2.0 of an open flow waits only for the flow it starts to be switched on: opening that one activates both."""
        child = brain(id="facts", v="1.0.0")
        caller = brain(v="1.2.0", requires={"engine": ">=1", "flows": {"facts": "^1.0.0"}})
        base = {**TREE, "brain/facts/1.0.0.json": child, "brain/research/1.2.0.json": caller, "enabled.json": flags(facts=False),
                "subflows/lock.json": json.dumps({"schema": "tamma.subflow-lock.v1",
                                                  "calls": {"brain/research/1.2.0.json": {"facts": "1.0.0"}}}).encode(), FILE: status()}
        head = {**base, "enabled.json": flags(facts=True)}
        self.assertEqual(rs.problems(base, base), [])
        self.assertEqual(rs.problems(base, head), [
            missing("enabled.json opens brain facts", "brain/facts", "1.0.0", sha(child)),
            missing("brain research now runs 1.2.0", "brain/research", "1.2.0", sha(caller))])

    def test_a_version_an_active_one_pins_runs_too(self):
        """A sub_flow stage runs its exact pin, whatever the active version is."""
        spec = {"stages": [{"stage_id": "s", "kind": "work", "sub_flow": {"workflow_id": "facts", "version": "1.0.0"}}]}
        caller = brain(v="1.2.0", customProperties={"tamma:flowVersion": "1.2.0", "tamma:catalogSpec": spec})
        base = {**TREE, "brain/facts/1.0.0.json": brain(id="facts", v="1.0.0"), "brain/facts/1.1.0.json": brain(id="facts"), FILE: status()}
        head = {**base, "brain/research/1.2.0.json": caller,
                "subflows/lock.json": json.dumps({"schema": "tamma.subflow-lock.v1",
                                                  "calls": {"brain/research/1.2.0.json": {"facts": "1.0.0"}}}).encode()}
        self.assertEqual(rs.problems(base, head), [
            missing("brain facts now runs 1.0.0", "brain/facts", "1.0.0", sha(base["brain/facts/1.0.0.json"])),
            missing("brain research now runs 1.2.0", "brain/research", "1.2.0", sha(caller))])

    def test_desktops_shared_flows_too(self):
        flow = lambda v, **more: json.dumps({"id": "project.x", "version": v, **more}).encode()
        base = {**TREE, "shared/project.x/1.0.0.json": flow("1.0.0"), FILE: status()}
        head = {**base, "shared/project.x/1.1.0.json": flow("1.1.0")}
        self.assertEqual(rs.problems(base, head), [
            missing("desktop project.x now runs 1.1.0", "shared/project.x", "1.1.0", sha(flow("1.1.0")))])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(flow="shared/project.x", version="1.1.0", of=flow("1.1.0")))}), [])
        self.assertEqual(rs.problems(base, {**head, "enabled.json": b'{"desktop": {"project.x": false}}'}), [])

    def test_a_desktop_that_picks_by_min_desktop_is_counted(self):
        """The index's active is for the floor; the pinned release starts a newer version, and that one runs."""
        flow = lambda v, **more: json.dumps({"id": "project.x", "version": v, **more}).encode()
        reg = lambda release: json.dumps({**json.loads(registry("1")), "targets": {
            **json.loads(registry("1"))["targets"],
            "desktop": {"engine": "2", "release": release, "floor": "1.0.0", "floor_engine": "1"}}}).encode()
        needs = json.dumps({"shared/project.x@1.1.0": {"features": [], "min_desktop": "1.1.0"}}).encode()
        base = {**TREE, "shared/project.x/1.0.0.json": flow("1.0.0"), "shared/project.x/1.1.0.json": flow("1.1.0"),
                "engine-needs.json": needs, "engine-features.json": reg("1.0.0"), FILE: status()}
        head = {**base, "engine-features.json": reg("1.1.0")}
        self.assertEqual(rs.problems(base, base), [])
        self.assertEqual(rs.problems(base, head), [
            missing("desktop project.x now runs 1.1.0", "shared/project.x", "1.1.0", sha(flow("1.1.0")))])

    def test_a_new_pack_needs_reviews_only_of_what_changed_in_it(self):
        base = {**TREE, FILE: status()}
        same = {**base, "lite/reference/1.1.0.json": pack("1.1.0")}
        self.assertEqual(rs.problems(base, same), [])  # the same playbook in a newer pack
        moved = json.loads(pack("1.1.0"))
        moved["workflows"][0]["title"] = "Other"  # changed, its version kept
        self.assertEqual(rs.problems(base, {**base, "lite/reference/1.1.0.json": json.dumps(moved).encode()}), [
            missing("lite lite-coding now runs 1.2.0", "lite/lite-coding", "1.2.0", rs.playbook_sha256(moved["workflows"][0]))])

    def test_a_playbooks_hash_is_of_its_values_not_its_layout(self):
        w = json.loads(pack())["workflows"][0]
        self.assertEqual(rs.playbook_sha256(dict(reversed(list(w.items())))), LITE)
        self.assertNotEqual(rs.playbook_sha256({**w, "title": "x"}), LITE)

    def test_an_index_that_cannot_be_built_fails(self):
        base = {**TREE, FILE: status()}
        self.assertEqual(rs.problems(base, {**base, "engine-features.json": b"{}"}),
                         [f"{FILE}: what this change makes active for {t} can't be told: the index can't be built" for t in ("brain", "lite", "desktop")])

    def test_a_new_flow_is_off_or_reviewed(self):
        base = {**TREE, FILE: status()}
        head = {**base, "brain/triage/1.0.0.json": brain(id="triage", v="1.0.0")}
        self.assertEqual(rs.problems(base, head), [
            missing("brain triage is new and on", "brain/triage", "1.0.0", sha(brain(id="triage", v="1.0.0")))])
        self.assertEqual(rs.problems(base, {**head, "enabled.json": flags(triage=False)}), [])
        self.assertEqual(rs.problems(base, {**head, "enabled.json": flags(triage=True)}), [
            missing("enabled.json opens brain triage", "brain/triage", "1.0.0", sha(brain(id="triage", v="1.0.0")))])
        reviewed = status(entry(flow="brain/triage", version="1.0.0", of=brain(id="triage", v="1.0.0")))
        self.assertEqual(rs.problems(base, {**head, FILE: reviewed}), [])
        new_lite = {**base, "lite/reference/1.1.0.json": pack("1.1.0", (("lite-coding", "1.2.0"), ("lite-fix", "1.0.0")))}
        self.assertEqual(rs.problems(base, new_lite), [
            missing("lite lite-fix is new and on", "lite/lite-fix", "1.0.0",
                    rs.playbook_sha256({"workflow_id": "lite-fix", "version": "1.0.0", "requires": {"engine": ">=1"}}))])
        self.assertEqual(rs.problems(base, {**new_lite, "enabled.json": json.dumps({"lite": {"lite-fix": False}}).encode()}), [])

    def test_a_workflow_in_two_active_packs_needs_each_version_reviewed(self):
        tree = {**TREE, "lite/other/1.0.0.json": pack(workflows=(("lite-coding", "2.0.0"),)).replace(b"reference", b"other")}
        second = rs.playbook_sha256(json.loads(tree["lite/other/1.0.0.json"])["workflows"][0])
        base = {**tree, "enabled.json": json.dumps({"lite": {"lite-coding": False}}).encode(), FILE: status()}
        head = {**base, "enabled.json": b"{}"}
        self.assertEqual(rs.problems(base, head), [
            missing("enabled.json opens lite lite-coding", "lite/lite-coding", "1.2.0", LITE),
            missing("enabled.json opens lite lite-coding", "lite/lite-coding", "2.0.0", second)])
        one = status(entry(flow="lite/lite-coding", version="1.2.0"))
        self.assertEqual(len(rs.problems(base, {**head, FILE: one})), 1)
        both = status(entry(flow="lite/lite-coding", version="1.2.0"), entry(flow="lite/lite-coding", version="2.0.0", sha256=second))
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
        later = brain(v="1.2.0", requires={"engine": ">=2"})
        pinned = {**TREE, "engine-features.json": registry("1"), FILE: status()}
        code, err = self.run_check(pinned, {**pinned, "brain/research/1.2.0.json": later})
        self.assertEqual(code, 0, err)
        self.assertIn(f"note  {FILE}: brain research 1.2.0 is held back", err)
        published = {**pinned, "brain/research/1.2.0.json": later}
        code, err = self.run_check(published, {**published, "engine-features.json": registry("2")})
        self.assertEqual(code, 1)
        self.assertIn(f"FAIL  {FILE}: brain research now runs 1.2.0", err)

    def test_research_1_2_0_needs_its_review_when_desktop_has_routes(self):
        """The committed tree: research is on and 1.2.0 waits only for `routes`. Marking it supported activates it."""
        tree = cr.work_tree(ROOT)
        data = tree["brain/research/1.2.0.json"]
        reg = json.loads(tree["engine-features.json"])
        later = json.loads(tree["engine-features.json"])
        reg["features"]["routes"]["desktop"] = None  # as it was when 1.2.0 was published
        later["features"]["routes"]["desktop"] = later["targets"]["desktop"]["release"]
        base = {**{p: b for p, b in tree.items() if not p.startswith("brain/research/") or p <= "brain/research/1.2.0.json"},
                "engine-features.json": json.dumps(reg).encode(), FILE: status(entry(sha256=None))}
        base["enabled.json"] = json.dumps({"brain": {i: i == "research" for i in rs.ids(base, "brain")}}).encode()
        head = {**base, "engine-features.json": json.dumps(later).encode()}
        self.assertEqual(rs.problems(base, base), [])
        self.assertEqual(rs.problems(base, head), [missing("brain research now runs 1.2.0", "brain/research", "1.2.0", sha(data))])
        self.assertEqual(rs.problems(base, {**head, FILE: status(entry(sha256=None), entry(version="1.2.0", of=data))}), [])

    def test_the_hash_a_reviewer_records(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rs.main(["brain/research", "1.1.0"]), 0)
        self.assertEqual(out.getvalue(), sha((ROOT / "brain/research/1.1.0.json").read_bytes()) + "\n")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rs.main(["brain/research", "99.0.0"]), 1)

    def test_the_committed_record_passes(self):
        tree = cr.work_tree(ROOT)
        self.assertEqual(rs.problems(tree, tree), [])
        self.assertTrue(tree[FILE].startswith(f"schema: {rs.SCHEMA}\n".encode()))


if __name__ == "__main__":
    unittest.main()
