import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import prompts as pr  # noqa: E402
from layout import work_tree  # noqa: E402


def prompt(body="Do the task.\n", **front) -> bytes:
    front = {"version": 1, **front}
    lines = [f"{k}: {v}" for k, v in front.items() if v is not None]
    return ("---\n" + "\n".join(lines) + "\n---\n" + body).encode()


SYSTEM = prompt("You are the security engineer.\n")
GOOD = {
    "prompts/security/_system.md": SYSTEM,
    "prompts/security/threat-model.md": prompt("Model it.\n\n[plan]\n{{planJson}}\n[/plan]\n", variables="planJson",
                                               enableTools="false", maxTokens=8192),
    "prompts/product_owner/_system.md": SYSTEM,
    "prompts/product_owner/write-story.md": prompt("Write the story in the {{role}} voice. Follow {{conventions}}.\n",
                                                   variables="role, conventions"),
}


def shared_flow(id="team.review", v="1.0.0", prompt_ref=None):
    stage = {"kind": "agent", "stage_id": "s"}
    if prompt_ref is not None:
        stage["prompt"] = prompt_ref
    return json.dumps({"id": id, "version": v, "requires": {"engine": ">=1"}, "stages": [stage]}).encode()


def brain_flow(id="alpha", v="1.0.0", prompt_ref=None, as_string=False):
    stage = {"stage_id": "s", "kind": "work"}
    if prompt_ref is not None:
        stage["prompt"] = prompt_ref
    spec = {"stages": [stage]}
    return json.dumps({"definitionId": id, "customProperties": {
        "tamma:flowVersion": v, "tamma:catalogSpec": json.dumps(spec) if as_string else spec}}).encode()


def lite_pack(id="pack", v="1.0.0", prompt_ref=None):
    stage = {"stage_id": "s", "kind": "work", "template": "x"}
    if prompt_ref is not None:
        stage["prompt"] = prompt_ref
    return json.dumps({"pack_id": id, "version": v, "workflows": [{"workflow_id": "w", "stages": [stage]}]}).encode()


REF = {"role": "product_owner", "action": "write-story"}


