import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bump  # noqa: E402
import check as cr  # noqa: E402
from layout import work_tree  # noqa: E402


def flow(v, n, engine=2, pools=("saas",), steps=("a",), text="x", flows=None, inputs=None, outputs=None, outcomes=None,
         **props):
    requires = {"engine": engine if isinstance(engine, str) else f">={engine}", **({"flows": flows} if flows else {})}
    contract = {k: x for k, x in (("inputs", inputs), ("outputs", outputs), ("outcomes", outcomes)) if x is not None}
    return {"definitionId": "f", "version": n, "requires": requires, **contract,
            "customProperties": {"tamma:flowVersion": v, "tamma:pools": list(pools), **props},
            "root": {"type": "Flowchart", "activities": [{"id": s, "type": "Step", "text": text} for s in steps]}}


def raw(v, text):
    """A file as written, for what json.dumps would respell."""
    return {f"brain/f/{v}.json": text.encode()}


def tree(*docs):
    return {f"brain/f/{d['customProperties']['tamma:flowVersion']}.json": json.dumps(d).encode() for d in docs}


ONE = flow("1.0.0", 1)


class Bump(unittest.TestCase):
    def check(self, new):
        base = tree(ONE)
        return bump.problems(base, {**base, **tree(new)})

    def test_an_engine_raise_needs_a_minor(self):
        found = self.check(flow("1.0.1", 2, engine=3))
        self.assertTrue(found and "minor" in found[0] and "requires engine 2 → 3" in found[0], found)
        self.assertEqual(self.check(flow("1.1.0", 2, engine=3)), [])

    def test_other_pools_need_a_minor(self):
        found = self.check(flow("1.0.1", 2, pools=("desktop", "saas")))
        self.assertTrue(found and "pools [saas] → [desktop, saas]" in found[0], found)
        self.assertEqual(self.check(flow("1.1.0", 2, pools=("desktop", "saas"))), [])
        self.assertEqual(self.check(flow("1.0.1", 2, pools=("saas",), text="y")), [])  # same pools, other order or not

    def test_sub_flow_pins_need_a_minor(self):
        self.assertTrue(self.check(flow("1.0.1", 2, flows={"g": "^1.0.0"})))

    def test_a_step_added_needs_a_minor_and_removed_a_major(self):
        self.assertTrue(self.check(flow("1.0.1", 2, steps=("a", "b"))))
        self.assertEqual(self.check(flow("1.1.0", 2, steps=("a", "b"))), [])
        found = self.check(flow("1.1.0", 2, steps=()))
        self.assertTrue(found and "major" in found[0], found)
        self.assertEqual(self.check(flow("2.0.0", 2, steps=())), [])

    def test_text_alone_is_a_patch_and_nothing_is_refused(self):
        self.assertEqual(self.check(flow("1.0.1", 2, text="y")), [])
        found = self.check(flow("1.0.1", 2))
        self.assertTrue(found and "changes nothing" in found[0], found)

    def test_a_rollback_is_a_patch(self):
        base = tree(ONE, flow("1.1.0", 2, steps=("a", "b")))
        back = flow("1.1.1", 3, **{"tamma:rollbackOf": "1.0.0"})
        self.assertEqual(bump.problems(base, {**base, **tree(back)}), [])

    def test_the_elsa_version_is_the_place_in_the_history(self):
        found = self.check(flow("1.0.1", 3, text="y"))
        self.assertTrue(found and "version (Elsa's) is 2" in found[0], found)

    def test_published_versions_are_not_checked_again(self):
        base = tree(ONE, flow("1.0.1", 2, engine=3))
        self.assertEqual(bump.problems(base, base), [])

    def test_the_structure_check_runs_it(self):
        base = tree(ONE)
        found = cr.problems(base, {**base, **tree(flow("1.0.1", 2, engine=3))})
        self.assertTrue(any("requires engine 2 → 3" in p for p in found), found)

    def test_a_dotted_engine_rounds_up_as_tamma_reads_it(self):
        # BrainFlowCatalog.ParseEngineRequirement: >=2.1 is engine 3, >=2.0 is engine 2.
        self.assertEqual([bump._engine({"requires": {"engine": e}}) for e in (">=2", ">=2.0", ">=2.1", ">=2.0.1", "2", ">= 2", ">=x")],
                         [2, 2, 3, 3, 0, 0, 0])
        self.assertTrue(self.check(flow("1.0.1", 2, engine=">=2.1")))
        self.assertEqual(self.check(flow("1.1.0", 2, engine=">=2.1")), [])
        base = tree(flow("1.0.0", 1, engine=">=2.0"))
        self.assertEqual(bump.problems(base, {**base, **tree(flow("1.0.1", 2, engine=">=2"))}), [])

    def test_a_lower_engine_is_a_patch(self):
        base = tree(flow("1.0.0", 1, engine=3))
        self.assertEqual(bump.problems(base, {**base, **tree(flow("1.0.1", 2, engine=2))}), [])

    def test_the_elsa_version_is_a_whole_number(self):
        for bad in (None, True, 1.0, "1"):
            d = flow("1.0.0", bad)
            if bad is None:
                del d["version"]
            with self.subTest(version=bad):
                found = bump.problems({}, tree(d))
                self.assertTrue(found and "version (Elsa's)" in found[0], found)
        self.assertTrue(bump.problems({}, raw("1.0.0", '{"definitionId": "f", "version": 1.0, '
                                                       '"customProperties": {"tamma:flowVersion": "1.0.0"}}')))

    def test_inputs_outputs_and_outcomes(self):
        typed = [{"name": "a", "type": "String"}]
        for field in ("inputs", "outputs"):
            base = tree(flow("1.0.0", 1, **{field: typed}))
            with self.subTest(field=field):
                added = flow("1.0.1", 2, **{field: typed + [{"name": "b", "type": "String"}]})
                self.assertTrue(bump.problems(base, {**base, **tree(added)}))
                self.assertEqual(bump.problems(base, {**base, **tree({**added, "customProperties": {
                    **added["customProperties"], "tamma:flowVersion": "1.1.0"}})}), [])
                for changed in ([], [{"name": "a", "type": "Int32"}]):
                    found = bump.problems(base, {**base, **tree(flow("1.1.0", 2, **{field: changed}))})
                    self.assertTrue(found and "major" in found[0], found)
        base = tree(flow("1.0.0", 1, outcomes=["done"]))
        self.assertTrue(bump.problems(base, {**base, **tree(flow("1.0.1", 2, outcomes=["done", "failed"]))}))
        found = bump.problems(base, {**base, **tree(flow("1.1.0", 2, outcomes=[]))})
        self.assertTrue(found and "major" in found[0], found)

    def test_a_null_type_falls_back_to_type_name(self):
        # o["type"]?.ToJsonString() ?? o["typeName"]?.ToJsonString() ?? ""
        base = tree(flow("1.0.0", 1, inputs=[{"name": "a", "type": None, "typeName": "String"}]))
        found = bump.problems(base, {**base, **tree(flow("1.1.0", 2, inputs=[{"name": "a", "type": None, "typeName": "Int32"}]))})
        self.assertTrue(found and "major" in found[0], found)
        # Absent and null are the same: no major.
        base = tree(flow("1.0.0", 1, inputs=[{"name": "a"}]))
        self.assertEqual(bump.problems(base, {**base, **tree(flow("1.0.1", 2, inputs=[{"name": "a", "type": None}], text="y"))}), [])

    def test_a_reordered_object_type_is_a_change(self):
        # tamma's ToJsonString keeps property order.
        base = tree(flow("1.0.0", 1, inputs=[{"name": "a", "type": {"x": 1, "y": 2}}]))
        found = bump.problems(base, {**base, **tree(flow("1.1.0", 2, inputs=[{"name": "a", "type": {"y": 2, "x": 1}}]))})
        self.assertTrue(found and "major" in found[0], found)

    def test_numbers_keep_their_spelling(self):
        one = '{"definitionId": "f", "version": %d, "requires": {"engine": ">=2"}, "customProperties": {"tamma:flowVersion": "%s"%s}, "limit": %s}'
        base = raw("1.0.0", one % (1, "1.0.0", "", "1.0"))
        self.assertEqual(bump.problems(base, {**base, **raw("1.0.1", one % (2, "1.0.1", "", "1.00"))}), [])  # a patch, not nothing
        self.assertTrue(bump.problems(base, {**base, **raw("1.0.1", one % (2, "1.0.1", "", "1.0"))}))  # nothing changed
        base = {**base, **raw("2.0.0", one % (2, "2.0.0", "", "2"))}
        # Not that version's content: not a rollback.
        self.assertEqual(bump.problems(base, {**base, **raw("2.0.1", one % (3, "2.0.1", ', "tamma:rollbackOf": "1.0.0"', "1.00"))}), [])
        self.assertEqual(bump.required(bump._load(base["brain/f/2.0.0.json"]),
                                       bump._load(one % (3, "2.0.1", ', "tamma:rollbackOf": "1.0.0"', "1.00")),
                                       [bump._load(base["brain/f/1.0.0.json"])])[1], ["patch: steps' values, wiring or text changed"])

    def test_a_rollback_whose_content_differs_is_judged_as_any_change(self):
        base = tree(ONE, flow("1.1.0", 2, steps=("a", "b")))
        fake = flow("1.1.1", 3, steps=(), **{"tamma:rollbackOf": "1.0.0"})
        found = bump.problems(base, {**base, **tree(fake)})
        self.assertTrue(found and "major" in found[0], found)

    def test_nested_step_type_changes_are_major(self):
        nested = lambda v, n, t: {**flow(v, n), "root": {"type": "Flowchart", "activities": [
            {"id": "outer", "type": "Sequence", "activities": [{"id": "inner", "type": t}]}]}}
        base = tree(nested("1.0.0", 1, "WriteLine"))
        found = bump.problems(base, {**base, **tree(nested("1.1.0", 2, "SetVariable"))})
        self.assertTrue(found and "step 'inner' changed" in found[0], found)

    def test_pools_reordered_pins_changed_or_removed(self):
        base = tree(flow("1.0.0", 1, pools=("desktop", "saas"), flows={"g": "^1.0.0"}))
        self.assertEqual(bump.problems(base, {**base, **tree(flow("1.0.1", 2, pools=("saas", "desktop"), flows={"g": "^1.0.0"}, text="y"))}), [])
        for pins in ({"g": "^1.1.0"}, None):
            with self.subTest(pins=pins):
                self.assertTrue(bump.problems(base, {**base, **tree(flow("1.0.1", 2, pools=("desktop", "saas"), flows=pins))}))
                self.assertEqual(bump.problems(base, {**base, **tree(flow("1.1.0", 2, pools=("desktop", "saas"), flows=pins))}), [])

    def test_new_versions_after_a_published_history_that_breaks_the_rule(self):
        # Only the new versions are judged, each against the one before it.
        base = tree(ONE, flow("1.0.1", 2, engine=3))
        head = {**base, **tree(flow("1.0.2", 3, engine=3, text="y"), flow("1.0.3", 4, engine=3, pools=("desktop", "saas")))}
        found = bump.problems(base, head)
        self.assertEqual(len(found), 1, found)
        self.assertIn("brain/f/1.0.3.json", found[0])

    def test_every_brain_history_here_passes(self):
        # The rule over all of it, as tamma's test reads every version: nothing published breaks it.
        self.assertEqual(bump.problems({}, work_tree(ROOT)), [])


if __name__ == "__main__":
    unittest.main()
