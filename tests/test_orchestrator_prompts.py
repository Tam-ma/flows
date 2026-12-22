"""The SaaS orchestrator's stored prompts: orchestrator/decide-acceptance offers exactly what tamma's acceptance parser
reads (tests/fixtures/orchestrator-acceptance.json, taken from tamma's source), orchestrator/summarize-conversation
replies in plain text within its token cap, and orchestrator/_system carries the rules both products rely on."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import prompts as pr  # noqa: E402
from layout import work_tree  # noqa: E402

CONTRACT = json.loads((ROOT / "tests/fixtures/orchestrator-acceptance.json").read_text())
DECIDE = "prompts/orchestrator/decide-acceptance.md"
SUMMARIZE = "prompts/orchestrator/summarize-conversation.md"
SYSTEM = "prompts/orchestrator/_system.md"


def options(value: str) -> list[str]:
    return [v.strip() for v in value.split("|")]


def flat(node, path: str = "", out: set | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}" if path else k
            out.add(p)
            flat(v, p, out)
    return out


class Fixture(unittest.TestCase):
    def test_the_source_is_pinned(self):
        self.assertEqual(CONTRACT["repository"], "Tam-ma/tamma")
        self.assertRegex(CONTRACT["commit"], r"^[0-9a-f]{40}$")
        self.assertTrue(CONTRACT["sources"])
        # Reject is a person's alone: tamma turns an orchestrator reject into an escalation, so it is not offered.
        self.assertNotIn("reject", CONTRACT["decide-self"]["kind"])
        # Only the decision wait itself may say the window expired or the request never arrived.
        self.assertFalse({"decision-expired", "request-undelivered"} & set(CONTRACT["decide-self"]["reason"]))


class DecideAcceptance(unittest.TestCase):
    def setUp(self):
        self.tree = work_tree(ROOT)
        self.front, self.body = pr.parse(self.tree[DECIDE])
        self.samples = {s.get("routing"): s for s in pr.json_samples(self.body.split(pr.STANDALONE, 1)[1])}

    def test_its_text(self):
        self.assertEqual(self.front["variables"], ["request", "reviewFacts", "lineage", "acceptanceRules", "autonomyLevel"])
        self.assertTrue(self.front["enableTools"], "it reads the document and its lineage with the server's tools")
        self.assertTrue(pr.method_passes(DECIDE, self.tree[DECIDE]))
        self.assertEqual(pr.problems({}, {DECIDE: self.tree[DECIDE], SYSTEM: self.tree[SYSTEM],
                                          pr.SHARED_RULES: self.tree[pr.SHARED_RULES]}), [])
        standalone = self.body.split(pr.STANDALONE, 1)[1]
        for name in self.front["variables"]:
            self.assertIn("{{%s}}" % name, standalone)

    def test_one_sample_per_routing(self):
        self.assertEqual(sorted(k for k in self.samples if k), sorted(CONTRACT["routing"]))

    def test_decide_self(self):
        want = CONTRACT["decide-self"]
        sample = self.samples["decide-self"]
        self.assertEqual(set(sample), {f for f in want["fields"] if "." not in f})
        self.assertEqual(set(sample["decision"]), {"kind", *want["request-revision"], *want["escalate"]})
        self.assertEqual(options(sample["decision"]["kind"]), want["kind"])
        self.assertEqual(options(sample["decision"]["reason"]), want["reason"])
        self.assertTrue(set(want["fields"]) <= flat(sample))

    def test_assign_to_role(self):
        want = CONTRACT["assign-to-role"]
        sample = self.samples["assign-to-role"]
        self.assertEqual(set(sample), set(want["fields"]))
        self.assertEqual(options(sample["roleWire"]), want["roleWire"])
        self.assertEqual(options(sample["basis"]), want["basis"])

    def test_no_other_value_is_offered(self):
        # Prose names no decision kind, reason, role or basis outside the contract.
        offered = set(pr.TICKED.findall(self.body))
        known = (set(CONTRACT["routing"]) | set(CONTRACT["decide-self"]["kind"]) | set(CONTRACT["decide-self"]["reason"])
                 | set(CONTRACT["assign-to-role"]["roleWire"]) | set(CONTRACT["assign-to-role"]["basis"]))
        self.assertNotIn("reject", offered)
        for stray in ("decision-expired", "request-undelivered", "tech_lead"):
            self.assertNotIn(stray, offered)
        self.assertTrue(known <= offered | set().union(*(options(v) for s in self.samples.values()
                                                         for v in flat_values(s))))


def flat_values(node) -> list[str]:
    if isinstance(node, dict):
        return [x for v in node.values() for x in flat_values(v)]
    return [node] if isinstance(node, str) else []


class SummarizeConversation(unittest.TestCase):
    def setUp(self):
        self.tree = work_tree(ROOT)
        self.front, self.body = pr.parse(self.tree[SUMMARIZE])

    def test_its_text(self):
        self.assertEqual(self.front["variables"], ["messages"])
        self.assertFalse(self.front["enableTools"], "it summarizes what it is given")
        self.assertEqual(self.front["maxTokens"], 2048, "the call caps the reply at 2048 tokens")
        self.assertTrue(pr.method_passes(SUMMARIZE, self.tree[SUMMARIZE]))
        self.assertIn("{{messages}}", self.body.split(pr.STANDALONE, 1)[1])

    def test_a_plain_text_reply(self):
        # The reply goes straight back in as context: no JSON, and the method says to fit the cap.
        self.assertEqual(pr.json_samples(self.body), [])
        self.assertNotIn("```json", self.body)
        self.assertIn("2048 tokens", pr.method_part(self.body))


class SystemText(unittest.TestCase):
    def test_the_rules_both_products_rely_on(self):
        method = pr.method_part(pr.parse(work_tree(ROOT)[SYSTEM])[1])
        for phrase in ("`status-answer` flow", "never answered from memory", "old PR description",
                       "No person is asked", "Never invent tool output", "limits the server sets", "never work around",
                       "autonomy level"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, method)


if __name__ == "__main__":
    unittest.main()
