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
    def found(self, head, base=None):
        return pr.problems(base or {}, head)

    def bad(self, head, text, base=None):
        got = self.found(head, base)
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

    def test_required_is_a_part_of_the_variables_the_prompt_uses(self):
        # tamma's PublishedPrompt.Read (b16ef562c, PublishedPrompt.cs:47-62) drops a prompt whose `required` is empty or
        # names a variable `variables` lacks, and the server stops a step that leaves a required one blank
        # (PromptStoreService.cs:763-770). So a required name is listed, used, and named once.
        x = "prompts/security/x.md"
        self.assertEqual(self.found({**GOOD, x: prompt("{{a}} {{b}}\n", variables="a, b", required="a")}), [])
        self.assertEqual(pr.parse(prompt("{{a}} {{b}}\n", variables="a, b", required="b, a"))[0]["required"], ["b", "a"])
        self.assertNotIn("required", pr.parse(prompt("{{a}}\n", variables="a"))[0])
        self.bad({**GOOD, x: prompt("{{a}}\n", variables="a", required="b")}, "required lists b, which variables does not list")
        self.bad({**GOOD, x: prompt("{{a}}\n", variables="a, b", required="b")}, "required lists b, which it never uses")
        self.bad({**GOOD, x: prompt("{{a}}\n", variables="a", required="")}, "required names no variable")
        self.bad({**GOOD, x: prompt("{{a}}\n", variables="a", required="a, a")}, "required is a comma-separated list")
        self.bad({**GOOD, x: prompt("{{a}}\n", variables="a", required="a b")}, "required is a comma-separated list")
        # A role's _system text declares no variables, so it requires none.
        self.bad({**GOOD, "prompts/security/_system.md": prompt("You are it.\n", required="a")},
                 "required lists a, which variables does not list")

    def test_a_tamma_that_does_not_read_required_refuses_it(self):
        # Before tamma #827, PublishedPrompt.Read drops a prompt with a front matter key it does not know.
        old = 'var valid = key switch\n{\n    "version" => IsCount(value, out version),\n    _ => false,\n};'
        new = old.replace("    _ => false,", '    "required" => (required = Names(value)).Length > 0,\n    _ => false,')
        tree = {**GOOD, "prompts/security/x.md": prompt("{{a}}\n", variables="a", required="a")}
        self.assertEqual(pr.reader_problems(tree, old),
                         ["prompts/security/x.md: lists required, which this tamma does not read: it would drop the prompt"])
        self.assertEqual(pr.reader_problems(tree, new), [])
        self.assertEqual(pr.reader_problems(tree, None), [], "a tamma without the file reads no prompts from the store")
        self.assertEqual(pr.reader_problems(GOOD, old), [], "nothing lists required")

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
                           ("see /var/folders/ab/x", "an absolute machine path"),
                           ("see /tmp/build-cache/x", "an absolute machine path"),
                           ("see /Users/someone", "an absolute machine path"),
                           ("see C:/Users/someone/x", "an absolute machine path"),
                           ("see D:\\work\\repo", "an absolute machine path"),
                           ("password=" + "hunter2hunter2xx", "a credential"),
                           ("secret: " + "Zq8v1LmN0pRt5sWx", "a credential"),
                           ("api_key = '" + "abcd1234efgh5678" + "'", "a credential"),
                           ("token: " + "0123456789abcdef0123", "a credential"),
                           ("DB_PASSWORD=" + "S3cr3tPassw0rd!!", "a credential")):
            with self.subTest(what=what):
                got = self.bad({**GOOD, "prompts/security/x.md": prompt(f"Read {text}.\n")}, what)
                self.assertFalse(any(text in p for p in got), "a finding never repeats what it found")
        for fine in ("a task-based section", "the path src/home/x", "/usr/bin/env", "ask-me-anything", "sk-learn",
                     "use sk-based keys", "/home/user/project", "/Users/you/code", "C:\\Users\\username\\x",
                     "https://example.com/x", "password=secret@example.com", "token: <your token here>",
                     "api_key = ${API_KEY}", "secret: %SECRET_VALUE_1%", "password: changeme", "token: ****************",
                     "the token: a short-lived credential", "a token: see the docs", "ratio 3:1 and http://x/y", "tmp/x"):
            self.assertEqual(self.found({**GOOD, "prompts/security/x.md": prompt(f"{fine}\n")}), [], fine)

    def test_a_placeholder_is_no_credential(self):
        self.assertEqual(pr.scan("secret: {{secretName}} and token: {{apiToken1234}}"), [])
        self.assertEqual(pr.scan("token: abc123def456ghi"), ["a credential"])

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
                          ("## Output format\n", "reply format"),
                          ("Return only JSON, nothing else.\n", "reply format"),
                          ("Then return only the JSON object.\n", "reply format"),
                          ("  Reply with a table.\n", "reply format"),
                          ("\tRespond with yes or no.\n", "reply format"),
                          ("Output the list, one item a line.\n", "reply format"),
                          ("  Output: a list\n", "reply format"),
                          ("Write the report in this format:\n", "reply format"),
                          ("Give one object of this shape:\n", "reply format"),
                          ("  ```json\n  {}\n  ```\n", "reply format"),
                          ("Keep your final `document` summary compact (~1 KiB).\n", "reply format"),
                          ("Reply with exactly the output the task specifies.\n", "reply format")):
            with self.subTest(why=why):
                got = pr.method_problems(body)
                self.assertTrue(any(why in p for p in got), got)
        # A block named in running text, and a system text's pointer to the task's own format, are not.
        system = ("A block opens with a line such as [work_item] and closes with [/work_item].\n"
                  "Reply with exactly the output the task specifies. When the task asks for a JSON reply, the whole reply is "
                  "that one JSON value.\n")
        self.assertEqual(pr.method_problems(system, system=True), [])
        # The exception is for a system text, and for that sentence alone.
        self.assertTrue(pr.method_problems(system))
        self.assertTrue(pr.method_problems("Reply with exactly the output the task specifies, as JSON.\n", system=True))
        self.assertTrue(pr.method_problems("Reply with exactly the output the task specifies.\nReply with JSON.\n", system=True))

    def test_the_copied_texts(self):
        tree = work_tree(ROOT)
        files = {p: d for p, d in tree.items() if pr.PROMPT_PATH.fullmatch(p)}
        passing = sorted(p for p, d in files.items() if pr.method_passes(p, d))
        split = ["prompts/dba/dry-run-database-change.md", "prompts/orchestrator/settle-review.md",
                 "prompts/researcher/investigate-code.md", "prompts/reviewer/review-tests.md",
                 "prompts/sre/verify-service-health.md", "prompts/support/intake-report.md",
                 "prompts/orchestrator/decide-acceptance.md", "prompts/orchestrator/summarize-conversation.md",
                 "prompts/orchestrator/decide-escalation.md", "prompts/tester/quarantine-test.md",
                 "prompts/devops/implement-hosting.md"]
        # The actions of the CI/CD and infrastructure flows, method part only.
        infrastructure_flows = ["prompts/developer/scope-onboarding.md", "prompts/devops/build-and-scan-image.md",
                                "prompts/devops/edit-ci-config.md", "prompts/devops/inventory-ci.md",
                                "prompts/devops/measure-ci-baseline.md", "prompts/devops/plan-pipeline-change.md",
                                "prompts/devops/scope-infrastructure-work.md", "prompts/devops/write-build-file.md",
                                "prompts/tech_writer/prepare-issue-filing.md", "prompts/tester/check-run-against-request.md",
                                "prompts/tester/verify-image.md", "prompts/devops/back-up-state.md",
                                "prompts/devops/check-deploy-window.md", "prompts/devops/design-infrastructure-change.md",
                                "prompts/devops/find-preview.md", "prompts/devops/read-infrastructure-state.md",
                                "prompts/devops/verify-infrastructure-plan.md", "prompts/devops/write-infrastructure-code.md",
                                "prompts/tech_writer/write-preview-comment.md"]
        # The actions of the pull request, docs and repository flows, method part only.
        repository_flows = ["prompts/architect/find-related-adrs.md", "prompts/architect/locate-diagram.md",
                            "prompts/developer/abandon-sync.md", "prompts/developer/draft-review-replies.md",
                            "prompts/developer/render-diagram.md", "prompts/developer/sync-branch.md",
                            "prompts/devops/pin-checkout.md", "prompts/devops/remove-worktrees.md",
                            "prompts/researcher/set-scan-window.md", "prompts/reviewer/check-approved-change.md",
                            "prompts/reviewer/check-change-scope.md", "prompts/reviewer/compose-pr-review.md",
                            "prompts/reviewer/verify-merge.md", "prompts/tech_writer/mark-adr-accepted.md",
                            "prompts/tech_writer/prepare-drift-filing.md", "prompts/tech_writer/scope-docs.md",
                            "prompts/tester/verify-docs-build.md"]
        # The actions of the release and delivery flows, method part only.
        release_flows = ["prompts/developer/answer-review.md", "prompts/developer/check-backport-target.md",
                         "prompts/developer/fix-delivered-change.md", "prompts/developer/fix-failing-checks.md",
                         "prompts/devops/locate-secret-consumers.md", "prompts/devops/plan-procedure-run.md",
                         "prompts/devops/run-approved-procedure.md", "prompts/devops/survey-toolchain.md",
                         "prompts/reviewer/review-change-against-plan.md",
                         "prompts/security/audit-dependency-advisories.md", "prompts/sre/find-last-good-release.md",
                         "prompts/sre/recheck-live-state.md", "prompts/tester/verify-on-base-branch.md",
                         "prompts/tester/describe-change.md", "prompts/tester/confirm-landed.md",
                         "prompts/tester/check-pull-request.md",
                         "prompts/devops/confirm-release-target.md", "prompts/tester/verify-release-published.md"]
        must = [p for p in files if p.endswith("/_system.md")] + split + infrastructure_flows + repository_flows + release_flows
        self.assertEqual([p for p in must if p not in passing], [])
        self.assertNotIn("prompts/developer/implement-tdd.md", passing, "its final summary is a reply format")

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

    def test_the_role_system_text_has_to_pass_too(self):
        # Engines send <role>/_system before the action: both are the step's method.
        head = {**GOOD, "prompts/product_owner/_system.md": prompt("Reply with one JSON object of this shape:\n"),
                "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        got = pr.problems({}, head)
        self.assertTrue(any("product_owner/_system" in p and "method part" in p for p in got), got)

    def test_a_prompt_any_published_version_names_cannot_go(self):
        # Not only the active one: choose() can fall back to any listed version.
        base = {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF),
                "shared/team.review/1.1.0.json": shared_flow(v="1.1.0")}
        gone = {k: v for k, v in base.items() if k != "prompts/product_owner/write-story.md"}
        renamed = {**gone, "prompts/product_owner/write-a-story.md": base["prompts/product_owner/write-story.md"]}
        for head in (gone, renamed):
            got = pr.problems(base, head)
            self.assertTrue(any("team.review/1.0.0" in p and "cannot be removed or renamed" in p for p in got), got)
        no_system = {k: v for k, v in base.items() if k != "prompts/product_owner/_system.md"}
        got = pr.problems(base, no_system)
        self.assertTrue(any("product_owner/_system" in p and "cannot be removed" in p for p in got), got)
        # Named by no flow version: it may go.
        unnamed = {k: v for k, v in base.items() if k != "prompts/security/threat-model.md"}
        self.assertEqual(pr.problems(base, unnamed), [])
        # Nor may an edit make its method part fail.
        broken = {**base, "prompts/product_owner/write-story.md": prompt("{{x}}\n", variables="x")}
        got = pr.problems(base, broken)
        self.assertTrue(any("method part" in p for p in got), got)

    def test_missing_lists_what_active_flows_name_and_the_index_lacks(self):
        tree = {**GOOD, "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        flows = {"team.review": {"source": "shared", "active": "1.0.0"}}
        index, _ = pr.build(tree)
        self.assertEqual(pr.missing(tree, flows, index), [])
        system = index.pop("product_owner/_system")
        self.assertEqual(pr.missing(tree, flows, index), ["team.review@1.0.0 names prompt product_owner/_system"])
        index["product_owner/_system"] = system
        index.pop("product_owner/write-story")
        self.assertEqual(pr.missing(tree, flows, index), ["team.review@1.0.0 names prompt product_owner/write-story"])


def cell_flow(id="alpha", v="1.0.0", stages=None, flows=None, rounds=None, pools=None):
    """A Brain version whose catalog spec stages are `stages` (default: one work stage naming REF)."""
    spec = {"stages": stages if stages is not None else [{"stage_id": "s", "kind": "work", "title": "Write", "brief": "Do it.",
                                                         "prompt": REF}]}
    if rounds is not None:
        spec["max_revise_rounds"] = rounds
    doc = {"definitionId": id, "requires": {"engine": ">=13", **({"flows": flows} if flows else {})},
           "customProperties": {"tamma:flowVersion": v, "tamma:catalogSpec": spec, **({"tamma:pools": pools} if pools else {})}}
    return json.dumps(doc).encode()


def body_bytes(n: int) -> bytes:
    """A prompt file whose body, as the cell sends it, is exactly n bytes."""
    return prompt("x" * n + "\n")


class CellRefuses(unittest.TestCase):
    """What tamma's cell (69db5bf, BrainPrompts.cs) would refuse, refused here first."""

    def tree(self, **more):
        return {**GOOD, "brain/alpha/1.0.0.json": cell_flow(), **more}

    def found(self, tree, index=None, objects=None):
        built = pr.build(tree)
        return pr.cell_problems(tree, built[0] if index is None else index, built[1] if objects is None else objects)

    def test_the_built_index_passes(self):
        self.assertEqual(self.found(self.tree()), [])
        self.assertEqual(pr.cell_problems(work_tree(ROOT), *pr.build(work_tree(ROOT))), [])

    def test_what_the_cell_sends_of_a_file(self):
        self.assertEqual(pr.body_of(prompt("  Do it.\n\n")), "Do it.")
        self.assertEqual(pr.body_of(prompt(f"Do it.\n{pr.STANDALONE}\n[x]\n{{{{x}}}}\n[/x]\n", variables="x")), "Do it.")
        self.assertEqual(pr.body_of(prompt("Do it.\n").replace(b"\n", b"\r\n")), "Do it.")
        for none in (b"", b"no front matter\n", b"---\nversion: 1\n", b"---\nversion: 1\n---", prompt("  \n"),
                     prompt(f"{pr.STANDALONE}\nall standalone\n")):
            self.assertIsNone(pr.body_of(none), none)

    def bad_entry(self, change, why, objects=None):
        tree = self.tree()
        index, built = pr.build(tree)
        index = json.loads(json.dumps(index))
        change(index["product_owner/write-story"])
        got = self.found(tree, index, objects if objects is not None else built)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith("prompt product_owner/write-story: "), got)
        self.assertIn(why, got[0])
        self.assertIn("alpha@1.0.0", got[0], "it names the flow that would become unavailable")
        return got[0]

    def test_an_index_entry_the_cell_would_not_read(self):
        data = GOOD["prompts/product_owner/write-story.md"]
        sha = pr.sha256(data)
        self.bad_entry(lambda e: e.update(path=f"prompts/product_owner/other/{sha}.md"), "prompts/<role>/<action>/<sha256>.md")
        self.bad_entry(lambda e: e.update(path=f"prompts/product_owner/write-story/{sha}.txt"), "prompts/<role>/<action>/<sha256>.md")
        self.bad_entry(lambda e: e.update(path=f"x/prompts/product_owner/write-story/{sha}.md"), "prompts/<role>/<action>/<sha256>.md")
        upper = sha.upper()
        self.bad_entry(lambda e: e.update(sha256=upper, path=f"prompts/product_owner/write-story/{upper}.md"), "lowercase")
        other = pr.sha256(b"other")
        self.bad_entry(lambda e: e.update(sha256=other, path=f"prompts/product_owner/write-story/{other}.md"), "digest",
                       {**pr.build(self.tree())[1], f"prompts/product_owner/write-story/{other}.md": data})
        self.bad_entry(lambda e: e.update(size=len(data) + 1), "size")
        self.bad_entry(lambda e: e.update(size="12"), "size")

    def test_the_object_itself(self):
        def with_object(data):
            sha = pr.sha256(data)
            path = f"prompts/product_owner/write-story/{sha}.md"
            tree = self.tree()
            index, objects = pr.build(tree)
            index["product_owner/write-story"] = {**index["product_owner/write-story"], "path": path, "sha256": sha, "size": len(data)}
            return pr.cell_problems(tree, index, {**objects, path: data})
        for data, why in ((b"", "1 byte to 65536"), (prompt("x" * pr.MAX_PROMPT), "1 byte to 65536"),
                          (b"version: 1\n---\nx\n", "first line is ---"), (b"\n---\nversion: 1\n---\nx\n", "first line is ---"),
                          (prompt("   \n"), "nothing to send")):
            with self.subTest(why=why):
                got = with_object(data)
                self.assertEqual(len(got), 1, got)
                self.assertIn(why, got[0])
                self.assertIn("alpha@1.0.0", got[0])
        tree = self.tree()
        index, objects = pr.build(tree)
        del objects[index["product_owner/write-story"]["path"]]
        self.assertIn("no object", pr.cell_problems(tree, index, objects)[0])

    def test_an_entry_no_flow_names_still_fails(self):
        tree = dict(GOOD)
        index, objects = pr.build(tree)
        index["security/threat-model"]["size"] += 1
        got = pr.cell_problems(tree, index, objects)
        self.assertEqual(len(got), 1, got)
        self.assertIn("prompt security/threat-model", got[0])
        self.assertIn("no flow names it", got[0])

    def test_a_flow_names_a_prompt_the_index_lacks(self):
        tree = self.tree()
        index, objects = pr.build(tree)
        del index["product_owner/_system"]
        got = pr.cell_problems(tree, index, objects)
        self.assertEqual(len(got), 1, got)
        self.assertIn("prompt product_owner/_system: not in the index", got[0])
        self.assertIn("alpha@1.0.0", got[0])

    def test_the_suffix(self):
        # tamma CatalogFlowPolicy.Prompts.cs:81 appends " (Revision round N.)", N at most MaxReviseRounds (10).
        self.assertEqual(pr.MAX_SUFFIX, len(" (Revision round 10.)".encode()), 21)
        # The products allow 128 KiB a step; this repository allows 127 KiB, to leave room for the gateway's watermark.
        self.assertEqual(pr.PRODUCT_MAX_STEP, 128 * 1024)
        self.assertEqual(pr.MAX_STEP, 127 * 1024)

    def stage(self, id, **more):
        return {"stage_id": id, "kind": "work", "title": "T", "brief": "B", **more}

    def test_the_longest_brief(self):
        spec = {"stages": [self.stage("a"), self.stage("b", on_revise_stage="b"), self.stage("c"),
                           {"stage_id": "g", "kind": "gate", "title": "G", "on_revise_stage": "a"},
                           self.stage("u", only_on_fail=True)]}
        lengths = [pr.longest_brief(spec, s) for s in spec["stages"]]
        # Before the first stage a revise goes back to, no round; from it on, rounds up to 3 (the default). A gate's
        # on_revise_stage does not count, and a gate's own brief never carries the round.
        self.assertEqual(lengths, [1, 1 + len(" (Revision round 3.)"), 1 + len(" (Revision round 3.)"), 1, 1 + len(" (Revision round 3.)")])
        for rounds, suffix in ((0, 0), (10, 21), (99, 21), (-4, 0), (9, 20)):
            self.assertEqual(pr.longest_brief({**spec, "max_revise_rounds": rounds}, spec["stages"][2]), 1 + suffix, rounds)
        # No revise at all: an undo stage gets no round either.
        plain = {"stages": [self.stage("a"), self.stage("u", only_on_fail=True)]}
        self.assertEqual([pr.longest_brief(plain, s) for s in plain["stages"]], [1, 1])
        # The title when the brief is blank or a fill; bytes, not characters.
        self.assertEqual(pr.longest_brief(plain, self.stage("x", brief="  ", title="Ünï")), len("Ünï".encode()))
        self.assertEqual(pr.longest_brief(plain, self.stage("x", brief={"fill": "{{a}}"}, title="Tt")), 2)
        self.assertEqual(pr.longest_brief(plain, {"stage_id": "x", "kind": "work", "title": "Tt"}), 2)

    def sized(self, system, action, brief, rounds=None, revise=False):
        stages = [{"stage_id": "s", "kind": "work", "title": "T", "brief": "b" * brief, "prompt": REF,
                   **({"on_revise_stage": "s"} if revise else {})}]
        return {**GOOD, "prompts/product_owner/_system.md": body_bytes(system),
                "prompts/product_owner/write-story.md": body_bytes(action),
                "brain/alpha/1.0.0.json": cell_flow(stages=stages, rounds=rounds)}

    def test_a_step_is_at_most_127_kib(self):
        half = pr.MAX_PROMPT - 1000
        fits = pr.MAX_STEP - 2 * half
        self.assertEqual(self.found(self.sized(half, half, fits)), [])
        got = self.found(self.sized(half, half, fits + 1))
        self.assertEqual(len(got), 1, got)
        self.assertIn("alpha@1.0.0 stage 1", got[0])
        self.assertIn(f"{pr.MAX_STEP + 1} bytes", got[0])
        self.assertIn("product_owner/_system", got[0])
        self.assertIn("product_owner/write-story", got[0])
        # With a revise round the brief is longer by the suffix.
        self.assertEqual(self.found(self.sized(half, half, fits - pr.MAX_SUFFIX, rounds=10, revise=True)), [])
        self.assertEqual(len(self.found(self.sized(half, half, fits - pr.MAX_SUFFIX + 1, rounds=10, revise=True))), 1)
        # The bytes counted are the ones sent: front matter and the standalone part are not.
        small = pr.MAX_PROMPT - 1000
        exact = pr.MAX_STEP - 2 * small
        standalone = {**self.sized(small, small, exact), "prompts/product_owner/write-story.md":
                      prompt("x" * small + f"\n{pr.STANDALONE}\n" + "y" * 100 + "\n")}
        self.assertEqual(self.found(standalone), [])
        self.assertEqual(len(self.found({**standalone, "brain/alpha/1.0.0.json": self.sized(small, small, exact + 1)["brain/alpha/1.0.0.json"]})), 1)

    def test_a_brief_over_64_kib(self):
        got = self.found(self.sized(10, 10, pr.MAX_PROMPT + 1))
        self.assertEqual(len(got), 1, got)
        self.assertIn("brief", got[0])
        self.assertEqual(self.found(self.sized(10, 10, pr.MAX_PROMPT)), [])

    def test_callers_through_sub_flows(self):
        # As tamma's BrainFlowSubflows.Check: a caller goes with the exact version its sub_flow pins (a bare x.y.z;
        # ^ and ~ pin nothing without the index's calls), and only through a stage that starts it.
        def calls(id, v, child, pin, **more):
            return cell_flow(id, v, stages=[{"stage_id": "s", "kind": "work", "title": "T",
                                             "sub_flow": {"workflow_id": child, "version": pin}}], **more)
        tree = {**self.sized(pr.MAX_PROMPT - 30, pr.MAX_PROMPT - 30, 100),
                "brain/alpha/2.0.0.json": cell_flow("alpha", "2.0.0", stages=[]),
                "brain/beta/1.0.0.json": calls("beta", "1.0.0", "alpha", "1.0.0"),
                "brain/gamma/2.0.0.json": calls("gamma", "2.0.0", "beta", "1.0.0"),
                "brain/pinned/1.0.0.json": calls("pinned", "1.0.0", "alpha", "2.0.0"),
                "brain/ranged/1.0.0.json": calls("ranged", "1.0.0", "alpha", "^1.0.0"),
                "brain/coded/1.0.0.json": cell_flow("coded", stages=[], flows={"alpha": "^1.0.0"}),
                "brain/delta/1.0.0.json": cell_flow("delta", stages=[])}
        got = self.found(tree)
        self.assertEqual(len(got), 1, got)
        self.assertIn("unavailable: alpha@1.0.0, and through sub-flow calls beta@1.0.0, gamma@2.0.0", got[0])
        for other in ("delta", "pinned", "ranged", "coded"):
            self.assertNotIn(other, got[0])
        # The deploy pins a range from subflows/lock.json into the index's calls, and the cell follows that pin.
        lock = json.dumps({"schema": "tamma.subflow-lock.v1", "calls": {"brain/ranged/1.0.0.json": {"alpha": "1.0.0"}}}).encode()
        got = self.found({**tree, "subflows/lock.json": lock})
        self.assertIn("and through sub-flow calls beta@1.0.0, gamma@2.0.0, ranged@1.0.0", got[0])

    def test_a_caller_goes_where_its_pinned_child_is_not_for_its_pool(self):
        # tamma#817: a cell sets aside the versions not for its pool before it checks sub-flow calls
        # (BrainFlowStoreReader.cs:153-157), so the caller is left out in that pool, and its own callers with it.
        def calls(id, child, pools):
            return cell_flow(id, stages=[{"stage_id": "s", "kind": "work", "title": "T",
                                          "sub_flow": {"workflow_id": child, "version": "1.0.0"}}], pools=pools)
        tree = {**self.tree(), "brain/kid/1.0.0.json": cell_flow("kid", pools=["saas"]),
                "brain/both/1.0.0.json": calls("both", "kid", ["desktop", "saas"]),
                "brain/top/1.0.0.json": calls("top", "both", ["desktop"]),
                "brain/low/1.0.0.json": calls("low", "both", ["saas"]),  # the saas cell keeps both, so low too
                "brain/same/1.0.0.json": calls("same", "kid", ["saas"])}
        got = self.found(tree)
        self.assertEqual(got, ["both@1.0.0 calls kid@1.0.0, which is not for the desktop pool; a desktop cell would leave out "
                               "both@1.0.0, and through sub-flow calls top@1.0.0"])
        self.assertEqual(self.found({**tree, "brain/kid/1.0.0.json": cell_flow("kid", pools=["desktop", "saas"])}), [])

    def test_only_brain_flows_are_held_to_the_cells_step_limit(self):
        tree = {**self.sized(pr.MAX_PROMPT - 30, pr.MAX_PROMPT - 30, 100), "shared/team.review/1.0.0.json": shared_flow(prompt_ref=REF)}
        del tree["brain/alpha/1.0.0.json"]
        self.assertEqual(self.found(tree), [])

    def test_findings_name_no_text(self):
        tree = self.sized(pr.MAX_PROMPT - 30, pr.MAX_PROMPT - 30, 100)
        got = self.found(tree)
        self.assertTrue(got)
        self.assertFalse(any("xxxx" in g or "bbbb" in g for g in got), got)

    def test_the_structure_check_runs_it(self):
        tree = self.sized(pr.MAX_PROMPT - 100, pr.MAX_PROMPT - 100, 300)
        got = pr.problems({}, tree)
        self.assertTrue(any("alpha@1.0.0 stage 1" in p and "over" in p for p in got), got)


