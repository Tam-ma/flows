import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import stage_fields as sf  # noqa: E402

RELEASED = "f64987a1a7caf4869e767bd121d7fa59da1a6c38"
FIELDS = ["kind", "routes", "stage_id", "title"]


def copy(fields=FIELDS, commit=RELEASED, known=None, **more) -> bytes:
    return json.dumps({"schema": sf.SCHEMA, "tamma": {"repository": "Tam-ma/tamma", "path": sf.PATH, "commit": commit},
                       "fields": list(fields), "known": {} if known is None else known, **more}).encode()


def flows_json(released=RELEASED) -> bytes:
    return json.dumps({"sources": {"brain": {"path": "brain", "tooling": {"repository": "Tam-ma/tamma",
                                                                        "released": released}}}}).encode()


def flow(*stages, as_string=False) -> bytes:
    spec = {"stages": list(stages)}
    return json.dumps({"customProperties": {"tamma:catalogSpec": json.dumps(spec) if as_string else spec}}).encode()


def stage(sid="look", **more):
    return {"stage_id": sid, "title": "Look", "kind": "work", **more}


def tree(data=None, **files) -> dict:
    return {"flows.json": flows_json(), sf.FILE: copy() if data is None else data, **files}


class Unknown(unittest.TestCase):
    """A stage field the pinned engine does not know is an error in every version, whatever engine it declares."""

    def test_a_field_tamma_does_not_know_is_refused(self):
        head = tree(**{"brain/x/1.0.0.json": flow(stage(), stage("run", by_procedure="deploy.production"))})
        self.assertEqual(sf.problems({}, head),
                         ["brain/x/1.0.0.json: stage run: by_procedure is no stage field of the pinned tamma "
                          f"({sf.FILE}); keep a fact of ours in procedure-steps.json"])

    def test_known_fields_pass_in_a_spec_written_as_a_string_too(self):
        head = tree(**{"brain/x/1.0.0.json": flow(stage(routes={}), as_string=True)})
        self.assertEqual(sf.problems({}, head), [])
        head = tree(**{"brain/x/1.0.0.json": flow(stage(confirms="run"), as_string=True)})
        self.assertEqual(len(sf.problems({}, head)), 1)

    def test_every_version_counts_published_ones_too(self):
        old = {"brain/x/1.0.0.json": flow(stage(extra=1))}
        head = tree(**old)
        self.assertEqual(len(sf.problems(dict(old), head)), 1)

    def test_a_published_version_may_be_a_known_exception(self):
        old = {"brain/x/1.0.0.json": flow(stage(extra=1))}
        head = tree(copy(known={"brain/x/1.0.0.json": {"look": ["extra"]}}), **old)
        self.assertEqual(sf.problems(dict(old), head), [])
        # Only for a published version, and only for the fields listed.
        new = tree(copy(known={"brain/x/1.0.0.json": {"look": ["extra"]}}), **old)
        got = sf.problems({}, new)
        self.assertEqual(got[0], f"{sf.FILE}: known names brain/x/1.0.0.json, which is not published: a new version "
                                 "carries no unknown field")
        self.assertEqual(len(got), 2)  # and the new version's field is refused
        more = {"brain/x/1.0.0.json": flow(stage(extra=1, other=2))}
        got = sf.problems(dict(more), tree(copy(known={"brain/x/1.0.0.json": {"look": ["extra"]}}), **more))
        self.assertEqual(len(got), 1)
        self.assertIn("other", got[0])

    def test_the_copy_is_the_pinned_tammas(self):
        self.assertEqual(sf.problems({}, tree(copy(commit="b" * 40))),
                         [f"{sf.FILE}: tamma.commit is {'b' * 40}, and flows.json releases Brain flows against {RELEASED}: "
                          "copy the stage fields at that commit"])
        for bad in (b"{", copy(fields=[]), copy(fields=["a", 1]), copy(extra=1), copy(known=[])):
            with self.subTest(bad=bad):
                got = sf.problems({}, tree(bad))
                self.assertEqual(len(got), 1)
                self.assertTrue(got[0].startswith(sf.FILE), got)
        self.assertEqual(sf.problems({sf.FILE: copy()}, {"flows.json": flows_json()}),
                         [f"{sf.FILE} was removed: it lists the stage fields the pinned tamma knows"])
        self.assertEqual(sf.problems({}, {}), [])

    def test_the_repository_file_is_the_pinned_tammas(self):
        here = json.loads((ROOT / sf.FILE).read_text("utf-8"))
        flows = json.loads((ROOT / "flows.json").read_text("utf-8"))
        self.assertEqual(here["tamma"]["commit"], flows["sources"]["brain"]["tooling"]["released"])
        self.assertEqual(here["known"], {})  # no published version carries an unknown stage field
        self.assertNotIn("by_procedure", here["fields"])
        self.assertNotIn("confirms", here["fields"])


class AtTamma(unittest.TestCase):
    """At the pinned commit, the list is the JSON names of tamma's CatalogStageSpec."""

    SOURCE = '''
public sealed record CatalogSubFlow
{
    [JsonPropertyName("workflow_id")] public required string WorkflowId { get; init; }
}

public sealed record CatalogStageSpec
{
    [JsonPropertyName("stage_id")] public required string StageId { get; init; }
    [JsonPropertyName("title")] public required string Title { get; init; }
    [JsonPropertyName("kind")]
    public required string Kind { get; init; }
    [JsonPropertyName("routes")] public Dictionary<string, CatalogRoute?>? Routes { get; init; }
    public bool IsGate => Kind == "gate";
}
'''

    def clone(self, text):
        d = Path(tempfile.mkdtemp())
        (d / sf.PATH).parent.mkdir(parents=True)
        (d / sf.PATH).write_text(text, "utf-8")
        return d

    def test_the_copy_matches_tamma(self):
        self.assertEqual(sf.fields_in(self.SOURCE), FIELDS)
        self.assertEqual(sf.tamma_problems(tree(), self.clone(self.SOURCE)), [])
        more = self.SOURCE.replace('[JsonPropertyName("title")]', '[JsonPropertyName("read_only")] public bool R { get; init; }\n    [JsonPropertyName("title")]')
        self.assertEqual(sf.tamma_problems(tree(), self.clone(more)),
                         [f"{sf.FILE}: the pinned tamma's stage fields differ: it also has read_only"])
        self.assertEqual(sf.tamma_problems(tree(), self.clone("nothing here")),
                         [f"tamma has no CatalogStageSpec in {sf.PATH}"])

    def test_the_fields_of_the_real_record(self):
        here = json.loads((ROOT / sf.FILE).read_text("utf-8"))["fields"]
        for f in ("stage_id", "routes", "after", "call", "prompt", "output", "hash", "seats"):
            self.assertIn(f, here)
        self.assertEqual(here, sorted(here))


if __name__ == "__main__":
    unittest.main()
