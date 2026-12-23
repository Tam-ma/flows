import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402
import known_findings as kf  # noqa: E402
from test_standard import MATRIX, ai, flow, gate  # noqa: E402

PATH = "brain/made-up/1.1.0.json"
NEWER = "brain/made-up/1.2.0.json"


def round_the_gate(version="1.1.0"):
    """A report choice after a failure goes round the acceptance gate: an acceptance finding at the gate."""
    report = {"ask": {"choices": {"report": {"goto": "report"}, "stop": "halt"}}}
    doc = flow(ai("work", routes={"failed": report}), gate("accept", "doc.accept.plan"), ai("report"),
               fid="made-up", version=version)
    return json.dumps(doc).encode()


def clean(version="1.2.0"):
    return json.dumps(flow(ai("work"), gate("accept", "doc.accept.plan"), ai("report"), fid="made-up",
                           version=version)).encode()


def known(entries):
    """entries: {(flow, version, stage): [rules]}"""
    flows = {}
    for (f, v, s), rules in entries.items():
        flows.setdefault(f, {}).setdefault(v, {})[s] = rules
    return json.dumps({"schema": kf.SCHEMA, "flows": flows}).encode()


LISTED = {("made-up", "1.1.0", "accept"): ["acceptance"]}


def walker(out):
    return [o for o in out if "acceptance:" in o or kf.FILE in o]


class KnownFindings(unittest.TestCase):
    """The newest published version's walker findings are listed by stage; a new version's always fail."""

    def test_a_new_versions_finding_fails(self):
        out, _ = check.approval_problems({}, {PATH: round_the_gate()}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH}: acceptance: accept:") for o in out), out)

    def test_a_new_version_is_never_listed(self):
        out, _ = check.approval_problems({}, {PATH: round_the_gate(), kf.FILE: known(LISTED)}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH}: acceptance:") for o in out), out)
        self.assertIn(f"{kf.FILE}: {PATH} is not published: a new version or flow is never listed", out)

    def test_a_published_finding_must_be_listed(self):
        out, _ = check.approval_problems({PATH: round_the_gate()}, {PATH: round_the_gate()}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH} (published): acceptance: accept:") and kf.FILE in o for o in out), out)

    def test_listed_it_is_a_note(self):
        base = {PATH: round_the_gate(), kf.FILE: known(LISTED)}
        out, notes = check.approval_problems(base, dict(base), MATRIX)
        self.assertEqual(walker(out), [])
        self.assertTrue(any(n.startswith(f"{PATH} (published, known): acceptance: accept:") for n in notes), notes)

    def test_only_the_stage_and_rule_listed(self):
        base = {PATH: round_the_gate()}
        for other in ({("made-up", "1.1.0", "work"): ["acceptance"]}, {("made-up", "1.1.0", "accept"): ["unknown"]}):
            with self.subTest(other=other):
                out, _ = check.approval_problems(base, {**base, kf.FILE: known(other)}, MATRIX)
                self.assertTrue(any(o.startswith(f"{PATH} (published): acceptance: accept:") for o in out), out)
                (stage, rules), = [(k[2], v) for k, v in other.items()]
                self.assertIn(f"{kf.FILE}: {PATH} has no {rules[0]} finding at {stage} any more: take it out", out)

    def test_a_new_version_takes_the_entries_out(self):
        base = {PATH: round_the_gate(), kf.FILE: known(LISTED)}
        out, _ = check.approval_problems(base, {**base, NEWER: clean()}, MATRIX)
        self.assertIn(f"{kf.FILE}: {PATH} is no longer the version checked (a new one is): take out its entries", out)
        out, _ = check.approval_problems(base, {PATH: base[PATH], NEWER: clean(), kf.FILE: known({})}, MATRIX)
        self.assertEqual(walker(out), [])

    def test_its_shape(self):
        for bad in (b"{", known({("made-up", "1.1.0", "accept"): []}), known({("made-up", "1.1.0", "accept"): ["routes"]}),
                    known({("made-up", "1.1", "accept"): ["unknown"]}), known({("made-up", "1.1.0", "a"): ["unknown", "unknown"]}),
                    json.dumps({"schema": "flows.known-findings.v1", "flows": {}}).encode(),
                    json.dumps({"schema": kf.SCHEMA}).encode()):
            with self.subTest(bad=bad):
                with self.assertRaises(kf.Invalid):
                    kf.read({kf.FILE: bad})
        self.assertEqual(kf.read({}), set())
        self.assertEqual(kf.read({kf.FILE: known(LISTED)}), {(PATH, "accept", "acceptance")})

    def test_the_key_of_a_finding(self):
        self.assertEqual(kf.key(PATH, "unknown: verify: checks something"), (PATH, "verify", "unknown"))
        self.assertIsNone(kf.key(PATH, "verify: a finding of another rule"))

    def test_a_published_merge_finding_must_be_listed_too(self):
        merge = {"stage_id": "merge", "title": "Merge", "role": "developer", "kind": "bookkeeping",
                 "call": {"type": "git_action", "key": "merge_pull_request"}, "routes": {"denied": "halt"}}
        # Approved, so the only finding is the merge rule's (engine 18's merge needs a merge approval, #161).
        ok = {"stage_id": "approve_merge", "title": "Approve", "role": "orchestrator", "kind": "gate",
              "human_approval_action": "forge.pr.merge.default", "routes": {"denied": "halt"}}
        doc = json.dumps(flow(ai("work"), ok, merge, ai("report"), fid="made-up", version="1.1.0")).encode()
        out, _ = check.approval_problems({PATH: doc}, {PATH: doc}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH} (published): merge: merge:") and kf.FILE in o for o in out), out)
        listed = known({("made-up", "1.1.0", "merge"): ["merge"]})
        out, notes = check.approval_problems({PATH: doc}, {PATH: doc, kf.FILE: listed}, MATRIX)
        self.assertFalse([o for o in out if "merge:" in o], out)
        self.assertTrue(any(n.startswith(f"{PATH} (published, known): merge: merge:") for n in notes), notes)

    def test_without_a_desktop_clone_the_rules_say_they_were_skipped(self):
        out, notes = check.desktop_rules({}, {PATH: round_the_gate()}, "")
        self.assertEqual((out, notes), ([], [check.SKIPPED]))
        self.assertIn("skipped", check.SKIPPED)

    def test_the_repository_file_reads(self):
        here = kf.read({kf.FILE: (Path(__file__).resolve().parent.parent / kf.FILE).read_bytes()})
        self.assertIn(("brain/refactor/1.1.0.json", "approve_plan", "acceptance"), here)


if __name__ == "__main__":
    unittest.main()