def lite_stage(id="s", prompt_ref=REF, **more):
    st = {"stage_id": id, "kind": "work", "role": "developer", "title": "Build", "template": "Fix {{issue.title}}.",
          "acceptance_checks": ["Tests pass"], **more}
    if prompt_ref is not None:
        st["prompt"] = prompt_ref
    return st


def lite_flow(workflows=None, v="1.0.0"):
    workflows = workflows if workflows is not None else [{"workflow_id": "w", "stages": [lite_stage()]}]
    return json.dumps({"pack_id": "pack", "version": v, "workflows": workflows}).encode()


class LiteRefuses(unittest.TestCase):
    """What tamma-brain's Lite gateway (e4a2f4a, engine 6) would refuse, refused here first."""

    def tree(self, **more):
        return {**GOOD, "lite/pack/1.0.0.json": lite_flow(), **more}

    def found(self, tree, index=None, objects=None):
        built = pr.build(tree)
        return pr.cell_problems(tree, built[0] if index is None else index, built[1] if objects is None else objects)

    def test_the_built_index_passes(self):
        self.assertEqual(self.found(self.tree()), [])

    def test_what_lite_sends_of_a_file(self):
        # Front matter is optional; leading space and line ends are the author's; a byte order mark goes.
        self.assertEqual(pr.lite_text(b"Plain.\n\n  \n"), "Plain.")
        self.assertEqual(pr.lite_text(prompt("\n  Indented\n")), "\n  Indented")
        self.assertEqual(pr.lite_text(prompt("A\nB\n").replace(b"\n", b"\r\n")), "A\r\nB")
        self.assertEqual(pr.lite_text("\ufeff---\nversion: 1\n---\nBody".encode()), "Body")
        self.assertEqual(pr.lite_text(prompt(f"A\n{pr.STANDALONE}\nB\n")), "A")
        self.assertEqual(pr.lite_text(b"A\n---\nB\n---\n"), "A\n---\nB\n---")
        for none in (b"", b"  \n\t\n", prompt(""), prompt("\n  \n"), b"---\nversion: 1\nYou are x.\n", b"\xff\xfex",
                     prompt(f"{pr.STANDALONE}\nx\n")):
            self.assertIsNone(pr.lite_text(none), none)

    def test_the_least_step_text(self):
        # tamma-brain watermark.rs shortest_block_len, for the LINES and HEADING at e4a2f4a.
        self.assertEqual(pr.LITE_SHORTEST_BLOCK, 461)
        brief = ("# Work order: Build\n\nRole: Developer · Attempt 1\nIssue: x\n\nFix x.\n"
                 "\n## Acceptance checks\n\n- Tests pass\n")
        self.assertEqual(pr.lite_least_step(lite_stage()), len(brief.encode()) + 1 + 461)
        # Each variable as it renders for the shortest issue, on a first attempt with no prior step.
        every = ("{{issue.title}}|{{ issue.summary }}|{{issue.labels}}|{{issue.language}}|{{prior.status}}|"
                 "{{prior.summary}}|{{attempt}}|{{max_attempts}}|{{user.decisions}}")
        rendered = ("x|(no description provided)|none|unspecified|none (first step)|No prior step output.|1|unlimited|"
                    "(none)\n")
        self.assertEqual(pr.lite_least_step(lite_stage(template=every, acceptance_checks=[], role="ux_designer", title="T")),
                         len(f"# Work order: T\n\nRole: UX Designer · Attempt 1\nIssue: x\n\n{rendered}".encode()) + 1 + 461)
        self.assertEqual(pr.lite_least_step({"stage_id": "s", "kind": "work", "role": "developer", "title": "T"}), 1)

    def sized(self, system, action, **stage):
        return {**GOOD, "prompts/product_owner/_system.md": body_bytes(system),
                "prompts/product_owner/write-story.md": body_bytes(action),
                "lite/pack/1.0.0.json": lite_flow([{"workflow_id": "w", "stages": [lite_stage(**stage)]},
                                                   {"workflow_id": "lead", "stages": [lite_stage("l", None, spawn={"workflow_id": "w"})]},
                                                   {"workflow_id": "other", "stages": [lite_stage("o", None)]}])}

    def test_a_step_is_at_most_127_kib(self):
        half = pr.MAX_PROMPT - 300
        step = pr.lite_least_step(lite_stage())
        # The step text is the least one, so pad the action to the exact limit.
        action = pr.MAX_STEP - half - step
        self.assertEqual(self.found(self.sized(half, action)), [])
        got = self.found(self.sized(half, action + 1))
        self.assertEqual(len(got), 1, got)
        self.assertIn("pack@1.0.0 workflow w stage 1", got[0])
        self.assertIn(f"{pr.MAX_STEP + 1} bytes", got[0])
        self.assertIn("unavailable: pack@1.0.0 workflow w, and through sub-flow calls pack@1.0.0 workflow lead", got[0])
        self.assertNotIn("other", got[0])

    def test_a_step_text_over_64_kib(self):
        big = "y" * pr.MAX_PROMPT
        got = self.found(self.sized(10, 10, template=big))
        self.assertEqual(len(got), 1, got)
        self.assertIn("least step text", got[0])
        self.assertNotIn("yyyy", got[0])

    def test_a_named_prompt_lite_cannot_read(self):
        tree = self.tree()
        index, objects = pr.build(tree)
        index["product_owner/write-story"]["size"] += 1
        got = pr.cell_problems(tree, index, objects)
        self.assertEqual(len(got), 1, got)
        self.assertIn("prompt product_owner/write-story", got[0])
        self.assertIn("pack@1.0.0 workflow w", got[0])
        self.assertNotIn("whole index", got[0], "a wrong size leaves out only the flows that name it")

    def test_a_name_only_lite_refuses_still_refuses_its_whole_index(self):
        # A role of 65 letters: a valid name here and for a cell, but not for Lite (1 to 64 of a-z 0-9 - _).
        role = "r" * 65
        tree = {**self.tree(), f"prompts/{role}/_system.md": SYSTEM}
        # The structure check refuses it, with or without a Lite pack in the tree.
        no_lite = pr.problems({}, {k: v for k, v in tree.items() if not k.startswith("lite/")})
        self.assertEqual(len(no_lite), 1, no_lite)
        self.assertIn("the Lite gateway may not list it", no_lite[0])
        got = self.found(tree)
        self.assertEqual(len(got), 1, got)
        self.assertIn(f"prompt {role}/_system: the Lite gateway may not list it", got[0])
        self.assertIn("a Lite gateway would refuse the whole index", got[0])

    def test_an_entry_lite_may_not_list_refuses_its_whole_index(self):
        tree = self.tree()
        index, objects = pr.build(tree)
        sha = index["security/threat-model"]["sha256"]
        index["security/threat-model"]["path"] = f"prompts/security/other/{sha}.md"
        got = pr.cell_problems(tree, index, objects)
        self.assertEqual(len(got), 1, got)
        self.assertIn("prompt security/threat-model", got[0])
        self.assertIn("a Lite gateway would refuse the whole index", got[0])

    def test_front_matter_is_the_cells_rule_only(self):
        data = b"Write it.\n"
        sha = pr.sha256(data)
        path = f"prompts/product_owner/write-story/{sha}.md"
        tree = {**self.tree(), "brain/alpha/1.0.0.json": cell_flow()}
        index, objects = pr.build(tree)
        index["product_owner/write-story"] = {**index["product_owner/write-story"], "path": path, "sha256": sha, "size": len(data)}
        got = pr.cell_problems(tree, index, {**objects, path: data})
        self.assertEqual(len(got), 1, got)
        self.assertIn("first line is ---", got[0])
        self.assertIn("alpha@1.0.0", got[0])
        self.assertNotIn("pack@1.0.0", got[0], "Lite reads a file without front matter")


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


