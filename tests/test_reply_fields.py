import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import reply_fields as rf  # noqa: E402
from layout import sha256, work_tree  # noqa: E402

SHAPES = {
    "review": {"reader": "R", "fields": {
        "decision": {"type": "string", "required": True, "values": ["approve", "request-changes"], "ignoresCase": False},
        "issues": {"type": "array", "required": True},
        "issues[]": {"type": "object", "required": False},
        "issues[].severity": {"type": "string", "required": True, "values": ["major", "minor"], "ignoresCase": True},
        "issues[].fix": {"type": "string", "required": True},
        "issues[].line": {"type": "string", "required": False},
        "subject": {"type": "object", "required": False},
        "subject.kind": {"type": "string", "required": True},
        "verdict": {"type": "object", "required": False},
        "verdict.blockingIssues": {"type": "array", "required": False},
        "verdict.blockingIssues[]": {"type": "string", "required": False, "refused": True}}},
    "status": {"reader": "S", "fields": {
        "status": {"type": "string", "required": True, "values": ["success"], "ignoresCase": True, "otherwise": "failed"},
        "stage": {"type": "string", "required": False}}},
    "list": {"reader": "L", "fields": {"[]": {"type": "string", "required": False}}},
}
DOC = {"schema": rf.SCHEMA, "shapes": SHAPES, "cells": {
    "security/review": {"shapes": ["review"], "text": False, "askFor": []},
    "security/deploy": {"shapes": ["status"], "text": False, "askFor": ["status", "stage"]},
    "security/scan": {"shapes": [], "text": True, "askFor": []},
    "security/ask": {"shapes": ["list"], "text": False, "askFor": ["questions"]},
    "security/gone": {"shapes": ["status"], "text": False, "askFor": []},
}}


def prompt(body: str) -> bytes:
    return ("---\nversion: 1\n---\n" + body).encode()


def tree(review: str, **more) -> dict:
    data = json.dumps(DOC).encode()
    out = {rf.FIELDS: data, rf.PIN: json.dumps({"repository": "Tam-ma/tamma", "commit": "a" * 40, "path": "x.json",
                                                "sha256": sha256(data)}).encode(),
           "prompts/security/_system.md": prompt("You are it.\n"),
           "prompts/security/review.md": prompt(review),
           "prompts/security/deploy.md": prompt('Reply with `{"status": "success|failed", "stage": "x"}`.\n'),
           "prompts/security/scan.md": prompt("Scan.\n"),
           "prompts/security/ask.md": prompt('Reply with:\n```json\n["a question"]\n```\n'),
           "prompts/security/other.md": prompt("Other.\n")}
    return {**out, **more}


GOOD = ('Reply with:\n```json\n{"decision": "approve|request-changes", "issues": [{"severity": "MAJOR|minor", '
        '"fix": "x", "line": "12"}]}\n```\n`decision` is `approve` when no issue is `major`.\n')


class Load(unittest.TestCase):
    def test_the_pin(self):
        t = tree(GOOD)
        self.assertEqual(rf.load(t)["schema"], rf.SCHEMA)
        for change, why in (({rf.FIELDS: t[rf.FIELDS] + b" "}, "sha256 differs"),
                            ({rf.PIN: b'{"repository": "x"}'}, "holds repository, commit"),
                            ({rf.PIN: b"nope"}, "is not JSON")):
            with self.subTest(why=why), self.assertRaisesRegex(rf.Invalid, why):
                rf.load({**t, **change})
        with self.assertRaisesRegex(rf.Invalid, "go together"):
            rf.load({k: v for k, v in t.items() if k != rf.PIN})
        bad = dict(DOC, cells={"a/b": {"shapes": ["nope"]}})
        data = json.dumps(bad).encode()
        pin = json.dumps({"repository": "r", "commit": "a" * 40, "path": "p", "sha256": sha256(data)}).encode()
        with self.assertRaisesRegex(rf.Invalid, "names shapes it does not define: nope"):
            rf.load({rf.FIELDS: data, rf.PIN: pin})


