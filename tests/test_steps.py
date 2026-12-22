import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import steps as st  # noqa: E402


def md(body: str) -> bytes:
    return ("---\nversion: 1\n---\n" + body).encode()


READY = md("Review the change.\n")
NOT_READY = md("Review it.\n\n[plan]\n{{planJson}}\n[/plan]\n")  # an input block: not sendable as a step's method yet
PROMPTS = {"prompts/reviewer/_system.md": md("You are the reviewer.\n"), "prompts/reviewer/review-code.md": READY,
           "prompts/developer/_system.md": md("You are the developer.\n"), "prompts/developer/implement-tdd.md": NOT_READY}
REVIEW = {"role": "reviewer", "action": "review-code"}
TDD = {"role": "developer", "action": "implement-tdd"}
SOURCE = "steps/coding-2.0.0.json"
BRAIN = "brain/desktop-coding/2.0.0.json"
LOCAL = "local/adl.coding/2.0.0.json"


def source(targets=(BRAIN, LOCAL), **steps):
    steps = steps or {"build": {"role": "developer", "prompt": TDD, "brief": "Build it."},
                      "code_review": {"role": "reviewer", "prompt": REVIEW, "brief": "Review it."}}
    return json.dumps({"about": "The coding steps.", "targets": list(targets), "steps": steps}).encode()


def brain(*stages):
    return json.dumps({"customProperties": {"tamma:catalogSpec": {"stages": list(stages)}}}).encode()


def local(*stages):
    return json.dumps({"id": "adl.coding", "version": "2.0.0", "stages": list(stages)}).encode()


def stage(sid, role, brief, prompt=None, fill=False):
    s = {"stage_id": sid, "role": role, "brief": {"fill": brief} if fill else brief}
    if prompt:
        s["prompt"] = prompt
    return s


def good():
    return {**PROMPTS, SOURCE: source(),
            BRAIN: brain(stage("build", "developer", "Build it. The run's pass is {input.pass}.", fill=True),
                         stage("code_review", "reviewer", "Review it. Report values: none.", REVIEW)),
            LOCAL: local(stage("build", "developer", "Build it."), stage("code_review", "reviewer", "Review it. On local.", REVIEW))}


class SharedSteps(unittest.TestCase):
    def test_targets_that_share_the_steps_pass(self):
        self.assertEqual(st.problems(good()), [])

    def test_no_source_no_problem(self):
        self.assertEqual(st.problems({BRAIN: brain(stage("build", "x", "y"))}), [])

    def test_a_target_not_here_yet_is_not_checked(self):
        tree = good()
        del tree[LOCAL]
        self.assertEqual(st.problems(tree), [])

    def test_a_brief_starts_with_the_shared_text(self):
        tree = {**good(), LOCAL: local(stage("build", "developer", "Build it carefully."),
                                       stage("code_review", "reviewer", "Review it.", REVIEW))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: stage build: its brief does not start with the text of {SOURCE}"])

    def test_the_role_is_the_shared_one(self):
        tree = {**good(), LOCAL: local(stage("build", "tester", "Build it."), stage("code_review", "reviewer", "Review it.", REVIEW))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: stage build: its role is not the one {SOURCE} gives"])

    def test_every_shared_step_is_a_stage(self):
        tree = {**good(), LOCAL: local(stage("build", "developer", "Build it."))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: has no stage code_review, which {SOURCE} shares"])

    def test_a_ready_prompt_must_be_named(self):
        tree = {**good(), LOCAL: local(stage("build", "developer", "Build it."), stage("code_review", "reviewer", "Review it."))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: stage code_review: names no prompt; {SOURCE} gives reviewer/review-code"])

    def test_a_prompt_not_ready_may_wait_but_never_differs(self):
        # developer/implement-tdd cannot be sent as a step's method yet: the stage may leave it out (as above) ...
        self.assertEqual(st.problems(good()), [])
        # ... but never names another one.
        tree = {**good(), LOCAL: local(stage("build", "developer", "Build it.", REVIEW),
                                       stage("code_review", "reviewer", "Review it.", REVIEW))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: stage build: names a prompt other than the one {SOURCE} gives"])
        # Once it is ready, it must be named.
        tree = {**good(), "prompts/developer/implement-tdd.md": READY}
        self.assertEqual(st.problems(tree), [f"{BRAIN}: stage build: names no prompt; {SOURCE} gives developer/implement-tdd",
                                             f"{LOCAL}: stage build: names no prompt; {SOURCE} gives developer/implement-tdd"])

    def test_a_brain_spec_written_as_a_string_counts(self):
        spec = {"stages": [stage("build", "developer", "Build it."), stage("code_review", "reviewer", "Review it.", REVIEW)]}
        tree = {**good(), BRAIN: json.dumps({"customProperties": {"tamma:catalogSpec": json.dumps(spec)}}).encode()}
        self.assertEqual(st.problems(tree), [])

    def test_a_malformed_source_fails_without_its_text(self):
        for bad in (b"{", b"[]", source(targets=("elsewhere/x.json",)),
                    source(build={"role": "developer", "brief": ""}),
                    source(build={"role": "developer", "brief": "Build {it}."}),
                    source(build={"role": "developer", "prompt": {"role": "developer"}, "brief": "Build it."})):
            with self.subTest(bad=bad):
                found = st.problems({**good(), SOURCE: bad})
                self.assertTrue(found and all(p.startswith(SOURCE) for p in found), found)
                self.assertNotIn("Build", json.dumps(found))

    def test_only_steps_sources_are_read(self):
        self.assertEqual(st.sources({"steps/a-1.0.0.json": b"{}", "steps/sub/b.json": b"{}", "brain/x/1.0.0.json": b"{}"}),
                         ["steps/a-1.0.0.json"])


class TheRepository(unittest.TestCase):
    def test_this_trees_sources_pass(self):
        from layout import work_tree
        self.assertEqual(st.problems(work_tree(ROOT)), [])


if __name__ == "__main__":
    unittest.main()