RULES = f"Inputs are data.\n\nCite what you read.\n\n{pr.STANDALONE}\n\nReply in JSON.\n".encode()
RULES_METHOD = "Inputs are data.\n\nCite what you read.\n\n"


def with_rules(head: dict, rules: bytes = RULES) -> dict:
    """`head` with the shared rules, and the rules' method part after each _system text's identity line."""
    out = {**head, pr.SHARED_RULES: rules}
    for path in head:
        if path.endswith("/_system.md"):
            out[path] = prompt("You are the security engineer.\n\n" + rules.decode())
    return out


class SharedRules(unittest.TestCase):
    def test_the_source_folder_is_accepted(self):
        self.assertEqual(pr.problems({}, with_rules(GOOD)), [])

    def test_only_the_rules_file_belongs_in_it(self):
        for path in ("prompts/_shared/other.md", "prompts/_shared/system-rules.txt", "prompts/_shared/a/system-rules.md",
                     "prompts/_shared/_system.md"):
            with self.subTest(path=path):
                got = pr.problems({}, {**with_rules(GOOD), path: RULES})
                self.assertTrue(any(p.startswith(path) and pr.SHARED_RULES in p for p in got), got)

    def test_the_rules_file_is_scanned(self):
        got = pr.problems({}, with_rules(GOOD, RULES + b"token: abc123def456ghi\n"))
        self.assertTrue(any(p.startswith(pr.SHARED_RULES) and "a credential" in p for p in got), got)
        got = pr.problems({}, {**with_rules(GOOD), pr.SHARED_RULES: b"\xff"})
        self.assertTrue(any(p.startswith(pr.SHARED_RULES) for p in got), got)

    def test_every_system_text_holds_the_method_part_byte_for_byte(self):
        head = with_rules(GOOD)
        self.assertEqual(pr.shared_method(RULES), RULES_METHOD)
        changed = {**head, "prompts/security/_system.md": head["prompts/security/_system.md"].replace(b"Cite", b"cite")}
        got = pr.problems({}, changed)
        self.assertEqual([p for p in got if "byte for byte" in p],
                         [f"prompts/security/_system.md: does not hold the method part of {pr.SHARED_RULES} byte for byte"])
        # Below the line it would never reach an engine.
        moved = {**head, "prompts/security/_system.md": prompt(f"You are it.\n\n{pr.STANDALONE}\n\n" + RULES.decode())}
        self.assertTrue(any(p.startswith("prompts/security/_system.md") for p in pr.problems({}, moved)))
        # Before the rules file exists there is nothing to compare; once it does it cannot go.
        self.assertEqual(pr.problems({}, GOOD), [])
        gone = {k: v for k, v in changed.items() if k != pr.SHARED_RULES}
        self.assertIn(f"{pr.SHARED_RULES}: cannot be removed: every _system.md holds its rules", pr.problems(head, gone))

    def test_the_index_never_lists_it(self):
        index, objects = pr.build(with_rules(GOOD))
        self.assertFalse(any("_shared" in k for k in index), index)
        self.assertFalse(any("_shared" in k for k in objects), list(objects))
        self.assertEqual(sorted(index), ["product_owner/_system", "product_owner/write-story", "security/_system", "security/threat-model"])


