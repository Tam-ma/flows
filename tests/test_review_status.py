"""review/status.yaml: the record of flow reviews (tools/review_status.py)."""
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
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
    if more["sha256"] is not None:  # without one: an entry from before it, author and prompts
        more = {"author": "claude-opus-5-6", "prompts": "none", **more}
    fields = {"flow": flow, "version": version, "reviewed": reviewed, "reviewer": reviewer, "date": date, **more}
    lines = [f"{k}: {v}" for k, v in fields.items() if v is not None]
    return "  - " + "\n    ".join(lines) + "\n"


def withdrawal(flow="brain/research", version="1.1.0", of=None, **more) -> str:
    return entry(flow, version, of=of, reviewed=None, reviewer=None, author=None, prompts=None, withdrawn="true", **more)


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
                           (entry(date=None), "date"), (entry(author=None), "author"), (entry(prompts=None), "prompts"), (entry(withdrawn="true"), "withdrawn")):
            found = self.found(status(bad))
            self.assertTrue(any(f"entry 1: {field}" in p or "entry 1: has exactly" in p for p in found), (field, found))

    def test_each_value(self):
        for kw, field in (({"reviewed": "false"}, "reviewed"), ({"reviewed": "yes"}, "reviewed"), ({"date": "2026-13-01"}, "date"),
                          ({"date": "2026-02-30"}, "date"), ({"date": "22/12/2026"}, "date"), ({"version": "1.1"}, "version"),
                          ({"reviewer": "has spaces in it"}, "reviewer"), ({"flow": "research"}, "flow"), ({"sha256": "ABC"}, "sha256"), ({"sha256": "a" * 63}, "sha256"),
                          ({"author": "two words"}, "author"), ({"prompts": "developer/_system"}, "prompts"), ({"prompts": ""}, "prompts")):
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
        self.assertEqual(self.found(status(entry(sha256=None))), [f"{FILE}: entry 1: a new entry also has author, sha256, prompts"])
        self.assertEqual(rs.problems(old, {**old, FILE: status(entry(sha256=None), entry(sha256=None))}),
                         [f"{FILE}: entry 2: a new entry also has author, sha256, prompts"])

    def test_the_reviewer_is_not_the_author(self):
        for author in ("gpt-6.3-astra", "GPT-6.3-Astra"):
            self.assertEqual(self.found(status(entry(author=author))), [
                f"{FILE}: entry 1: the reviewer is the author; a version is reviewed by another model than the one that wrote it"])

    def test_the_prompts_are_those_the_version_names(self):
        spec = {"stages": [{"stage_id": "s", "kind": "work", "prompt": {"role": "developer", "action": "fix"}}]}
        doc = brain(v="1.2.0", customProperties={"tamma:flowVersion": "1.2.0", "tamma:catalogSpec": spec})
        at = lambda n: b"---\nversion: %d\n---\nText" % n
        tree = {**TREE, "brain/research/1.2.0.json": doc, "prompts/developer/_system.md": at(5), "prompts/developer/fix.md": at(2), FILE: status()}
        named = lambda text: {**tree, FILE: status(entry(version="1.2.0", of=doc, prompts=text))}
        good = named("developer/_system@5 developer/fix@2")
        self.assertEqual(rs.review(tree, good), ([], []))
        for text in ("none", "developer/fix@2", "developer/_system@5 developer/other@2", "developer/_system@5 developer/fix@3"):
            self.assertEqual(rs.problems(tree, named(text)),
                             [f"{FILE}: entry 1: its prompts are not those this flow version names, at a version there has been"], text)
        # A prompt that changed since is printed and fails nothing, for an entry of this change and for one on main.
        later = {**good, "prompts/developer/fix.md": at(3)}
        said = [f"{FILE}: brain/research 1.2.0: prompt developer/fix was version 2 at the review and is now 3"]
        self.assertEqual(rs.review(tree, later), ([], said))
        self.assertEqual(rs.review(good, later), ([], said))
        out = io.StringIO()
        with unittest.mock.patch.object(rs, "work_tree", return_value=later), contextlib.redirect_stdout(out):
            self.assertEqual(rs.main(["brain/research", "1.2.0"]), 0)
        self.assertIn("    prompts: developer/_system@5 developer/fix@3\n", out.getvalue())

    def test_a_withdrawal_and_a_review_after_it(self):
        self.assertEqual(self.found(status(entry(), withdrawal(), entry())), [])
        self.assertEqual(self.found(status(withdrawal())), [])
        self.assertEqual(self.found(status(withdrawal(), withdrawal())), [f"{FILE}: entry 2: the same flow, version and sha256 as entry 1"])
        self.assertEqual(self.found(status(withdrawal(sha256="1" * 64))),
                         [f"{FILE}: entry 1: its sha256 is not that of this flow version's content here"])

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

    @staticmethod
    def desktop(release="1.0.0", versions=(), floor="1.0.0", needs=None, **more) -> dict:
        reg = json.loads(registry("1"))
        reg["targets"]["desktop"] = {"engine": "2", "release": release, "floor": floor, "floor_engine": "1"}
        return {**TREE, "engine-features.json": json.dumps(reg).encode(), FILE: status(),
                "engine-needs.json": json.dumps({f"shared/project.x@{v}": {"features": [], "min_desktop": m} for v, m in (needs or {}).items()}).encode(),
                **{f"shared/project.x/{v}.json": json.dumps({"id": "project.x", "version": v}).encode() for v in versions}}

    def asked(self, base, head):
        """The versions the check asks a review of."""
        found = rs.problems(base, head)
        self.assertTrue(all("there is no entry with reviewed true for" in p for p in found), found)
        return [tuple(p.split("reviewed true for ")[1].split(" with")[0].split()) for p in found]

    def test_a_version_for_a_later_desktop_runs_there_once_published(self):
        base = self.desktop(versions=["1.0.0"])
        head = self.desktop(versions=["1.0.0", "1.1.0"], needs={"1.1.0": "1.1.0"})
        self.assertEqual(self.asked(base, head), [("shared/project.x", "1.1.0")])
        self.assertEqual(rs.review(head, self.desktop("1.1.0", ["1.0.0", "1.1.0"], needs={"1.1.0": "1.1.0"})), ([], []))

    def test_each_version_some_desktop_from_the_floor_up_picks(self):
        base = self.desktop(versions=["1.0.0"])
        needs = {"1.1.0": "1.1.0", "1.2.0": "1.2.0", "1.3.0": "1.2.0"}
        head = self.desktop("1.2.0", ["1.0.0", "1.1.0", "1.2.0", "1.3.0"], needs=needs)
        # 1.2.0 is never picked: every Desktop that could take it takes 1.3.0.
        self.assertEqual(self.asked(base, head), [("shared/project.x", "1.1.0"), ("shared/project.x", "1.3.0")])

    def test_each_version_some_desktop_engine_picks(self):
        """Each version needs a newer engine. A Desktop between two of them starts the one its engine can run."""
        base = self.desktop(versions=["1.0.0"])
        body = lambda v, engine: json.dumps({"id": "project.x", "version": v, "requires": {"engine": engine}}).encode()
        head = {**self.desktop(versions=["1.0.0"], needs={"1.1.0": "1.1.0", "1.2.0": "1.1.0"}),
                "shared/project.x/1.1.0.json": body("1.1.0", ">=3"), "shared/project.x/1.2.0.json": body("1.2.0", ">=4")}
        self.assertEqual(self.asked(base, head), [("shared/project.x", "1.1.0"), ("shared/project.x", "1.2.0")])

    def test_what_only_a_later_desktop_picks_was_not_live(self):
        base = {**self.desktop(versions=["1.0.0", "1.1.0"], needs={"1.1.0": "9.0.0"}), "enabled.json": b"{}"}
        body = lambda v: json.dumps({"id": "project.x", "version": v, "title": "New"}).encode()
        base["shared/project.x/1.1.0.json"] = body("1.1.0")
        head = {**base, "shared/project.x/1.2.0.json": body("1.2.0")}
        self.assertEqual(len(rs.problems(base, head, [("a" * 40, base)])), 1)

    def test_an_older_desktop_is_given_an_older_brain_version(self):
        """1.1.0 needs a feature the floor's Desktop lacks, so a run there starts on 1.0.0."""
        reg = json.loads(registry("1"))
        reg["targets"]["desktop"]["release"] = "1.1.0"
        reg["features"]["routes"] = {"what": "x", "desktop": "1.1.0", "detect": {"brain": [], "desktop": []}}
        newer = brain(customProperties={"tamma:flowVersion": "1.1.0", "tamma:needsEngine": ["routes"]})
        base = {**TREE, "brain/research/1.1.0.json": newer, "engine-features.json": json.dumps(reg).encode(),
                "enabled.json": flags(research=False), FILE: status()}
        self.assertEqual(self.asked(base, {**base, "enabled.json": flags(research=True)}),
                         [("brain/research", "1.0.0"), ("brain/research", "1.1.0")])

    def test_a_flow_started_by_a_range_runs_the_newest_in_range_and_pool(self):
        def facts(v, *pools):
            return brain(id="facts", v=v, customProperties={"tamma:flowVersion": v, "tamma:pools": list(pools)})
        caller = brain(v="1.2.0", requires={"engine": ">=1", "flows": {"facts": "^1.0.0"}},
                       customProperties={"tamma:flowVersion": "1.2.0", "tamma:pools": ["saas"]})
        base = {**TREE, FILE: status(), "brain/facts/1.0.0.json": facts("1.0.0", "saas"), "brain/facts/1.1.0.json": facts("1.1.0", "saas"),
                "brain/facts/1.2.0.json": facts("1.2.0", "desktop"), "brain/facts/2.0.0.json": facts("2.0.0", "saas")}
        head = {**base, "brain/research/1.2.0.json": caller,
                "subflows/lock.json": json.dumps({"schema": "tamma.subflow-lock.v1",
                                                  "calls": {"brain/research/1.2.0.json": {"facts": "1.0.0"}}}).encode()}
        self.assertEqual(self.asked(base, head), [("brain/facts", "1.1.0"), ("brain/research", "1.2.0")])

    def test_the_committed_range_pick(self):
        """desktop-issue-cycle 1.0.0 starts desktop-coding ^1.0.0."""
        tree = cr.work_tree(ROOT)
        ran = rs.active(tree, "brain", rs.enabled.read(tree))
        self.assertIn(("brain/desktop-coding", "1.0.0", sha(tree["brain/desktop-coding/1.0.0.json"])), ran["desktop-coding"])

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


