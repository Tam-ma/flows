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
                 "prompts/sre/verify-service-health.md", "prompts/support/intake-report.md"]
        must = [p for p in files if p.endswith("/_system.md")] + split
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
        base = json.loads((ROOT / pr.REPLY_BASELINE).read_text())["prompts"]
        self.assertTrue({"rowCount", "rowsAffected", "backup.found", "schemaMatches"} <= set(base["prompts/developer/query-data.md"]["fields"]))
        self.assertTrue({"met", "unmet", "untested", "APPROVE", "REQUEST_CHANGES"} <= set(base["prompts/tester/verify-acceptance.md"]["values"]))
        self.assertTrue({"regression", "flaky", "environmental"} <= set(base["prompts/tester/manage-regression.md"]["values"]))
        self.assertIn("dependencies[].name", base["prompts/architect/context-scan.md"]["fields"])
        self.assertEqual(base["prompts/developer/code-review.md"]["enums"]["summary.decision"], ["APPROVE", "REQUEST_CHANGES"])
        self.assertEqual(base["prompts/security/audit-dependencies.md"]["enums"]["candidates[].verdict"], ["include", "needs-work", "skip"])

    def test_the_baseline_holds_exactly_the_copied_actions(self):
        doc = json.loads((ROOT / pr.REPLY_BASELINE).read_text())
        self.assertEqual(doc["schema"], "tamma.prompt-replies.v1")
        # The 128 actions copied from tamma, pinned by the hash of their sorted paths.
        paths = "\n".join(sorted(doc["prompts"]))
        self.assertEqual(len(doc["prompts"]), 128)
        self.assertEqual(pr.sha256(paths.encode()), COPIED_ACTIONS)


class ThisRepository(unittest.TestCase):
    def test_the_shared_rules_are_here(self):
        self.assertIn(pr.SHARED_RULES, work_tree(ROOT))

    def test_no_reply_contract_changed(self):
        # Tamma's reply-field list (tools/reply_fields.py) guards the prompts it covers; this baseline the rest.
        import reply_fields as rf
        tree = work_tree(ROOT)
        covered = rf.covered(rf.load(tree))
        doc = json.loads((ROOT / pr.REPLY_BASELINE).read_text())
        rest = {p: c for p, c in doc["prompts"].items() if p not in covered}
        self.assertTrue(covered and rest)
        self.assertEqual(pr.reply_changes(rest, tree), [])

    def test_the_prompts_here_pass(self):
        tree = work_tree(ROOT)
        self.assertEqual(pr.problems(tree, tree), [])
        self.assertTrue(any(pr.PROMPT_PATH.fullmatch(p) for p in tree))


if __name__ == "__main__":
    unittest.main()