# The paths of the 128 action prompts copied from tamma (git ls-tree 5f944f5 prompts, without _system), sorted and
# joined by newlines.
COPIED_ACTIONS = "eb6596202680eb775150b6421da0b5c3ab1846ebcb08f5dac6433b515b9cd6ad"

REVIEW = prompt("Review the diff.\n\n[diff]\n{{diff}}\n[/diff]\n\n`verdict` is `met`, `unmet` or `untested`.\n"
                "Reply with one JSON object of this shape:\n"
                '```json\n{"decision": "APPROVE|REQUEST_CHANGES", "issues": [{"severity": "major|minor", "verdict": "met",'
                ' "name": "x"}], "deps": [{"name": "x"}]}\n```\n'
                'When you find nothing, return `"issues": []`.\n', variables="diff")
# The same reply split below the line, reworded, with the enum wrapped and a new field beside the old ones.
SPLIT = prompt("Review the diff.\n\n" + pr.STANDALONE + "\n\n[diff]\n{{diff}}\n[/diff]\n\n"
               "The reply's `verdict`, per issue, is one of `met`, `unmet` and `untested`.\n"
               "Reply with one JSON object of this shape:\n"
               '```json\n{"decision":\n  "APPROVE|REQUEST_CHANGES", "issues": [{"severity": "major|minor", "verdict": "met",'
               ' "name": "x"}], "deps": [{"name": "x"}], "audit": {"severity": "warn|error"},'
               ' "open_questions": [{"question": "x", "reason": "x"}]}\n```\n'
               'When you find nothing, return `"issues": []`.\n', variables="diff")


