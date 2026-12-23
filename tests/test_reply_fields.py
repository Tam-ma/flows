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
DOC = {"schema": rf.SCHEMA, "extraFields": "ignored", "shapes": SHAPES, "cells": {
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
        dangling = {"x": {"type": "string", "required": True, "when": {"y": ["1"]}}}
        for bad, why in ((dict(DOC, cells={"a/b": {"shapes": ["nope"]}}), "names shapes it does not define: nope"),
                         ({k: v for k, v in DOC.items() if k != "extraFields"}, "extraFields"),
                         (dict(DOC, shapes={**SHAPES, "d": {"reader": "D", "fields": dangling}}), "d x: when or orElse")):
            data = json.dumps(bad).encode()
            pin = json.dumps({"repository": "r", "commit": "a" * 40, "path": "p", "sha256": sha256(data)}).encode()
            with self.subTest(why=why), self.assertRaisesRegex(rf.Invalid, why):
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
                ("`approve` when", "`approve` or `hold` when", "decision: values: says hold"),
                ("`approve` when", "`approve` or `major` when", "decision: values: says major"),
                ('"approve|request-changes"', "null", "decision: type: says null; tamma: string"),
                ('"approve|request-changes"', '""', 'decision: values: says ""'),
                ("approve|request-changes", "approve|false", "decision: values: says false"),
                ('[{"severity"', '[{"severity": "minor"}, {"severity"', "issues[].fix: missing"),
                ('"decision": ', '"verdict": {"blockingIssues": ["x"]}, "decision": ',
                 "verdict.blockingIssues[]: refused: says asks for it")):
            with self.subTest(want=want):
                got = self.found(GOOD.replace(old, new))
                self.assertTrue(any(want in d for d in got), got)
        # Tamma's readers ignore fields a shape lacks; a required field counts only where its parent is.
        self.assertEqual(self.found(GOOD.replace('"line": "12"}', '"line": "12", "extra": {"a": 1}}')), [])
        self.assertEqual(self.found(GOOD.replace('"decision": ', '"other": 1, "decision": ')), [])
        # A value after "when", or in the next sentence, is not about the field named before it.
        self.assertFalse(any("says major" in d for d in self.found(GOOD)))
        self.assertEqual(self.found(GOOD + "`decision` is `approve` at most. `major` is worst.\n"), [])
        # An optional field may be null.
        self.assertEqual(self.found(GOOD.replace('"line": "12"', '"line": null')), [])

    def test_a_shape_that_refuses_other_fields(self):
        shapes = {**SHAPES, "review": {**SHAPES["review"], "extraFields": "refused"}}
        doc = {**DOC, "shapes": shapes}
        found = lambda body: [d for d in rf.differences(tree(body), doc) if d.startswith("security/review")]  # noqa: E731
        self.assertEqual(found(GOOD), [])
        for old, new, want in (('"decision": ', '"other": 1, "decision": ', "other: extra: says states it"),
                               ('"line": "12"}', '"line": "12", "extra": {"a": 1}}', "issues[].extra: extra")):
            with self.subTest(want=want):
                got = found(GOOD.replace(old, new))
                self.assertTrue(any(want in d for d in got), got)
        # An empty key is a field too; a list's items are not.
        got = found(GOOD.replace('"decision": ', '"": "x", "decision": '))
        self.assertTrue(any('"": extra' in d for d in got), got)
        loose = {**doc, "shapes": {**shapes, "review": {**shapes["review"], "fields": {
            **SHAPES["review"]["fields"], "links": {"type": "array", "required": False}}}}}
        self.assertEqual([d for d in rf.differences(tree(GOOD.replace('"decision": ', '"links": ["x"], "decision": ')),
                                                     loose) if d.startswith("security/review")], [])
        # Only the shape's own word refuses: the list's word stays ignored.
        self.assertEqual(self.found(GOOD.replace('"decision": ', '"other": 1, "decision": ')), [])
        data = json.dumps({**DOC, "shapes": {**SHAPES, "review": {**SHAPES["review"], "extraFields": "maybe"}}}).encode()
        pin = json.dumps({"repository": "r", "commit": "a" * 40, "path": "p", "sha256": sha256(data)}).encode()
        with self.assertRaisesRegex(rf.Invalid, "review: extraFields is ignored or refused"):
            rf.load({rf.FIELDS: data, rf.PIN: pin})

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
        # A reply also used as text still has to match a shape.
        doc = dict(DOC, cells={**DOC["cells"], "security/deploy": dict(DOC["cells"]["security/deploy"], text=True)})
        self.assertIn("security/deploy: states no JSON reply; tamma expects one of status", rf.differences(t, doc))
        # The reply's container: an object where tamma reads a list, and objects where it reads text items.
        for reply, want in (('Reply with `{"questions": 42}`.\n', "[list] (reply): type: says an object"),
                            ('Reply with:\n```json\n[{"q": "one"}]\n```\n', "[list] []: type: says object")):
            t = tree(GOOD, **{"prompts/security/ask.md": prompt(reply)})
            with self.subTest(reply=reply):
                self.assertTrue(any(d.startswith("security/ask") and want in d for d in rf.differences(t, DOC)))
        self.assertEqual(rf.uncovered(tree(GOOD), DOC), ["prompts/security/other.md"])


class Conditional(unittest.TestCase):
    """`when` and `orElse`, as tamma's contracts/README.md defines them: a field is missing when it is required, its
    `when` holds, and neither it nor a field in `orElse` is there."""
    SHAPE = {"reader": "C", "fields": {
        "split": {"type": "boolean", "required": False},
        "splitReason": {"type": "string", "required": True, "when": {"split": ["true"]}},
        "kind": {"type": "string", "required": True, "orElse": ["type"]},
        "type": {"type": "string", "required": False},
        "items": {"type": "array", "required": False},
        "items[]": {"type": "object", "required": False},
        "items[].risk": {"type": "string", "required": False},
        "items[].fix": {"type": "string", "required": False},
        "escalation": {"type": "string", "required": True, "when": {"items[].risk": ["HIGH", "critical"]}},
        "files": {"type": "array", "required": True, "when": {"items[].fix": ["*"]}}}}

    def found(self, reply: str, prose: str = "") -> list[str]:
        body = "Reply with:\n```json\n" + reply + "\n```\n" + prose
        sample = rf.stated(body)[0]
        prose, triggers = rf.prose_for(body, sample, [self.SHAPE])
        return [f"{p}: {kind}: {expects}" for p, kind, _, expects in rf.compare(sample, prose, self.SHAPE, triggers)]

    def test_when(self):
        self.assertEqual(self.found('{"kind": "a"}'), [], "a field the prompt never states cannot meet a when")
        self.assertEqual(self.found('{"kind": "a", "split": true}'),
                         ["splitReason: missing: required string when split is true"])
        # A sample that shows false still allows true: the prompt covers every reply it allows.
        self.assertEqual(self.found('{"kind": "a", "split": false}'),
                         ["splitReason: missing: required string when split is true"])
        self.assertEqual(self.found('{"kind": "a", "split": false, "splitReason": ""}'), [])
        # Through a list, one item can be enough; values compare without case, from samples and prose.
        self.assertEqual(self.found('{"kind": "a", "items": [{"risk": "low|medium"}]}'), [])
        self.assertIn("escalation: missing: required string when items[].risk is HIGH|critical",
                      self.found('{"kind": "a", "items": [{"risk": "low|high"}]}'))
        self.assertIn("escalation: missing: required string when items[].risk is HIGH|critical",
                      self.found('{"kind": "a", "items": [{"risk": "low"}]}', "`risk` is `low` or `critical`.\n"))
        # "*" is content that is not empty.
        self.assertEqual(self.found('{"kind": "a", "items": [{"fix": "how"}]}'),
                         ["files: missing: required array when items[].fix is *"])
        self.assertEqual(self.found('{"kind": "a", "items": [{"fix": ""}]}'), [])
        self.assertEqual(self.found('{"kind": "a", "items": [{"risk": "low"}]}'), [])
        # A field the sample leaves out but the prose asks for, `true` included.
        self.assertEqual(self.found('{"kind": "a"}', "Set `split` to `true` when the work has parts.\n"),
                         ["splitReason: missing: required string when split is true"])

    def test_the_same_list_item(self):
        shape = {"reader": "A", "fields": {
            "c": {"type": "array", "required": True},
            "c[]": {"type": "object", "required": False},
            "c[].form": {"type": "string", "required": True, "values": ["gwt", "list"]},
            "c[].given": {"type": "string", "required": True, "when": {"c[].form": ["gwt"]}},
            "c[].statement": {"type": "string", "required": True, "when": {"c[].form": ["list"]}},
            "c[].fix": {"type": "string", "required": False},
            "c[].advice": {"type": "string", "required": True, "orElse": ["c[].fix"]}}}
        self.SHAPE = shape
        two = ('{"c": [{"form": "gwt", "given": "g", "fix": "f"}, {"form": "list", "statement": "s", "fix": "f"}]}')
        # Each item carries the fields of its own form, even when the prose names both forms.
        self.assertEqual(self.found(two, "`form` is `gwt` or `list`.\n"), [])
        self.assertEqual(self.found(two.replace('"list", "statement"', '"gwt", "statement"')),
                         ["c[].given: missing: required string when c[].form is gwt"])
        # orElse is met by the same item, not by another.
        self.assertEqual(self.found(two.replace(', "fix": "f"}]', "}]")),
                         ["c[].advice: missing: required string, unless c[].fix is there"])

    def test_or_else(self):
        self.assertEqual(self.found('{"type": "a"}'), [])
        self.assertEqual(self.found('{"other": "a"}'), ["kind: missing: required string, unless type is there"])


class Matching(unittest.TestCase):
    def test_ask_for_by_place(self):
        shape = {"reader": "D", "fields": {"name": {"type": "string", "required": False},
                                           "alts": {"type": "array", "required": False},
                                           "alts[]": {"type": "object", "required": False},
                                           "alts[].label": {"type": "string", "required": False}}}
        self.assertEqual(rf.asked_for({"alts": [{"label": "x"}]}, shape, ["label", "name"]), ["name"])
        self.assertEqual(rf.asked_for({"label": "x", "name": "n"}, shape, ["label"]), ["label"],
                         "a root field of that name is not the item's")
        self.assertEqual(rf.asked_for({"name": "n"}, shape, ["other"]), [], "not a field of the shape")

    def test_blocker_types(self):
        field = {"type": "string", "values": ["debuggingstuck"], "ignoresCase": False}
        self.assertTrue(rf.accepts(field, "Debugging-Stuck", "blocker_type"))
        self.assertTrue(rf.accepts(field, "debugging stuck", "blocker_type"))
        self.assertFalse(rf.accepts(field, "debugging-stuck", "other"))


class Problems(unittest.TestCase):
    def test_any_difference_fails(self):
        whole = {"prompts/security/gone.md": prompt('Reply with `{"status": "success"}`.\n')}
        self.assertEqual(rf.problems(tree(GOOD, **whole)), [])
        got = rf.problems(tree(GOOD.replace('"fix": "x", ', ""), **whole))
        self.assertEqual(got, ["reply fields: security/review: [review] issues[].fix: missing: says absent; "
                               "tamma: required string"])
        self.assertEqual(rf.problems({"prompts/security/x.md": b"x"}), [], "no list, nothing to check")


class ThisRepository(unittest.TestCase):
    def test_the_prompts_here_match(self):
        t = work_tree(ROOT)
        self.assertEqual(rf.problems(t), [])
        pin = json.loads(t[rf.PIN])
        self.assertEqual(pin["repository"], "Tam-ma/tamma")
        self.assertEqual(sha256(t[rf.FIELDS]), pin["sha256"])


if __name__ == "__main__":
    unittest.main()
