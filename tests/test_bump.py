import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bump  # noqa: E402
import check as cr  # noqa: E402
from layout import work_tree  # noqa: E402


def flow(v, n, engine=2, pools=("saas",), steps=("a",), text="x", flows=None, **props):
    requires = {"engine": f">={engine}", **({"flows": flows} if flows else {})}
    return {"definitionId": "f", "version": n, "requires": requires,
            "customProperties": {"tamma:flowVersion": v, "tamma:pools": list(pools), **props},
            "root": {"type": "Flowchart", "activities": [{"id": s, "type": "Step", "text": text} for s in steps]}}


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

    def test_every_brain_history_here_passes(self):
        # The rule over all of it, as tamma's test reads every version: nothing published breaks it.
        self.assertEqual(bump.problems({}, work_tree(ROOT)), [])


if __name__ == "__main__":
    unittest.main()