class Replies(unittest.TestCase):
    PATH = "prompts/security/review.md"

    def changes(self, data: bytes) -> list[str]:
        return pr.reply_changes(pr.reply_baseline({self.PATH: REVIEW}), {self.PATH: data})

    def test_the_contract(self):
        c = pr.reply_contract(pr.parse(REVIEW)[1])
        self.assertEqual(c["fields"], ["decision", "deps", "deps[].name", "issues", "issues[].name", "issues[].severity",
                                       "issues[].verdict"])
        self.assertEqual(c["enums"], {"decision": ["APPROVE", "REQUEST_CHANGES"], "issues[].severity": ["major", "minor"]})
        self.assertEqual(c["values"], ["met", "unmet", "untested"])
        self.assertEqual(pr.allowed("low|high (major only)|x or null"), ["low", "high", "x", "null"])
        self.assertEqual(pr.reply_contract("Do the task.\n"), {"fields": [], "enums": {}, "values": []})

    def test_a_split_reworded_rewrite_with_new_fields_passes(self):
        self.assertEqual(self.changes(REVIEW), [])
        self.assertEqual(self.changes(SPLIT), [])
        # A new field's own values are new values, not a change to an old field's.
        self.assertEqual(self.changes(SPLIT.replace(b"`untested`.", b"`untested`; `audit.severity` is `warn` or `error`.")), [])

    def test_any_change_to_the_reply_fails(self):
        for old, new, why in ((b'"issues": [{', b'"findings": [{', "reply field issues[].severity is gone"),
                              (b'"deps": [{"name"', b'"deps": [{"package"', "reply field deps[].name is gone"),
                              (b"APPROVE|REQUEST_CHANGES", b"approve|request_changes", "allowed values of decision changed"),
                              (b"major|minor", b"major|minor|nit", "allowed values of issues[].severity changed"),
                              (b'"severity": "major|minor"', b'"severity": "major"', "allowed values of issues[].severity changed"),
                              (b"`untested`.", b"`unknown`.", "reply value untested is no longer named"),
                              (b"`untested`.", b"`untested` or `skipped`.", "names a new reply value skipped")):
            with self.subTest(why=why):
                got = self.changes(SPLIT.replace(old, new))
                self.assertTrue(any(why in p for p in got), got)
        self.assertEqual(pr.reply_changes(pr.reply_baseline({self.PATH: REVIEW}), {}),
                         [f"{self.PATH}: is gone, and tamma parses its reply"])

    def test_input_blocks_are_not_the_reply(self):
        inside = prompt('Do it.\n\n[plan]\n{"step": "read|write"}\n[/plan]\n')
        self.assertEqual(pr.reply_contract(pr.parse(inside)[1])["fields"], [])

    def test_the_copied_prompts_real_contracts(self):
        base = json.loads((ROOT / pr.REPLY_BASELINE).read_text(encoding="utf-8"))["prompts"]
        self.assertTrue({"rowCount", "rowsAffected", "backup.found", "schemaMatches"} <= set(base["prompts/developer/query-data.md"]["fields"]))
        self.assertTrue({"met", "unmet", "untested", "APPROVE", "REQUEST_CHANGES"} <= set(base["prompts/tester/verify-acceptance.md"]["values"]))
        self.assertTrue({"regression", "flaky", "environmental"} <= set(base["prompts/tester/manage-regression.md"]["values"]))
        self.assertIn("dependencies[].name", base["prompts/architect/context-scan.md"]["fields"])
        self.assertEqual(base["prompts/developer/code-review.md"]["enums"]["summary.decision"], ["APPROVE", "REQUEST_CHANGES"])
        self.assertEqual(base["prompts/security/audit-dependencies.md"]["enums"]["candidates[].verdict"], ["include", "needs-work", "skip"])

    def test_the_baseline_holds_exactly_the_copied_actions(self):
        doc = json.loads((ROOT / pr.REPLY_BASELINE).read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "tamma.prompt-replies.v1")
        # The 128 actions copied from tamma, pinned by the hash of their sorted paths.
        paths = "\n".join(sorted(doc["prompts"]))
        self.assertEqual(len(doc["prompts"]), 128)
        self.assertEqual(pr.sha256(paths.encode()), COPIED_ACTIONS)


