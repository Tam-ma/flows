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


LATER = {"commit": "f61e0c2de40e880e357d937f67a714820740bfd4", "fields": {"read_only": 17}}


def versioned(engine, *stages) -> bytes:
    return json.dumps({"requires": {"engine": engine}, "customProperties": {"tamma:catalogSpec": {"stages": list(stages)}}}).encode()


class Later(unittest.TestCase):
    """A field a later tamma adds may be on a version only when its requires.engine is at least that field's engine:
    the pinned engine then holds the version."""

    def test_a_later_field_on_a_version_that_requires_its_engine_passes(self):
        head = tree(copy(later=LATER), **{"brain/x/1.0.0.json": versioned(">=17", stage(read_only=True))})
        self.assertEqual(sf.problems({}, head), [])

    def test_a_later_field_on_a_lower_version_is_refused(self):
        for engine in (">=16", None):
            with self.subTest(engine=engine):
                doc = versioned(engine, stage(read_only=True)) if engine else flow(stage(read_only=True))
                head = tree(copy(later=LATER), **{"brain/x/1.0.0.json": doc})
                self.assertEqual(sf.problems({}, head),
                                 ["brain/x/1.0.0.json: stage look: read_only is a stage field from engine 17; its "
                                  "requires.engine has to be at least >=17, so the pinned engine holds it"])

    def test_without_later_the_field_is_unknown(self):
        head = tree(**{"brain/x/1.0.0.json": versioned(">=17", stage(read_only=True))})
        self.assertIn("is no stage field of the pinned tamma", sf.problems({}, head)[0])

    def test_a_later_field_the_pin_already_has_is_refused(self):
        head = tree(copy(fields=FIELDS + ["read_only"], later=LATER))
        self.assertEqual(sf.problems({}, head), [f"{sf.FILE}: later names read_only, which the pinned tamma already has: "
                                                 "take it out of later"])

    def test_read_only_as_tamma_validates_it(self):
        def found(engine=">=17", **more):
            st = {"stage_id": "look", "title": "Look", "kind": "work", "read_only": True, **more}
            return sf.problems({}, tree(copy(fields=FIELDS + ["allowed_tools", "proof_kind", "action_key",
                                                              "human_approval_action"], later=LATER),
                                        **{"brain/x/1.0.0.json": versioned(engine, st)}))
        self.assertEqual(found(allowed_tools=["read", "grep", "glob", "bash"], proof_kind="document"), [])
        self.assertEqual(found(allowed_tools=["read", "web_fetch"]),
                         ["brain/x/1.0.0.json: stage look: with read_only, allowed_tools has only read, grep, glob, bash "
                          "(git_read, forge_read and tracker_read too from engine 18)"])
        self.assertEqual(found(kind="gate"), ["brain/x/1.0.0.json: stage look: read_only is only allowed on work and "
                                              "review_vote stages"])
        self.assertEqual(found(read_only=False), ["brain/x/1.0.0.json: stage look: read_only is true or left out"])
        self.assertEqual(len(found(proof_kind="action_done", action_key="x", human_approval_action="y")), 3)

    def test_read_only_reads_git_the_code_host_and_the_tracker_from_engine_18(self):
        """Tam-ma/tamma#853 (engine 18) lets a read_only stage use git_read, forge_read and tracker_read."""
        def found(engine, tools):
            st = {"stage_id": "look", "title": "Look", "kind": "work", "read_only": True, "allowed_tools": tools,
                  "proof_kind": "document"}
            return sf.problems({}, tree(copy(fields=FIELDS + ["allowed_tools", "proof_kind"], later=LATER),
                                        **{"brain/x/1.0.0.json": versioned(engine, st)}))
        reads = ["read", "git_read", "forge_read", "tracker_read"]
        self.assertEqual(found(">=18", reads), [])
        self.assertEqual(found(">=19", reads + ["grep", "glob", "bash"]), [])
        for tool in ("git_read", "forge_read", "tracker_read"):
            with self.subTest(tool=tool):
                self.assertEqual(len(found(">=17", ["read", tool])), 1, "engine 17 has no read tools on read_only")
        self.assertEqual(found(">=18", ["read", "edit"]),
                         ["brain/x/1.0.0.json: stage look: with read_only, allowed_tools has only read, grep, glob, bash, "
                          "git_read, forge_read, tracker_read"])

    def test_its_shape(self):
        for bad in ({"commit": "x", "fields": {}}, {"commit": "a" * 40, "fields": {"read_only": "17"}},
                    {"commit": "a" * 40}, []):
            with self.subTest(bad=bad):
                got = sf.problems({}, tree(copy(later=bad)))
                self.assertEqual(len(got), 1)
                self.assertTrue(got[0].startswith(sf.FILE), got)

    def test_at_tammas_main_each_later_field_is_there(self):
        d = Path(tempfile.mkdtemp())
        (d / sf.PATH).parent.mkdir(parents=True)
        (d / sf.PATH).write_text(AtTamma.SOURCE, "utf-8")
        self.assertEqual(sf.later_problems(tree(copy(later=LATER)), d),
                         [f"{sf.FILE}: later names read_only, which tamma's main has no stage field of"])
        (d / sf.PATH).write_text(AtTamma.SOURCE.replace('[JsonPropertyName("title")]',
                                                        '[JsonPropertyName("read_only")] public bool? R { get; init; }\n    [JsonPropertyName("title")]'), "utf-8")
        self.assertEqual(sf.later_problems(tree(copy(later=LATER)), d), [])
        self.assertEqual(sf.later_problems(tree(), d), [])

    def test_the_pinned_tamma_has_read_only(self):
        """Engine 17 brought it, and the released pin is past it: it is one of `fields`, and nothing is `later`."""
        here = json.loads((ROOT / sf.FILE).read_text("utf-8"))
        self.assertIn("read_only", here["fields"])
        self.assertNotIn("later", here)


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


class EngineOf(unittest.TestCase):
    """requires.engine read as tamma reads it (BrainFlowIndex.ParseEngineRequirement at 2b7ab196): `>=` then whole
    numbers split by dots; a non-zero part after the first needs the next engine."""

    @staticmethod
    def of(text):
        return sf.engine_of({"requires": {"engine": text}})

    def test_whole_and_dotted_forms(self):
        for text, want in ((">=18", 18), (">=18.0", 18), (">=17.1", 18), (">=17.0.1", 18), (">=17.0.0", 17)):
            with self.subTest(text=text):
                self.assertEqual(self.of(text), want)

    def test_what_tamma_refuses_reads_as_engine_1(self):
        for text in (">= 18", ">=x", ">=18.", ">=-1", " >=18", "18", ">=+18", ">=1 8"):
            with self.subTest(text=text):
                self.assertEqual(self.of(text), 1)

    def test_no_requires_or_no_engine(self):
        self.assertEqual(sf.engine_of({}), 1)
        self.assertEqual(sf.engine_of({"requires": {}}), 1)
        self.assertEqual(sf.engine_of({"requires": "x"}), 1)


if __name__ == "__main__":
    unittest.main()
