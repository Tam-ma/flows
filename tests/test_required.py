"""The prompts that list `required` variables: exactly those in tests/fixtures/required-variables.json, each with the
tamma call sites that show every step using the prompt sends the variable. A required variable left blank stops the step
before the model is called, so listing one a caller does not send breaks a step that works now."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import prompts as pr  # noqa: E402
from layout import work_tree  # noqa: E402

FIXTURE = json.loads((ROOT / "tests/fixtures/required-variables.json").read_text(encoding="utf-8"))


def fronts() -> dict[str, tuple[dict, str]]:
    tree = work_tree(ROOT)
    return {p.removeprefix("prompts/").removesuffix(".md"): pr.parse(d) for p, d in tree.items()
            if pr.PROMPT_PATH.fullmatch(p)}


class Required(unittest.TestCase):
    def test_the_source_is_pinned(self):
        self.assertEqual(FIXTURE["repository"], "Tam-ma/tamma")
        self.assertRegex(FIXTURE["commit"], r"^[0-9a-f]{40}$")
        for name, entry in FIXTURE["prompts"].items():
            with self.subTest(prompt=name):
                self.assertTrue(entry["sources"])
                for source in entry["sources"]:
                    self.assertRegex(source, r"^src/\S+\.cs:\d+(?:-\d+)?(?:,\d+(?:-\d+)?)* \S")

    def test_only_the_listed_prompts_require_anything(self):
        found = {name: front["required"] for name, (front, _) in fronts().items() if "required" in front}
        self.assertEqual(found, {name: e["required"] for name, e in FIXTURE["prompts"].items()})

    def test_the_prompts_checked_and_left_without_require_nothing(self):
        # Checked against the same commit: each says why no variable is one the prompt cannot do without.
        all_fronts = fronts()
        self.assertFalse(set(FIXTURE["none"]) & set(FIXTURE["prompts"]))
        for name, why in FIXTURE["none"].items():
            with self.subTest(prompt=name):
                self.assertIn(name, all_fronts)
                self.assertNotIn("required", all_fronts[name][0])
                self.assertRegex(why[0], r"^src/\S+\.cs:\d+(?:-\d+)?(?:,\d+(?:-\d+)?)* \S")
                self.assertTrue(all(w.strip() for w in why))
                self.assertTrue([w for w in why[1:] if not w.startswith("src/")], "a reason besides the citations")

    def test_each_required_variable_is_an_input_block(self):
        all_fronts = fronts()
        for name, entry in FIXTURE["prompts"].items():
            front, body = all_fronts[name]
            for var in entry["required"]:
                with self.subTest(prompt=name, variable=var):
                    self.assertIn(var, front["variables"])
                    self.assertRegex(body, r"(?m)^\[([a-z_]+)\]\n\{\{%s\}\}\n\[/\1\]$" % var)


if __name__ == "__main__":
    unittest.main()
