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

    def test_every_file_under_steps_is_read(self):
        self.assertEqual(st.sources({"steps/a-1.0.0.json": b"{}", "steps/sub/b.json": b"{}", "brain/x/1.0.0.json": b"{}"}),
                         ["steps/a-1.0.0.json", "steps/sub/b.json"])


class Review1(unittest.TestCase):
    """What the first review of the check found: ways a source or a target could share nothing and still pass."""

    def test_a_target_whose_stages_cannot_be_read_fails(self):
        for doc in (json.dumps({"customProperties": {}}).encode(), json.dumps({"id": "x"}).encode(),
                    json.dumps({"customProperties": {"tamma:catalogSpec": {}}}).encode()):
            with self.subTest(doc=doc):
                tree = {**good(), BRAIN: doc}
                self.assertIn(f"{BRAIN}: has no stages {SOURCE} can be checked against", st.problems(tree))
        # A second Brain spec with no stages fails too: each spec tamma may run has the steps.
        spec = json.dumps({"stages": json.loads(good()[BRAIN])["customProperties"]["tamma:catalogSpec"]["stages"]})
        two = {"customProperties": {"tamma:catalogSpec": spec}, "root": {"type": "Tamma.BrainCell.InitCatalogFlow",
                                                                          "specJson": {"expression": {"type": "Literal", "value": "{}"}}}}
        self.assertIn(f"{BRAIN}: has no stages {SOURCE} can be checked against", st.problems({**good(), BRAIN: json.dumps(two).encode()}))

    def test_a_string_spec_is_read_and_checked(self):
        spec = {"stages": [stage("build", "tester", "Build it."), stage("code_review", "reviewer", "Review it.", REVIEW)]}
        tree = {**good(), BRAIN: json.dumps({"customProperties": {"tamma:catalogSpec": json.dumps(spec)}}).encode()}
        self.assertEqual(st.problems(tree), [f"{BRAIN}: stage build: its role is not the one {SOURCE} gives"])

    def test_every_step_names_a_prompt_that_can_exist(self):
        for step in ({"role": "developer", "brief": "Build it."},
                     {"role": "developer", "prompt": None, "brief": "Build it."},
                     {"role": "developer", "prompt": {"role": "reviewer", "action": "review_code"}, "brief": "Build it."},
                     {"role": "developer", "prompt": {"role": "Reviewer", "action": "review-code"}, "brief": "Build it."}):
            with self.subTest(step=step):
                self.assertEqual(st.problems({**good(), SOURCE: source(build=step)}),
                                 [f"{SOURCE}: step build: prompt is (role, action), named as prompts/ names them"])

    def test_a_step_id_is_a_stage_id(self):
        found = st.problems({**good(), SOURCE: source(**{"secret\nbrief": {"role": "developer", "prompt": TDD, "brief": "B."}})})
        self.assertEqual(found, [f"{SOURCE}: step 1: its id is not a stage id"])

    def test_every_file_in_steps_is_a_source(self):
        found = st.problems({**good(), "steps/shared_steps.json": b"{", "steps/notes.md": b"x"})
        self.assertIn("steps/shared_steps.json: not valid JSON", found)
        self.assertIn("steps/notes.md: only steps/<name>.json belongs in steps/ (a name of a-z, 0-9, ., _ and -)", found)

    def test_a_malformed_or_repeated_stage_id_in_a_target(self):
        tree = {**good(), LOCAL: local({"stage_id": []}, stage("build", "developer", "Build it."),
                                       stage("build", "tester", "Build it."), stage("code_review", "reviewer", "Review it.", REVIEW))}
        self.assertEqual(st.problems(tree), [f"{LOCAL}: stage build comes more than once"])

    def test_a_source_shares_steps_between_two_or_more_targets(self):
        for doc in (source(targets=(BRAIN, BRAIN)), source(targets=(BRAIN,)), source(targets=()),
                    json.dumps({"targets": [BRAIN, LOCAL], "steps": {}}).encode()):
            with self.subTest(doc=doc):
                found = st.problems({**good(), SOURCE: doc})
                self.assertTrue(found and all(p.startswith(SOURCE) for p in found), found)


class TheRepository(unittest.TestCase):
    def test_this_trees_sources_pass(self):
        from layout import work_tree
        self.assertEqual(st.problems(work_tree(ROOT)), [])


if __name__ == "__main__":
    unittest.main()