class Files(unittest.TestCase):
    def found(self, head, base=None, active=frozenset()):
        return pr.problems(base or {}, head, active)

    def bad(self, head, text, base=None, active=frozenset()):
        got = self.found(head, base, active)
        self.assertTrue(any(text in p for p in got), got)
        return got

    def test_good(self):
        self.assertEqual(self.found(GOOD), [])

    def test_names(self):
        for path in ("prompts/Security/x.md", "prompts/security-team/x.md", "prompts/security/threat_model.md",
                     "prompts/security/Threat-model.md", "prompts/security/x.txt", "prompts/security/a/b.md",
                     "prompts/x.md", "prompts/security/-x.md", "prompts/security/x-.md", "prompts/_security/x.md",
                     "prompts/security/_other.md", "prompts/security/x1.md"):
            self.bad({**GOOD, path: prompt()}, "belong in prompts/", )
        self.assertEqual(self.found({**GOOD, "prompts/senior_developer/_system.md": SYSTEM,
                                     "prompts/senior_developer/plan-fix-now.md": prompt()}), [])

    def test_every_role_has_its_system_text(self):
        head = {k: v for k, v in GOOD.items() if k != "prompts/security/_system.md"}
        self.bad(head, "prompts/security has no _system.md")

    def test_front_matter(self):
        for data, why in ((b"no front matter\n", "front matter"),
                          (b"---\nversion: 1\nbody without an end\n", "front matter"),
                          (prompt(color="red"), "unknown front matter key color"),
                          (b"---\nversion: 1\nversion: 2\n---\nx\n", "twice"),
                          (prompt(version=None, maxTokens=10), "needs a version"),
                          (prompt(version="1.0"), "version"),
                          (prompt(version=0), "version"),
                          (prompt(maxTokens="lots"), "maxTokens"),
                          (prompt(enableTools="yes"), "enableTools"),
                          (prompt(variables="a b"), "variables"),
                          (prompt("{{a}}\n", variables="a, a"), "variables"),
                          (b"---\nnot a key line\n---\nx\n", "key: value"),
                          (prompt().replace(b"\n", b"\r\n"), "LF"),
                          (b"---\nversion: 1\n---\n\xff\n", "UTF-8")):
            with self.subTest(why=why):
                self.bad({**GOOD, "prompts/security/x.md": data}, why)
        front, body = pr.parse(prompt("B {{a}} {{b}}\n", variables="a,b", enableTools="true", maxTokens=16384))
        self.assertEqual(front, {"version": 1, "variables": ["a", "b"], "enableTools": True, "maxTokens": 16384})
        self.assertEqual(body, "B {{a}} {{b}}\n")
        self.assertEqual(pr.parse(prompt(variables=""))[0]["variables"], [])

    def test_variables_listed_and_used_agree(self):
        self.bad({**GOOD, "prompts/security/x.md": prompt("{{a}} {{b}}\n", variables="a")}, "uses {{b}}, which variables does not list")
        self.bad({**GOOD, "prompts/security/x.md": prompt("{{a}}\n", variables="a, b")}, "lists b, which it never uses")
        self.bad({**GOOD, "prompts/security/x.md": prompt("{{ a.b }}\n", variables="a")}, "placeholder")
        self.assertEqual(self.found({**GOOD, "prompts/security/x.md": prompt("{{a}} and {{a}}\n", variables="a")}), [])

    def test_size(self):
        big = prompt("x" * pr.MAX_PROMPT)
        self.bad({**GOOD, "prompts/security/x.md": big}, "over 65536 bytes")
        fits = prompt("")
        fits = prompt("x" * (pr.MAX_PROMPT - len(fits)))
        self.assertEqual(len(fits), pr.MAX_PROMPT)
        self.assertEqual(self.found({**GOOD, "prompts/security/x.md": fits}), [])

    def test_no_secrets_or_machine_paths(self):
        for text, what in (("AKIA" + "ABCDEFGHIJKLMNOP", "an AWS access key"),
                           ("ghp_" + "a" * 36, "a GitHub token"),
                           ("github_pat_" + "a" * 30, "a GitHub token"),
                           ("xoxb-" + "1" * 12, "a Slack token"),
                           ("-----BEGIN OPENSSH " + "PRIVATE KEY-----", "a private key"),
                           ("sk-" + "ant-" + "a" * 30, "an API key"),
                           ("AIza" + "a" * 35, "a Google API key"),
                           ("see /Users/someone/code", "an absolute machine path"),
                           ("see /home/someone/code", "an absolute machine path"),
                           ("see C:\\Users\\someone\\code", "an absolute machine path"),
                           ("see /private/tmp/x", "an absolute machine path"),
                           ("see /var/folders/ab/x", "an absolute machine path")):
            with self.subTest(what=what):
                got = self.bad({**GOOD, "prompts/security/x.md": prompt(f"Read {text}.\n")}, what)
                self.assertFalse(any(text in p for p in got), "a finding never repeats what it found")
        for fine in ("a task-based section", "the path src/home/x", "/usr/bin/env", "ask-me-anything"):
            self.assertEqual(self.found({**GOOD, "prompts/security/x.md": prompt(f"{fine}\n")}), [], fine)

    def test_findings_name_no_text_of_the_file(self):
        got = self.found({**GOOD, "prompts/security/x.md": prompt("secret-words {{zz}}\n", color="secret-value")})
        self.assertTrue(got)
        self.assertFalse(any("secret" in p for p in got), got)

    def test_not_a_prompt_file_at_all(self):
        self.bad({**GOOD, "prompts/README.md": b"x"}, "belong in prompts/")


class MethodPart(unittest.TestCase):
    def test_a_file_without_the_line_is_all_method(self):
        self.assertEqual(pr.method_part("a\nb\n"), "a\nb\n")
        self.assertEqual(pr.method_part(f"a\n{pr.STANDALONE}\n[x]\n{{{{x}}}}\n[/x]\n"), "a\n")
        self.assertEqual(pr.method_part(f"a\n{pr.STANDALONE} too\n"), f"a\n{pr.STANDALONE} too\n", "only the exact line")

    def test_what_the_method_part_may_hold(self):
        self.assertEqual(pr.method_problems("Act as {{role}}; follow {{conventions}}.\n"), [])
        self.assertEqual(pr.method_problems(f"Do it.\n{pr.STANDALONE}\n[plan]\n{{{{planJson}}}}\n[/plan]\n"
                                            "Reply with one JSON object of this shape:\n```json\n{}\n```\n"), [])
        for body, why in (("Use {{planJson}}.\n", "{{planJson}}"),
                          ("[plan]\nx\n[/plan]\n", "input block"),
                          ("Reply with one JSON object of this shape:\n", "reply format"),
                          ("Reply in plain text addressed to the developer.\n", "reply format"),
                          ("Field rules:\n- x\n", "reply format"),
                          ("```json\n{}\n```\n", "reply format"),
                          ("## Output format\n", "reply format")):
            with self.subTest(why=why):
                got = pr.method_problems(body)
                self.assertTrue(any(why in p for p in got), got)
        # A block named in running text, and a system text's pointer to the task's own format, are not.
        self.assertEqual(pr.method_problems("A block opens with a line such as [work_item] and closes with [/work_item].\n"
                                            "Reply with exactly the output the task specifies. When the task asks for JSON, ...\n"), [])

    def test_the_line_comes_at_most_once(self):
        got = pr.problems({}, {**GOOD, "prompts/security/x.md": prompt(f"a\n{pr.STANDALONE}\nb\n{pr.STANDALONE}\n")})
        self.assertTrue(any("more than once" in p for p in got), got)


