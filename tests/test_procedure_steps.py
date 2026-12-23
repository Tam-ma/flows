import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import procedure_steps as ps  # noqa: E402


def doc(fid="deploy", version="1.0.0", stages=("plan", "run", "check")) -> bytes:
    return json.dumps({"definitionId": fid, "customProperties": {
        "tamma:flowVersion": version,
        "tamma:catalogSpec": {"stages": [{"stage_id": s, "kind": "work"} for s in stages]}}}).encode()


def facts(flows) -> bytes:
    return json.dumps({"schema": ps.SCHEMA, "flows": flows}).encode()


GOOD = {"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.production"}, "check": {"confirms": "run"}}}}


def tree(flows=GOOD, **files) -> dict:
    return {ps.FILE: facts(flows), "brain/deploy/1.0.0.json": doc(), **files}


def results_doc(version="1.0.0"):
    return json.dumps({"definitionId": "deploy", "customProperties": {
        "tamma:flowVersion": version, "tamma:catalogSpec": {"stages": [
            {"stage_id": "plan", "kind": "work"}, {"stage_id": "run", "kind": "work"},
            {"stage_id": "check", "kind": "work", "result": ["ok", "bad", "unknown"]}]}}}).encode()


class HeldMarks(unittest.TestCase):
    """`held` marks a step as a check, naming the results of it that say the check held."""

    def tree(self, check, base_check=None):
        flows = {"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.production"}, "check": check}}}
        return {ps.FILE: facts(flows), "brain/deploy/1.0.0.json": results_doc()}

    def test_held_names_results_of_the_stage_alone_or_beside_confirms(self):
        for check in ({"held": "ok"}, {"confirms": "run", "held": "ok"}, {"held": "ok bad"}):
            with self.subTest(check=check):
                self.assertEqual(ps.problems({}, self.tree(check)), [])
        for check in ({"held": "fine"}, {"held": " "}, {"held": "ok ok"}):
            with self.subTest(check=check):
                self.assertEqual(ps.problems({}, self.tree(check)),
                                 [f"{ps.FILE}: deploy 1.0.0: check: held names results of the stage, each once, that say its check held"])
        flows = {"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.production", "held": "ok"}}}}
        self.assertEqual(ps.problems({}, {ps.FILE: facts(flows), "brain/deploy/1.0.0.json": results_doc()}),
                         [f"{ps.FILE}: deploy 1.0.0: run is a procedure step or a live check, never both"])

    def test_a_published_version_may_gain_held_marks_and_never_lose_them(self):
        bare = {ps.FILE: facts({"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.production"}, "check": {"confirms": "run"}}}}),
                "brain/deploy/1.0.0.json": results_doc()}
        self.assertEqual(ps.problems(bare, self.tree({"confirms": "run", "held": "ok"})), [])
        self.assertEqual(ps.problems({"brain/deploy/1.0.0.json": results_doc()}, self.tree({"held": "ok"})),
                         [f"{ps.FILE}: deploy 1.0.0 is published: its procedure facts must not change; add a new version"])
        self.assertEqual(ps.problems({ps.FILE: facts({}), "brain/deploy/1.0.0.json": results_doc()},
                                     {ps.FILE: facts({"deploy": {"1.0.0": {"check": {"held": "ok"}}}}),
                                      "brain/deploy/1.0.0.json": results_doc()}), [])
        held = self.tree({"confirms": "run", "held": "ok bad"})
        self.assertEqual(ps.problems(held, self.tree({"confirms": "run", "held": "ok"})),
                         [f"{ps.FILE}: deploy 1.0.0 is published: its held marks may be added to, never taken away"])


class TheFile(unittest.TestCase):
    """procedure-steps.json keeps the procedure facts of each Brain version, flow → version → stage id, beside the
    flow and never in it: the published flow keeps only fields the engine knows."""

    def test_good_facts_pass_and_are_read_per_version(self):
        self.assertEqual(ps.problems({}, tree()), [])
        self.assertEqual(ps.of(tree(), "deploy", "1.0.0"),
                         {"run": {"by_procedure": "deploy.production"}, "check": {"confirms": "run"}})
        self.assertEqual(ps.of(tree(), "deploy", "2.0.0"), {})
        self.assertEqual(ps.of({}, "deploy", "1.0.0"), {})

    def test_the_facts_name_versions_and_stages_there_are(self):
        for flows, want in (
                ({"gone": {"1.0.0": {"run": {"by_procedure": "deploy.production"}}}},
                 "gone 1.0.0: no such Brain version (brain/gone/1.0.0.json)"),
                ({"deploy": {"1.0.0": {"nowhere": {"by_procedure": "deploy.production"}}}},
                 "deploy 1.0.0: nowhere is no stage of that version"),
                ({"deploy": {"1.0.0": {"check": {"confirms": "plan"}}}},
                 "deploy 1.0.0: check confirms plan, which runs no procedure (by_procedure)"),
                ({"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.production", "confirms": "run"}}}},
                 "deploy 1.0.0: run is a procedure step or a live check, never both"),
                ({"deploy": {"1.0.0": {"run": {"by_procedure": ""}}}},
                 "deploy 1.0.0: run: by_procedure names an action, confirms a stage"),
                ({"deploy": {"1.0.0": {"run": {"read_only": True}}}},
                 "deploy 1.0.0: run: by_procedure names an action, confirms a stage")):
            with self.subTest(want=want):
                self.assertEqual(ps.problems({}, tree(flows)), [f"{ps.FILE}: {want}"])

    def test_odd_shapes_are_refused_without_a_crash(self):
        for bad in (b"{", b"[]", json.dumps({"schema": "other", "flows": {}}).encode(), facts([]),
                    facts({"deploy": []}), facts({"deploy": {"1.0.0": []}}), facts({"deploy": {"1.0.0": {"run": []}}})):
            with self.subTest(bad=bad):
                got = ps.problems({}, {ps.FILE: bad, "brain/deploy/1.0.0.json": doc()})
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(ps.FILE))
        self.assertEqual(ps.problems({}, {}), [])

    def test_a_published_versions_facts_never_change(self):
        base = tree()
        self.assertEqual(ps.problems(base, tree()), [])
        changed = {"deploy": {"1.0.0": {"run": {"by_procedure": "deploy.staging"}, "check": {"confirms": "run"}}}}
        self.assertEqual(ps.problems(base, tree(changed)),
                         [f"{ps.FILE}: deploy 1.0.0 is published: its procedure facts must not change; add a new version"])
        self.assertEqual(ps.problems(base, tree({})),
                         [f"{ps.FILE}: deploy 1.0.0 is published: its procedure facts must not change; add a new version"])
        # Facts written for a version published without any change what its checks found.
        bare = {"brain/deploy/1.0.0.json": doc()}
        self.assertEqual(ps.problems(bare, tree()),
                         [f"{ps.FILE}: deploy 1.0.0 is published: its procedure facts must not change; add a new version"])
        # A new version beside it may carry its own.
        two = {**GOOD["deploy"], "2.0.0": {"run": {"by_procedure": "deploy.production"}}}
        self.assertEqual(ps.problems(base, tree({"deploy": two}, **{"brain/deploy/2.0.0.json": doc(version="2.0.0")})), [])

    def test_the_repository_file_is_good_and_not_deployed(self):
        here = json.loads((ROOT / ps.FILE).read_text("utf-8"))
        self.assertEqual(here["schema"], ps.SCHEMA)
        deploy = (ROOT / ".github/workflows/deploy.yml").read_text("utf-8")
        self.assertNotIn(ps.FILE, deploy)


if __name__ == "__main__":
    unittest.main()