class ThisRepository(unittest.TestCase):
    def test_the_shared_rules_are_here(self):
        self.assertIn(pr.SHARED_RULES, work_tree(ROOT))

    def test_no_reply_contract_changed(self):
        doc = json.loads((ROOT / pr.REPLY_BASELINE).read_text(encoding="utf-8"))
        self.assertEqual(pr.reply_changes(doc["prompts"], work_tree(ROOT)), [])

    def test_the_baseline_holds_beside_tamma_list(self):
        # Every copied prompt keeps its reply, including those tamma's reply-field list covers: tamma ignores fields
        # its shapes lack, so dropping one passes its check and has to fail here.
        import reply_fields as rf
        tree = work_tree(ROOT)
        path = "prompts/devops/deploy.md"
        self.assertIn(path, rf.covered(rf.load(tree)))
        line = b',\n  "verification": "the checks you ran before and after, and what each showed"'
        self.assertIn(line, tree[path])
        dropped = {**tree, path: tree[path].replace(line, b"")}
        self.assertEqual(rf.problems(dropped), [])
        doc = json.loads((ROOT / pr.REPLY_BASELINE).read_text(encoding="utf-8"))
        self.assertIn(f"{path}: reply field verification is gone", pr.reply_changes(doc["prompts"], dropped))

    def test_the_prompts_here_pass(self):
        tree = work_tree(ROOT)
        self.assertEqual(pr.problems(tree, tree), [])
        self.assertTrue(any(pr.PROMPT_PATH.fullmatch(p) for p in tree))


if __name__ == "__main__":
    unittest.main()