class Differences(unittest.TestCase):
    def found(self, review: str) -> list[str]:
        return [d for d in rf.differences(tree(review), DOC) if d.startswith("security/review")]

    def test_a_matching_reply_has_none(self):
        self.assertEqual(self.found(GOOD), [])

    def test_each_kind(self):
        for old, new, want in (
                ('"fix": "x", ', "", "issues[].fix: missing: says absent; tamma: required string"),
                ('"line": "12"', '"line": 12', "issues[].line: type: says integer; tamma: string"),
                ("approve|request-changes", "APPROVE|request-changes",
                 "decision: values: says APPROVE; tamma: approve|request-changes"),
                ("MAJOR|minor", "major|minor|nit", "issues[].severity: values: says nit; tamma: major|minor"),
                ('"line": "12"}', '"line": "12", "extra": {"a": 1}}', "issues[].extra: unknown"),
                ("`approve` when", "`approve` or `hold` when", "decision: values: says hold"),
                ('"decision": ', '"verdict": {"blockingIssues": ["x"]}, "decision": ',
                 "verdict.blockingIssues[]: refused: says asks for it")):
            with self.subTest(want=want):
                got = self.found(GOOD.replace(old, new))
                self.assertTrue(any(want in d for d in got), got)
        # Below an unknown field nothing more is listed; a required field counts only where its parent is.
        got = self.found(GOOD.replace('"line": "12"}', '"line": "12", "extra": {"a": 1}}'))
        self.assertFalse(any("extra.a" in d for d in got), got)
        self.assertFalse(any("subject.kind" in d for d in got), got)
        # A word in prose that another field allows is about that field.
        self.assertFalse(any("says major" in d for d in self.found(GOOD)))

    def test_cells(self):
        got = rf.differences(tree(GOOD), DOC)
        self.assertIn("security/gone: tamma reads it; there is no prompts/security/gone.md", got)
        # The default a field falls back to is accepted; what askFor names must be asked for.
        self.assertFalse(any("says failed" in d for d in got), got)
        self.assertFalse(any(d.startswith("security/deploy") and "askFor" in d for d in got), got)
        t = tree(GOOD, **{"prompts/security/deploy.md": prompt('Reply with `{"status": "success"}`.\n')})
        self.assertIn("security/deploy: [status] askFor stage: missing: says nothing; tamma: asks for it",
                      rf.differences(t, DOC))
        # Raw text only, and a whole reply that is a list: askFor counts only names the matched shape has.
        self.assertFalse(any(d.startswith(("security/scan", "security/ask")) for d in got), got)
        t = tree(GOOD, **{"prompts/security/deploy.md": prompt("Say how it went.\n")})
        self.assertIn("security/deploy: states no JSON reply; tamma expects one of status", rf.differences(t, DOC))
        self.assertEqual(rf.uncovered(tree(GOOD), DOC), ["prompts/security/other.md"])


class Known(unittest.TestCase):
    def test_only_the_known_differences_pass(self):
        t = tree(GOOD.replace('"fix": "x", ', ""))
        now = rf.differences(t, rf.load(t))
        self.assertEqual(rf.problems({**t, rf.KNOWN: json.dumps(now).encode()}), [])
        got = rf.problems(t)
        self.assertTrue(got and all(p.startswith("reply fields: new difference: ") for p in got), got)
        fixed = tree(GOOD)
        got = rf.problems({**fixed, rf.KNOWN: json.dumps(now).encode()})
        self.assertTrue(any(p.startswith(f"reply fields: fixed, so take it out of {rf.KNOWN}") for p in got), got)
        self.assertEqual(rf.problems({"prompts/security/x.md": b"x"}), [], "no list, nothing to check")


class ThisRepository(unittest.TestCase):
    def test_the_prompts_here_differ_only_as_known(self):
        t = work_tree(ROOT)
        self.assertEqual(rf.problems(t), [])
        pin = json.loads(t[rf.PIN])
        self.assertEqual(pin["repository"], "Tam-ma/tamma")
        self.assertEqual(sha256(t[rf.FIELDS]), pin["sha256"])


if __name__ == "__main__":
    unittest.main()