class Stages(unittest.TestCase):
    def test_where_a_stage_names_a_prompt(self):
        for tier, doc in (("shared", shared_flow(prompt_ref=REF)), ("local", shared_flow(prompt_ref=REF)),
                          ("brain", brain_flow(prompt_ref=REF)), ("brain", brain_flow(prompt_ref=REF, as_string=True)),
                          ("lite", lite_pack(prompt_ref=REF))):
            self.assertEqual(pr.stage_prompts(tier, json.loads(doc)), [("product_owner", "write-story")], tier)
        self.assertEqual(pr.stage_prompts("shared", json.loads(shared_flow())), [])
        for wrong in ({"role": "x"}, {"role": "x", "action": 1}, "x/y", {"role": "x", "action": "_system"},
                      {"role": "x", "action": "y", "extra": 1}):
            self.assertEqual(pr.stage_prompts("shared", json.loads(shared_flow(prompt_ref=wrong))), [None], wrong)

    def test_a_new_version_names_only_prompts_that_exist_and_whose_method_passes(self):
        good = {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        self.assertEqual(pr.problems({}, good), [])
        got = pr.problems({}, {**GOOD, "brain/alpha/1.0.0.json": brain_flow(prompt_ref={"role": "security", "action": "nope"})})
        self.assertTrue(any("security/nope" in p and "no such prompt" in p for p in got), got)
        got = pr.problems({}, {**GOOD, "lite/pack/1.0.0.json": lite_pack(prompt_ref={"role": "security", "action": "threat-model"})})
        self.assertTrue(any("method part" in p for p in got), got)
        got = pr.problems({}, {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref="x")})
        self.assertTrue(any("prompt is {\"role\", \"action\"}" in p for p in got), got)

    def test_a_prompt_an_active_version_names_cannot_go(self):
        base = {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        gone = {k: v for k, v in base.items() if k != "prompts/product_owner/write-story.md"}
        renamed = {**gone, "prompts/product_owner/write-a-story.md": base["prompts/product_owner/write-story.md"]}
        for head in (gone, renamed):
            got = pr.problems(base, head, {"shared/team.review/1.0.0.json"})
            self.assertTrue(any("cannot be removed or renamed" in p for p in got), got)
        # Not named by an active version: it may go.
        self.assertEqual(pr.problems(base, gone, set()), [])
        # Nor may an edit make its method part fail.
        broken = {**base, "prompts/product_owner/write-story.md": prompt("{{x}}\n", variables="x")}
        got = pr.problems(base, broken, {"shared/team.review/1.0.0.json"})
        self.assertTrue(any("method part" in p for p in got), got)

    def test_missing_lists_what_active_flows_name_and_the_index_lacks(self):
        tree = {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        flows = {"team.review": {"source": "shared", "active": "1.0.0"}}
        index, _ = pr.build(tree)
        self.assertEqual(pr.missing(tree, flows, index), [])
        index.pop("product_owner/write-story")
        self.assertEqual(pr.missing(tree, flows, index), ["team.review@1.0.0 names prompt product_owner/write-story"])


class Index(unittest.TestCase):
    def test_entries_and_objects(self):
        index, objects = pr.build({**GOOD, "README.md": b"x"})
        data = GOOD["prompts/security/threat-model.md"]
        sha = pr.sha256(data)
        self.assertEqual(index["security/threat-model"], {"path": f"prompts/security/threat-model/{sha}.md", "sha256": sha,
                                                          "size": len(data), "version": 1, "variables": ["planJson"]})
        self.assertNotIn("variables", index["security/_system"])
        self.assertEqual(index["security/_system"]["path"], f"prompts/security/_system/{pr.sha256(SYSTEM)}.md")
        self.assertEqual(objects[index["security/threat-model"]["path"]], data, "the bytes are the file, front matter and all")
        self.assertEqual(sorted(index), ["product_owner/_system", "product_owner/write-story", "security/_system", "security/threat-model"])
        # Two roles with the same system text share nothing but bytes: each has its own path.
        self.assertEqual(len(objects), 4)

    def test_an_invalid_prompt_builds_no_index(self):
        with self.assertRaises(pr.Invalid):
            pr.build({**GOOD, "prompts/security/x.md": b"nope"})


class ThisRepository(unittest.TestCase):
    def test_the_prompts_here_pass(self):
        tree = work_tree(ROOT)
        self.assertEqual(pr.problems(tree, tree), [])
        self.assertTrue(any(pr.PROMPT_PATH.fullmatch(p) for p in tree))


if __name__ == "__main__":
    unittest.main()