class AlreadyLive(unittest.TestCase):
    """Going back to content that was already live never waits for a review. What was live is main's own history."""
    PINS = {"engine-features.json": registry("1"), "enabled.json": flags(research=True)}

    def setUp(self):
        self.old, self.bad = brain(v="1.0.0", steps=["a", "b"]), brain(v="1.1.0", steps=["a", "c"])
        self.first = {"brain/research/1.0.0.json": self.old, **self.PINS, FILE: status()}
        self.base = {**self.first, "brain/research/1.1.0.json": self.bad}
        self.past = [("b" * 40, self.base), ("a" * 40, self.first)]

    def back(self, **more) -> bytes:
        steps = more.pop("steps", ["a", "b"])
        return brain(v="1.1.1", version=3, steps=steps,
                     customProperties={"tamma:flowVersion": "1.1.1", "tamma:rollbackOf": "1.0.0"}, **more)

    def test_a_copy_of_a_version_that_was_live(self):
        head = {**self.base, "brain/research/1.1.1.json": self.back()}
        published = {("brain", c): True for c, _ in self.past}
        self.assertEqual(rs.review(self.base, head, self.past, record=lambda: published), ([], [
            f"{FILE}: brain research now runs 1.1.1: same content as 1.0.0, which was live on main at aaaaaaaaaaaa, so it needs no entry"]))
        self.assertEqual(len(rs.problems(self.base, head)), 1)  # with no history nothing was live

    def test_a_copy_that_differs_by_one_step_is_refused(self):
        changed = self.back(steps=["a", "b2"])
        self.assertEqual(rs.problems(self.base, {**self.base, "brain/research/1.1.1.json": changed}, self.past),
                         [missing("brain research now runs 1.1.1", "brain/research", "1.1.1", sha(changed))])

    def test_a_rollback_of_a_version_that_never_ran_is_refused(self):
        held = brain(v="1.0.0", steps=["a", "b"], requires={"engine": ">=2"})
        copy = self.back(requires={"engine": ">=2"})
        off = {**self.PINS, "enabled.json": flags(research=False)}
        no_pins = {k: v for k, v in self.first.items() if k not in self.PINS}
        for name, past, head in (
                ("held", {**self.first, "brain/research/1.0.0.json": held}, copy), ("off", {**self.first, **off}, self.back()),
                ("before the switches", no_pins, self.back()), ("unbuildable", {**self.first, "engine-features.json": b"{}"}, self.back())):
            base = {**self.base, "brain/research/1.0.0.json": past["brain/research/1.0.0.json"], "engine-features.json": registry("2")}
            found = rs.problems(base, {**base, "brain/research/1.1.1.json": head}, [("b" * 40, base), ("a" * 40, past)])
            self.assertEqual(found, [missing("brain research now runs 1.1.1", "brain/research", "1.1.1", sha(head))], name)

    def test_only_the_version_markers_are_left_out(self):
        for more in ({"$schema": "other"}, {"requires": {"engine": ">=0"}}, {"name": "Other"}):
            head = {**self.base, "brain/research/1.1.1.json": self.back(**more)}
            self.assertEqual(len(rs.problems(self.base, head, self.past)), 1, more)

    def test_a_copy_that_starts_another_child_version_needs_that_ones_review(self):
        """The copy passes; the child version it pins never ran, so that one is asked for by itself."""
        spec = {"stages": [{"stage_id": "s", "kind": "work", "sub_flow": {"workflow_id": "facts", "version": "^1.0.0"}}]}
        caller = lambda v, **more: brain(v=v, customProperties={"tamma:flowVersion": v, "tamma:catalogSpec": spec, **more})
        lock = lambda **pins: json.dumps({"schema": "tamma.subflow-lock.v1", "calls": {
            f"brain/research/{v.replace('_', '.')[1:]}.json": {"facts": at} for v, at in pins.items()}}).encode()
        first = {**self.PINS, FILE: status(), "brain/research/1.0.0.json": caller("1.0.0"), "brain/facts/1.0.0.json": brain(id="facts", v="1.0.0"),
                 "subflows/lock.json": lock(v1_0_0="1.0.0")}
        base = {**first, "brain/research/1.1.0.json": self.bad}
        past = [("b" * 40, base), ("a" * 40, first)]
        copy = {**base, "brain/research/1.1.1.json": caller("1.1.1", **{"tamma:rollbackOf": "1.0.0"}), "subflows/lock.json": lock(v1_0_0="1.0.0", v1_1_1="1.0.0")}
        self.assertEqual(rs.problems(base, copy, past), [])
        child = brain(id="facts", v="1.0.1", name="New")
        other = {**copy, "brain/facts/1.0.1.json": child, "subflows/lock.json": lock(v1_0_0="1.0.0", v1_1_1="1.0.1")}
        self.assertEqual(rs.problems(base, other, past), [missing("brain facts now runs 1.0.1", "brain/facts", "1.0.1", sha(child))])

    def refused(self, base, head, past, *entries):
        """How many versions are asked for, with these entries on main already."""
        record = {FILE: status(*entries)}
        return len(rs.problems({**base, **record}, {**head, **record}, past))

    def test_withdrawn_content_never_comes_back_this_way(self):
        copy = {**self.base, "brain/research/1.1.1.json": self.back()}
        old = {"version": "1.0.0", "of": self.old}
        self.assertEqual(self.refused(self.base, copy, self.past), 0)
        self.assertEqual(self.refused(self.base, copy, self.past, withdrawal(**old)), 1)
        self.assertEqual(self.refused(self.base, copy, self.past, entry(**old), withdrawal(**old)), 1)
        self.assertEqual(self.refused(self.base, copy, self.past, withdrawal(**old), entry(**old)), 0)  # reviewed since
        # In the same change too, and for the same version pointed back at.
        self.assertEqual(len(rs.problems(self.base, {**copy, FILE: status(withdrawal(**old))}, self.past)), 1)
        off = {**self.first, "enabled.json": flags(research=False)}
        again = [("c" * 40, off), ("a" * 40, self.first)]
        self.assertEqual(self.refused(off, self.first, again), 0)
        self.assertEqual(self.refused(off, self.first, again, withdrawal(**old)), 1)
        # A review from before the withdrawal does not stand, and one after it does.
        self.assertEqual(self.refused(off, self.first, (), entry(**old), withdrawal(**old)), 1)
        self.assertEqual(self.refused(off, self.first, (), entry(**old), withdrawal(**old), entry(**old)), 0)
        self.assertIn(f"{FILE}: brain/research 1.0.0 is withdrawn and still runs",
                      rs.review(self.first, {**self.first, FILE: status(withdrawal(**old))})[1])

    def test_a_withdrawal_ends_the_reviews_of_every_copy(self):
        """1.1.1, a copy of 1.0.0, is withdrawn. A caller that pins 1.0.0 would run the same content again."""
        facts = lambda v, *steps, **more: brain(id="facts", v=v, steps=steps, customProperties={"tamma:flowVersion": v, **more})
        first, other, copy = facts("1.0.0", "a"), facts("1.1.0", "b"), facts("1.1.1", "a", **{"tamma:rollbackOf": "1.0.0"})
        spec = {"stages": [{"stage_id": "s", "kind": "work", "sub_flow": {"workflow_id": "facts", "version": "1.0.0"}}]}
        caller = brain(v="1.2.0", customProperties={"tamma:flowVersion": "1.2.0", "tamma:catalogSpec": spec})
        base = {**TREE, "engine-features.json": registry("1"), "enabled.json": flags(research=True, facts=True), "brain/facts/1.0.0.json": first,
                "brain/facts/1.1.0.json": other, "brain/facts/1.1.1.json": copy}
        head = {**base, "brain/research/1.2.0.json": caller, "subflows/lock.json": json.dumps(
            {"schema": "tamma.subflow-lock.v1", "calls": {"brain/research/1.2.0.json": {"facts": "1.0.0"}}}).encode()}
        of = lambda v, data: {"flow": "brain/facts", "version": v, "of": data}
        reviews = [entry(**of("1.0.0", first)), entry(**of("1.1.0", other)), entry(**of("1.1.1", copy))]
        calls, pull = entry(version="1.2.0", of=caller), withdrawal(**of("1.1.1", copy))
        past = [("b" * 40, base), ("a" * 40, {k: v for k, v in base.items() if k not in ("brain/facts/1.1.0.json", "brain/facts/1.1.1.json")})]

        def said(*entries):
            return rs.review({**base, FILE: status(*entries)}, {**head, FILE: status(*entries, calls)}, past)
        self.assertEqual(said(*reviews)[0], [])
        self.assertEqual(said(*reviews, pull), (
            [missing("brain facts now runs 1.0.0", "brain/facts", "1.0.0", sha(first)) + " since it was withdrawn"],
            [f"{FILE}: brain/facts 1.0.0 is withdrawn and still runs", f"{FILE}: brain/facts 1.1.1 is withdrawn and still runs"]))
        self.assertEqual(said(*reviews, pull, reviews[0])[0], [])  # reviewed again since
        # 1.1.0 is other content: its review stands.
        done, pulled = rs.standing(base, rs.parse(status(*reviews, pull)))
        self.assertEqual(sorted(v[1] for v in done), ["1.1.0"])
        self.assertEqual(sorted(v[1] for v in pulled), ["1.0.0", "1.1.1"])
        # And again: a second withdrawal after the new review.
        self.assertEqual(len(said(*reviews, pull, reviews[0], pull)[0]), 1)

    def test_a_short_history_says_so(self):
        copy = self.back()
        head = {**self.base, "brain/research/1.1.1.json": copy}
        text = missing("brain research now runs 1.1.1", "brain/research", "1.1.1", sha(copy))
        self.assertEqual(rs.review(self.base, head, self.past[:1], short=True)[0], [
            text + "; the same content is here already, but this clone's git history is short, so whether it was live can't be told: "
                   "fetch the full history (git fetch --unshallow)"])
        self.assertEqual(rs.review(self.base, head, self.past[:1])[0], [text])
        self.assertEqual(rs.review(self.base, head, self.past, short=True)[0], [])
        new = self.back(steps=["z"])  # content that was never here: no history would help
        self.assertEqual(rs.review(self.base, {**self.base, "brain/research/1.1.1.json": new}, self.past, short=True)[0],
                         [missing("brain research now runs 1.1.1", "brain/research", "1.1.1", sha(new))])

    def test_a_state_counts_only_if_a_deploy_published_it(self):
        """A rebase merge puts a branch's own states on main's first-parent line. None of them was deployed."""
        a, b, c = "a" * 40, "b" * 40, "c" * 40
        head = {**self.base, "brain/research/1.1.1.json": self.back()}
        ask = lambda past, record: rs.review(self.base, head, past, record=lambda: record)
        good = f"{FILE}: brain research now runs 1.1.1: same content as 1.0.0, which was live on main at aaaaaaaaaaaa, so it needs no entry"
        both = {("brain", a): True, ("brain", b): True}
        self.assertEqual(ask(self.past, both), ([], [good]))
        self.assertEqual(len(ask(self.past, {("brain", b): True})[0]), 1)
        self.assertEqual(len(ask(self.past, {**both, ("brain", a): False})[0]), 1)
        self.assertEqual(len(ask(self.past, {("brain", b): True, ("lite", a): True})[0]), 1)  # published for another product
        # What was never published is not what ran immediately before, either.
        third = {**self.base, "brain/research/1.2.0.json": brain(v="1.2.0", steps=["d"])}
        copy = {**third, "brain/research/1.2.1.json": self.back().replace(b"1.1.1", b"1.2.1")}
        past = [(c, third), (b, self.base), (a, self.first)]
        self.assertEqual(len(rs.problems(third, copy, past)), 1)
        self.assertEqual(rs.review(third, copy, past, record=lambda: {("brain", a): True, ("brain", c): True})[0], [])

    def test_a_missing_record_never_stops_the_way_back(self):
        head = {**self.base, "brain/research/1.1.1.json": self.back()}
        for record, why in ((None, "the deploy records can't be read"),
                            ({("brain", "b" * 40): True, ("brain", "a" * 40): None}, "its deploy left no result on record")):
            found, notes = rs.review(self.base, head, self.past, record=lambda: record)
            self.assertEqual(found, [])
            self.assertTrue(notes[0].endswith(f"so it needs no entry ({why}, so this is by main's history alone)"), notes)

    def test_the_record_is_read_only_for_a_way_back(self):
        def record():
            raise AssertionError("read")
        self.assertEqual(rs.review(self.base, self.base, self.past, record=record), ([], []))
        new = {**self.base, "brain/research/1.2.0.json": brain(v="1.2.0", steps=["d"])}
        self.assertEqual(len(rs.review(self.base, new, self.past, record=record)[0]), 1)

    def test_what_the_deploy_records_say(self):
        rows = [("a", "brain-production", "deployed"), ("a", "lite-production", "unchanged"), ("a", "flows-deploy", ""),
                ("b", "flows-deploy", ""), ("b", "brain-staging", "failed"),
                ("c", "flows-deploy", ""), ("c", "brain-production", "failed"), ("c", "brain-production", "deployed")]
        run = lambda **kw: unittest.mock.patch.object(rs.subprocess, "run", **kw)
        done = lambda code, text: subprocess.CompletedProcess([], code, text.encode(), b"")
        with run(return_value=done(0, "".join("\t".join(r) + "\n" for r in rows))):
            got = rs.deploy_record(ROOT)
        self.assertEqual({k: got.get(k, "absent") for k in [("brain", "a"), ("lite", "a"), ("desktop", "a"), ("brain", "b"), ("lite", "b"), ("brain", "c"), ("brain", "d")]},
                         {("brain", "a"): True, ("lite", "a"): True, ("desktop", "a"): None, ("brain", "b"): False, ("lite", "b"): None,
                          ("brain", "c"): True, ("brain", "d"): "absent"})
        for bad in ({"side_effect": FileNotFoundError()}, {"side_effect": subprocess.TimeoutExpired("gh", 1)},
                    {"return_value": done(1, "")}, {"return_value": done(0, "")}, {"return_value": done(0, "what\n")}):
            with run(**bad):
                self.assertIsNone(rs.deploy_record(ROOT), bad)

    def test_a_shallow_clone_is_told(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                               cwd=tmp, check=True, capture_output=True, env=rs.clean_env())
            git("init", "-q", "-b", "main", "full")
            for n in "12":
                git("-C", "full", "commit", "-q", "--allow-empty", "-m", n)
            git("clone", "-q", "--depth", "1", (Path(tmp) / "full").as_uri(), "short")
            self.assertFalse(rs.is_short(Path(tmp) / "full"))
            self.assertTrue(rs.is_short(Path(tmp) / "short"))

    def test_an_unreviewed_version_only_from_immediately_before(self):
        third = {**self.base, "brain/research/1.2.0.json": brain(v="1.2.0", steps=["d"])}
        past = [("c" * 40, third), *self.past]
        old = {**third, "brain/research/1.2.1.json": self.back().replace(b"1.1.1", b"1.2.1")}
        bad = {**third, "brain/research/1.2.1.json": brain(v="1.2.1", steps=["a", "c"])}
        self.assertEqual(self.refused(third, bad, past), 0)  # 1.1.0, live just before 1.2.0
        self.assertEqual(self.refused(third, old, past), 1)  # 1.0.0, older
        self.assertEqual(self.refused(third, old, past, entry(version="1.0.0", of=self.old)), 0)  # reviewed: whenever it ran
        self.assertEqual(self.refused(third, old, past, entry(version="1.0.0", sha256=None)), 1)  # an old entry is none
        # Switched off in between changes nothing: 1.2.0 ran last, 1.1.0 before it.
        off = {**third, "enabled.json": flags(research=False)}
        on = {"enabled.json": flags(research=True)}
        gap = [("e" * 40, off), ("d" * 40, off), *past]
        self.assertEqual(self.refused(off, {**off, **on}, gap), 0)
        self.assertEqual(self.refused(off, {**bad, **on}, gap), 0)
        self.assertEqual(self.refused(off, {**old, **on}, gap), 1)

    def test_a_state_that_cannot_be_read_ends_immediately_before(self):
        copy = {**self.base, "brain/research/1.1.1.json": self.back()}
        broken = [self.past[0], ("c" * 40, {**self.base, "engine-features.json": b"{}"}), self.past[1]]
        self.assertEqual(self.refused(self.base, copy, broken), 1)
        self.assertEqual(self.refused(self.base, copy, broken, entry(version="1.0.0", of=self.old)), 0)

    def test_another_flows_content_does_not_count(self):
        base = {**self.base, "enabled.json": flags(research=True, other=False)}
        other = self.back().replace(b'"research"', b'"other"')
        head = {**base, "enabled.json": flags(research=True), "brain/other/1.0.0.json": other}
        self.assertEqual(len(rs.problems(base, head, self.past)), 1)

    def test_a_flag_or_a_pin_pointed_back(self):
        newer = brain(requires={"engine": ">=2"})
        now = {**self.first, "brain/research/1.1.0.json": newer, "engine-features.json": registry("2")}
        past = [("b" * 40, now), ("a" * 40, self.first)]
        found, notes = rs.review(now, {**now, "engine-features.json": registry("1")}, past)
        self.assertEqual((found, len(notes)), ([], 1))
        self.assertIn("now runs 1.0.0: same content as 1.0.0, which was live on main at aaaaaaaaaaaa", notes[0])
        off = {**self.first, "enabled.json": flags(research=False)}
        self.assertEqual(rs.problems(off, self.first, [("c" * 40, off), ("a" * 40, self.first)]), [])
        self.assertEqual(len(rs.problems(off, self.first, [("c" * 40, off)])), 1)

    def test_a_lite_playbook_that_was_live(self):
        bad = {**TREE, "lite/reference/1.1.0.json": pack("1.1.0", (("lite-coding", "1.3.0"),)), **self.PINS, FILE: status()}
        past = [("b" * 40, bad), ("a" * 40, {**TREE, **self.PINS})]
        for version in ("1.2.0", "1.3.1"):  # the old playbook as it was, or under a new number
            head = {**bad, "lite/reference/1.1.1.json": pack("1.1.1", (("lite-coding", version),))}
            self.assertEqual(rs.problems(bad, head, past), [], version)
            self.assertEqual(len(rs.problems(bad, head)), 1)

    def test_the_history_is_mains_own_states_and_not_a_merged_branchs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                                "-c", "core.autocrlf=false", *args], check=True, capture_output=True, env=rs.clean_env())

            def commit(files):
                for p, b in files.items():
                    (root / p).parent.mkdir(parents=True, exist_ok=True)
                    (root / p).write_bytes(b)
                git("add", "-A")
                git("commit", "-qm", "x")
            off = flags(research=False)
            git("init", "-q", "-b", "main")
            commit({**self.first, "enabled.json": off})
            git("checkout", "-qb", "side")
            commit({"enabled.json": flags(research=True)})  # on for one commit of the branch only
            commit({"enabled.json": off, "brain/research/1.1.0.json": self.bad})
            git("checkout", "-q", "main")
            git("merge", "-q", "--no-ff", "--no-edit", "side")
            commit({"README.md": b"no state of its own"})
            past = list(rs.history(root, "main"))
            self.assertEqual([sorted(p for p in t if p.startswith("brain/")) for _, t in past],
                             [["brain/research/1.0.0.json", "brain/research/1.1.0.json"], ["brain/research/1.0.0.json"]])
            self.assertEqual(past[0][1]["brain/research/1.1.0.json"], self.bad)
            base = {**self.base, "enabled.json": off}
            head = {**base, "enabled.json": flags(research=True), "brain/research/1.1.1.json": self.back()}
            self.assertEqual(len(rs.problems(base, head, rs.history(root, "main"))), 1)
            commit({"enabled.json": flags(research=True)})
            git("rm", "-q", "enabled.json")
            commit({"enabled.json": off})
            wanted = [("brain/research", "1.1.0", sha(self.bad))]
            self.assertEqual(list(rs.already_live(self.base, self.base, wanted, rs.history(root, "main"))), wanted)

    def test_the_way_back_of_desktop_requirements(self):
        """1.1.1, a copy of 1.0.0, replaces a 1.1.0 that turned out wrong: it goes live with no entry."""
        tree = cr.work_tree(ROOT)
        first = json.loads(tree["brain/desktop-requirements/1.0.0.json"])

        def version(v, n, **more):
            return json.dumps({**first, "version": n, **more, "customProperties": {
                **first["customProperties"], "tamma:flowVersion": v, "tamma:rollbackOf": "1.0.0"}}).encode()
        base = {p: b for p, b in tree.items() if not p.startswith("brain/desktop-requirements/") or p.endswith("/1.0.0.json")}
        base["brain/desktop-requirements/1.1.0.json"] = version("1.1.0", 2, name="Other")
        head = {**base, "brain/desktop-requirements/1.1.1.json": version("1.1.1", 3)}
        found, notes = rs.review(base, head, rs.history(ROOT, "HEAD"))
        self.assertEqual(found, [])
        self.assertTrue(any("desktop-requirements now runs 1.1.1: same content as 1.0.0, which was live" in n for n in notes), notes)
        wrong = {**base, "brain/desktop-requirements/1.1.1.json": version("1.1.1", 3, name="Another")}
        self.assertEqual(len(rs.problems(base, wrong, rs.history(ROOT, "HEAD"))), 1)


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

    def run_check(self, base, head, *args, past=(), short=False):
        err = io.StringIO()
        with unittest.mock.patch.object(cr, "commit_tree", return_value=base), \
             unittest.mock.patch.object(cr, "work_tree", return_value=head), \
             unittest.mock.patch.object(cr, "problems", return_value=[]), \
             unittest.mock.patch.object(cr.review_status, "history", return_value=past), \
             unittest.mock.patch.object(cr.review_status, "is_short", return_value=short), \
             unittest.mock.patch.object(cr.review_status, "deploy_record", return_value=None), \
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
        was = {**base, "enabled.json": flags(research=True), "engine-features.json": registry("1")}
        code, err = self.run_check(base, {**base, "enabled.json": flags(research=True)}, past=[("a" * 40, was)])
        self.assertEqual(code, 0, err)
        self.assertIn("same content as 1.1.0, which was live on main at aaaaaaaaaaaa", err)
        code, err = self.run_check(base, {**base, "enabled.json": flags(research=True)}, short=True)
        self.assertEqual(code, 1)
        self.assertIn("fetch the full history", err)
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

    def test_what_an_entry_needs_is_printed(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rs.main(["brain/research", "1.1.0"]), 0)
        made = out.getvalue().replace("<the model that reviewed it>", "a").replace("<the model that wrote it>", "b")
        self.assertIn(f"    sha256: {sha((ROOT / 'brain/research/1.1.0.json').read_bytes())}\n", made)
        tree = cr.work_tree(ROOT)
        self.assertEqual(rs.problems(tree, {**tree, FILE: tree[FILE] + made.encode()}), [])  # paste, name both, done
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rs.main(["brain/research", "99.0.0"]), 1)

    def test_the_committed_record_passes(self):
        tree = cr.work_tree(ROOT)
        self.assertEqual(rs.problems(tree, tree), [])
        self.assertTrue(tree[FILE].startswith(f"schema: {rs.SCHEMA}\n".encode()))


if __name__ == "__main__":
    unittest.main()
