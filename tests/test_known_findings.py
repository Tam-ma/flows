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


def round_the_gate():
    """A report choice after a failure goes round the acceptance gate: an acceptance finding."""
    report = {"ask": {"choices": {"report": {"goto": "report"}, "stop": "halt"}}}
    doc = flow(ai("work", routes={"failed": report}), gate("accept", "doc.accept.plan"), ai("report"),
               fid="made-up", version="1.1.0")
    return json.dumps(doc).encode()


def known(versions):
    return json.dumps({"schema": kf.SCHEMA, "versions": versions}).encode()


class KnownFindings(unittest.TestCase):
    """A new version's walker finding is a note when known-findings.json names the version and the rule."""

    def test_a_new_versions_finding_fails(self):
        out, _ = check.approval_problems({}, {PATH: round_the_gate()}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH}: acceptance:") for o in out), out)

    def test_named_it_is_a_note(self):
        out, notes = check.approval_problems({}, {PATH: round_the_gate(), kf.FILE: known({PATH: ["acceptance"]})}, MATRIX)
        self.assertFalse(any("acceptance:" in o for o in out), out)
        self.assertTrue(any(n.startswith(f"{PATH}: known ({kf.FILE}): acceptance:") for n in notes), notes)

    def test_only_the_rule_named(self):
        out, _ = check.approval_problems({}, {PATH: round_the_gate(), kf.FILE: known({PATH: ["unknown"]})}, MATRIX)
        self.assertTrue(any(o.startswith(f"{PATH}: acceptance:") for o in out), out)
        self.assertIn(f"{kf.FILE}: {PATH} has no unknown finding any more: take it out", out)

    def test_a_version_not_in_the_tree_is_left_as_it_is(self):
        out, _ = check.approval_problems({}, {kf.FILE: known({"brain/other/1.0.0.json": ["orchestrator"]})}, MATRIX)
        self.assertEqual(out, [])

    def test_its_shape(self):
        for bad in (b"{", known({PATH: []}), known({PATH: ["routes"]}), known({"lite/x.json": ["unknown"]}),
                    json.dumps({"schema": kf.SCHEMA}).encode()):
            with self.subTest(bad=bad):
                with self.assertRaises(kf.Invalid):
                    kf.read({kf.FILE: bad})
        self.assertEqual(kf.read({}), {})

    def test_the_repository_file_reads(self):
        here = kf.read({kf.FILE: (Path(__file__).resolve().parent.parent / kf.FILE).read_bytes()})
        self.assertIn("brain/refactor/1.1.0.json", here)


if __name__ == "__main__":
    unittest.main()
