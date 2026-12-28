"""The parts of the detail standard a rule can check, for a Brain flow's catalog stages and a Lite playbook's stages.

The owner's standard asks each flow to understand what it works on before acting, verify what it did, handle
failure, say what each step produces and when it is done, and do everything it promises. A rule cannot judge how
well a step does any of that; it can see whether the step is there. Five rules, named in every finding:

understand  A step that changes something outside the repository (an action that acts on the world, per
            tools/approvals.py, in deploy control or secrets, or of the deploy, infra, dns, db, access, secret,
            cert, host, flag, env, cloud, billing or purchase families, or that releases, publishes or sends)
            has an earlier step that reads that same target (see TARGETS), or calls a sub-flow whose id starts
            with understand or preflight. A step's id or title does not count: only what it can read.
verify      Every acting step (one that acts on the world per tools/approvals.py, or pushes) has a later step that
            reads the same target: the cloud or the environment after a deploy, the database after a migration,
            the forge after a merge or a push, the tracker, the forge or the messages after a send. A git_action
            push, open_pull_request or merge call is checked whatever its action's level; a later step that lists its stage in reads_stages,
            names the result's fields Desktop saves for it in its brief or checks (commit, and remote, pull_request,
            number and url, or merged) and whose failed route asks or goes on (routes.failed, or on_fail when it is
            absent) reads that result, and counts as reading the forge. Undo stages
            (`only_on_fail`) neither count nor need it: a run that went well skips them, and an undo shows its
            own action done. Lite is left out: no Lite tool reads a remote, and a deliver stage's receipt says
            what landed.
failure     Each step that changes production, data, access, money or releases has a failure route. Full's (engine
            4, Tam-ma/tamma#792) is {"goto": a later only_on_fail stage}; without one a stage that fails for good
            retries and escalates, which is a warning that needs the on-fail feature. Every Full route is held to
            #792's rules, on every stage: an undo stage has no on_fail; the goto names an existing, later undo
            stage; an undo block no on_fail leads to is refused; an on_revise_stage does not cross between normal
            and undo stages; a flow is not only undo stages; an undo stage reads no stage of another undo and a
            normal stage reads none. Our standard (stricter than the engine, which checks the action's outcome
            either way) also gives an undo stage with an action_key proof_kind action_done. In Lite: halt,
            escalate, a forward goto, or a retry that ends in one of those.
approval    A warning, for Full: a bookkeeping step whose action Desktop asks approval for at run time and that no
            earlier gate approves. From engine 4 an action that comes back still needing approval ends the run.
result      Each step says what it produces and what counts as done, in fields the products already read:
            Full work steps a `proof_kind` and `acceptance_checks`, review votes `acceptance_checks`; Lite stages
            `acceptance_checks`, and a product the engine checks: `requires.documents`, `tests_pass`/`lint_pass`,
            a verify gate, spawned children or a changing git action. A check that is one word, or only repeats
            the step's title, says nothing. A gate's product is its decision and a bookkeeping step's is its
            action receipt. A stage that only calls a sub-flow (`sub_flow`) runs no step of its own and states
            neither: its sub-flow's steps do.
promises    Every effect the flow promises has a step on the success path (not an undo stage) that can cause it.
            The flow's name or description, or the start of a clause of a step's title or brief, promising to open
            a pull request, merge, publish, release, send or post, file an issue, deploy, roll back, rotate,
            renew, push or tag: then some normal step does that action (the flow) or the step itself does it
            (the step). This adds to tools/approvals.py's wording rule, which already fails an unapproved AI step
            that starts with an acting verb; a step that rule names is not named again here.

Two more rules, for every Brain catalog stage and Lite playbook stage:

reach       A step that names an earlier step's output gets it. In Brain, a brief that names an earlier stage by its
            id (an id with `_` or `-`, or any id in backticks or quotes) has that stage in its `reads_stages`;
            tools/features.py already checks that a stage named there exists, runs earlier and is no gate. In
            Lite, which has no `reads_stages`, a step reads documents: a template that names an earlier stage
            needs that stage to declare `requires.documents`, and one that says it gets or works from the plan,
            the test report, the review or the patch (READS_DOCUMENT) needs a stage that can run before it to
            produce that document kind (`requires.documents` or `document_aliases`). Only stage ids and
            document kinds are matched, never a guess at other words.
read_tools  A step whose text asks it to read pull requests, issues or tickets (one named by number too), or web
            links, remote pages and literal http(s) URLs (READ_ASKS, a short explicit table) has the tool that
            reads them in its allowed tools: forge_read, tracker_read or web_fetch. "The issue" alone is not one:
            the run's issue is in its input. Nor is review feedback the step is given: one an earlier step
            collected, or any when the step reads earlier output (`reads_stages`, a Lite `{{prior.…}}`).
            And a step with a non-empty `reads_stages` has `read`: from Desktop 0.1.70 an AI step's result is a
            file in the run's folder, and the later step is given its path and opens it. Brain, shared and local
            steps; Lite has no `reads_stages`.

Brain specs are read wherever tamma reads them: customProperties["tamma:catalogSpec"] and an InitCatalogFlow
activity's specJson (tools/features.py's catalog_specs).

Findings name the rule, the stage's own id, field names, action keys and verbs from the fixed lists here, never other
text from a file. A stage that a route or a read names is given by its position ("stage 3"), not by what the file
wrote there.
"""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path

from approvals import DIAL, GIT_ACTIONS, TRACKER_ACTIONS, Matrix, call_actions, called, does, name, said
import procedure_steps
import routes
import walk
from layout import ROOT
from features import catalog_specs

OUTSIDE_GROUPS = {"deploy-control", "secrets"}
OUTSIDE_FAMILIES = {"deploy", "infra", "dns", "db", "access", "secret", "cert", "host", "flag", "env", "cloud",
                    "billing", "purchase"}
OUTSIDE_WORDS = {"release", "publish", "send"}
PROD_WORDS = {"production", "release", "publish", "access", "billing", "purchase", "secret", "dns", "cert", "host",
              "infra", "db", "flag"}
SUBFLOW = re.compile(r"(understand|preflight)([-_.].*)?", re.I)
AI = ("work", "review_vote")

# A promise, as the start of a title or of a sentence, and the actions that keep it (a key is kept by an action
# equal to it or under it: "deploy" by deploy.production).
PROMISES: list[tuple[str, re.Pattern, tuple[str, ...]]] = [
    ("open a pull request", re.compile(r"(opens?|opening|raises?|creates?) (a |the |an? new )?(draft )?(pull request|pr)\b"),
     ("forge.pr.create",)),
    ("merge", re.compile(r"merg(e|es|ing)(\s|/|$)"), ("forge.pr.merge", "git.merge", "worktree.merge_back")),
    ("publish", re.compile(r"publish(es|ing)?(\s|$)"), ("git.release.publish", "pkg.publish", "tracker.doc.publish",
                                                       "lawh.publish", "design.generation.share")),
    ("release", re.compile(r"(cuts?|ships?) (a |the )?release\b|releases? (the |a |version)"),
     ("git.release.publish", "pkg.publish", "git.tag.push")),
    ("send", re.compile(r"(send|sends|sending|post|posts|posting|announce|announces|notify|notifies|broadcasts?)(\s|$)"),
     ("message.send", "thread.message", "forge.pr.comment", "forge.pr.review.comment", "tracker.issue.comment",
      "tracker.doc.publish", "lawh.publish", "peer.message")),
    ("file an issue", re.compile(r"(files?|opens?|creates?|raises?) (an? |the |one )?([\w-]+ ){0,2}(issues?|tickets?|bugs?)\b"),
     ("tracker.issue.create",)),
    ("deploy", re.compile(r"deploy(s|ing)?(\s(?!keys?\b|pipelines?\b|tokens?\b)|$)"), ("deploy", "agent.deploy")),
    ("roll back", re.compile(r"(roll(s|ing)? back|rollbacks?)(\s(?!(plans?|steps?|commands?|criteria|safety|readiness|paths?|procedures?)\b)|$)"),
     ("deploy.rollback", "agent.rollback", "git.revert", "db.migrate", "db.write")),
    ("rotate", re.compile(r"rotat(e|es|ing)(\s|$)"), ("secret.rotate",)),
    ("renew", re.compile(r"renew(s|ing)?(\s|$)"), ("cert.renew",)),
    ("push", re.compile(r"push(es|ing)?(\s|$)"), ("git.push", "repo.push", "git.tag.push")),
    ("tag", re.compile(r"tags? (the |a )?(release|version|commit)\b"), ("git.tag.push", "git.tag.local")),
]
NEGATED = re.compile(r"\b(never|not|no|without|nothing)\b")
# What a Lite git action does, in the same terms.
# `sync` brings the base branch into the working branch: a local merge.
LITE_GIT = {"push": "git.push", "open_pull_request": "forge.pr.create", "merge": "git.merge.local", "sync": "git.merge.local",
            "commit": "git.commit"}


def segs(key: str) -> list[str]:
    return key.split(".") if isinstance(key, str) else []


def outside(key: str, m: Matrix) -> bool:
    """An action that changes something outside the repository."""
    if not m.acts(key):
        return False
    s = segs(key)
    if m[key][1] == "external-comms" and m[key][0] <= DIAL:
        return False  # a comment, or a doc for the team: it changes nothing the flow has to understand first
    return m[key][1] in OUTSIDE_GROUPS or s[0] in OUTSIDE_FAMILIES or bool(OUTSIDE_WORDS & set(s))


def prod(key: str, m: Matrix) -> bool:
    """An outside action that changes production, data, access, money or releases (a send is none of them)."""
    return outside(key, m) and m[key][1] != "external-comms" and bool(PROD_WORDS & set(segs(key)))


def acting(key: str, m: Matrix) -> bool:
    """An action whose result a later step verifies: it acts on the world (tools/approvals.py), or it pushes."""
    return key in m and (m.acts(key) or "push" in segs(key))


# The target an action changes, and the read actions that read that target. Before the change ("understand") the
# web is documentation, not the target; after it ("verify") a fetch of the live endpoint is evidence, and a web
# search is not: it finds what was said, not what landed.
def target(key: str, m: Matrix) -> str:
    s = segs(key)
    if key in m and m[key][1] == "external-comms" or "send" in s:
        return "messages"
    if s[0] in ("db",) or key == "env.db.write":
        return "database"
    if {"release", "publish"} & set(s):
        return "release"
    if s[0] in ("forge", "git", "repo", "pkg"):
        return "forge"
    if s[0] == "tracker":
        return "tracker"
    return "environment"


def reads_target(kind: str, r: str, after: bool) -> bool:
    s = segs(r)
    return {
        "messages": s[0] in ("tracker", "forge", "message", "thread"),
        "database": s[0] == "db" or r == "env.db.read",
        "release": s[0] == "forge" or (after and r == "web.fetch"),  # a search proves nothing landed
        "forge": s[0] == "forge" or r in ("git.read", "git.fetch"),
        "tracker": s[0] == "tracker",
        "environment": s[0] in ("cloud", "env", "storage") or r == "data.read.logs" or (after and r == "web.fetch"),
    }[kind]


def reads(stage: dict, m: Matrix) -> set[str]:
    """The read actions an AI stage's tools do."""
    if stage.get("kind") not in AI:
        return set()
    keys = {m.tool(t) for t in stage.get("allowed_tools") or [] if isinstance(t, str)}
    return {k for k in keys if k and ({"read", "observe"} & set(segs(k)) or k in ("web.fetch", "web.search"))}


# The action a bookkeeping stage's `call` does (engine 9): git_action keys by the matrix action they stand for; a
# tracker_action key is the action itself. A verify_gate changes nothing. A call keeps the flow's promise of its action;
# Desktop runs it itself, and it counts only when its receipt says done (tamma's "only done is done"). A push, a pull
# request or a merge (DELIVERY) still has a later step check what landed, as its action_key did: the forge, or the result Desktop
# saves for the call.
def all_actions(stage: dict, m: Matrix) -> set[str]:
    """Every action a Brain stage can do, acting on the world or not. A git_action push,
    open_pull_request or merge call (DELIVERY) is its action: a later step checks it."""
    if stage.get("kind") == "bookkeeping":
        if isinstance(stage.get("action_key"), str):
            return {m.canon(stage["action_key"])}
        # A merge is to the default branch or another; the first is the one named, as approvals.py reports it.
        return {m.canon(call_actions(stage["call"])[0])} if delivery_key(stage) else set()
    if stage.get("kind") in AI:
        return {k for k in map(m.tool, stage.get("allowed_tools") or []) if k}
    return set()


# --- reach and read_tools ---------------------------------------------------------------------------------------

# A Lite template that says it gets an earlier step's document of one of these kinds (tamma-brain's DocumentKind).
# A word after the kind that makes it part of another noun: "the review comments", "the plan template".
_COMPOUND = (r"(?!\s+(?:comments?|threads?|templates?|format|formats|sections?|outlines?|checklists?|items?|steps?|stages?"
             r"|process|mode|rubric|criteria|guide|guidelines|tools?|requests?)\b)")
_DOC = (r"(?:the|this run's|its)\s+(?:(?:newest|latest|approved|current|earlier|prior|existing|stated|reproduction)\s+)?"
        r"(?:plan|test report|review|patch)\b" + _COMPOUND)
# A later document in a list may share the first one's "the": "the plan and patch". Bare, it is a noun only when no
# object follows it ("and plan the fix" is a verb), and "review" bare is too often the verb to count.
_BARE_DOC = r"(?:plan|test report|patch)\b" + _COMPOUND + r"(?!\s+(?:the|a|an|this|that|it|its|your|each|every|all)\b)"
# The verb, then one document or several joined by commas, "and" or "or": each is checked on its own.
READS_DOCUMENT = re.compile(
    r"\b(?:you get|you are given|given|read|reads|using|use|follow|follows|from|against|answer|answers|per)\s+"
    + _DOC + r"(?:\s*(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+)(?:" + _DOC + "|" + _BARE_DOC + r"))*", re.I)
DOCUMENT_NAME = re.compile(r"\b(plan|test report|review|patch)\b", re.I)
DOCUMENT_KIND = {"plan": "plan", "test report": "test_report", "review": "review", "patch": "patch"}
# What a step's text asks it to read, the tool that reads it, and the words for it. A verb has to come first.
# "Open", "review" and "list" are left out: to open a PR or an issue is to make one, a step lists what it reports,
# and the issues a step reviews are often drafts of an earlier step. A sentence that says never, not or cannot asks
# for nothing.
# "Pull" is a verb only when no "request" follows it: "pull request review comments" asks for nothing. Opening or
# visiting a link is reading it. A literal http(s) URL is read as the word URL, before sentences are split.
_READ_VERBS = (r"read|reads|fetch|fetches|inspect|inspects|look at|looks at|go through|goes through|collect|collects"
               r"|gather|gathers|pull(?!\s+requests?\b)|pulls(?!\s+requests?\b)")
READ_VERB = r"\b(?:" + _READ_VERBS + r")\s+"
WEB_VERB = r"\b(?:" + _READ_VERBS + r"|open|opens|visit|visits)\s+"
# Words between the verb and what it reads. "And", "or", "then" or a comma before one of these starts another action,
# so the object after it is that action's: "read files and open a PR" reads no pull request. Objects joined by "and" or
# "or" still share the verb, and a word of the list used another way still passes: "the open pull requests".
_ACTION = (r"open|opens|create|creates|write|writes|make|makes|post|posts|update|updates|edit|edits|add|adds|run|runs"
           r"|merge|merges|push|pushes|commit|commits|file|files|submit|submits|send|sends|close|closes|comment|draft"
           r"|drafts|fix|fixes|plan|plans|review|reviews|list|lists|link|links|label|labels")
# Nor does it run on past another read verb: that one is its own ask, with its own "not" in front of it.
FILLER = (r"((?:(?!(?:and|or|then)\s+(?:" + _ACTION + r")\b)(?!(?<=,\s)(?:" + _ACTION + r")\b)"
          r"(?!(?:read|reads|fetch|fetches|inspect|inspects|collect|collects|gather|gathers|pull|pulls|visit|visits)\b)"
          r"[\w'#-]+(?:,?\s+|/)){0,4}?)")
NOT = re.compile(r"\b(?:never|not|cannot|can't|don't|do not|no)\b", re.I)
# Ends before punctuation that closes a sentence, so the sentence split still sees it.
URL = re.compile(r"https?://[^\s)>\]\"']*[^\s)>\]\"'.,;:!?]", re.I)


def negated(clause: str, start: int) -> bool:
    """Whether the three words before an ask say not to do it: "never read", "do not fetch", "don't use". A "no"
    later in the sentence ("read PRs with no approvals") does not take the ask back."""
    return bool(NOT.search(" ".join(re.findall(r"[\w']+", clause[:start])[-3:])))


def ask_clauses(text: str) -> list[str]:
    return re.split(r"[.;:!?\n]+", URL.sub(" URL ", text.replace("\u2019", "'").replace("\u2018", "'")))


# Words in front of the object that say the step already has it: an earlier step collected it, or it is given.
GIVEN = re.compile(r"\b(?:collected|gathered|given|provided|supplied|forwarded|attached|above|below)\b", re.I)
# (what, the tool that reads it, the pattern, whether it is feedback an earlier step can hand the step)
READ_ASKS: list[tuple[str, str, re.Pattern, bool]] = [
    ("pull requests", "forge_read", re.compile(READ_VERB + FILLER + r"(?:pull requests?|PRs?|merge requests?)\b"
                                               r"(?!\s+(?:review\s+)?(?:comments|threads))", re.I), False),
    ("pull requests", "forge_read", re.compile(READ_VERB + FILLER + r"(?:(?:PR|pull requests?|merge requests?) (?:review )?"
                                               r"(?:comments|threads)|review comments|review threads)\b",
                                               re.I), True),
    ("issues", "tracker_read", re.compile(READ_VERB + FILLER + r"(?:issues|issue\s+#?\d+|tickets?|backlog|issue tracker|linked issues?"
                                          r"|related issues?|bug reports|(?:the |issue )?tracker)\b", re.I), False),
    ("web links", "web_fetch", re.compile(WEB_VERB + FILLER + r"(?:urls?|links?|web ?pages?|websites?|documentation pages?|docs pages?"
                                          r"|remote docs|online docs|online documentation)\b", re.I), False),
]


def names_stage(text: str, sid) -> bool:
    """Whether a text names a stage by its id: an id with `_` or `-` as a word, any id in backticks or quotes."""
    if not isinstance(sid, str) or not sid or not isinstance(text, str):
        return False
    quoted = re.search(r"[`'\"\u2018\u201c]" + re.escape(sid) + r"[`'\"\u2019\u201d]", text)
    return bool(quoted or (re.search(r"[_-]", sid) and re.search(r"(?<![\w-])" + re.escape(sid) + r"(?![\w-])", text)))


def read_asks(text, given: bool = False) -> list[tuple[str, str]]:
    """(what, the tool that reads it) for each READ_ASKS entry the text asks for. `given`: the step is handed earlier
    output (Brain `reads_stages`, a Lite `{{prior.…}}`), so the review feedback it reads is that, not the forge."""
    if not isinstance(text, str):
        return []
    said = ask_clauses(text)
    out = []
    for what, tool, pat, feedback in READ_ASKS:
        if (what, tool) in out or feedback and given:
            continue
        # Only feedback can be handed over: a URL or an issue number someone provides still has to be read.
        if any(not negated(c, m.start()) and not (feedback and GIVEN.search(m.group(1))) for c in said for m in pat.finditer(c)):
            out.append((what, tool))
    return out


def brain_reach_findings(stages: list[dict]) -> list[str]:
    out = []
    for i, st in enumerate(stages):
        reads = st.get("reads_stages") if isinstance(st.get("reads_stages"), list) else []
        for j, earlier in enumerate(stages[:i]):
            if names_stage(st.get("brief"), earlier.get("stage_id")) and earlier.get("stage_id") not in reads:
                out.append(f"reach: {at(i)}: its brief names {at(j)}, which is not in its reads_stages")
    return out


NO_MODEL = ("gate", "bookkeeping", "action")
MODEL_TOOLS = ("read_only", "edit")  # a local engine 3 model stage's tool sets (Desktop 0.1.70)


def handed_findings(stages) -> list[str]:
    """From Desktop 0.1.70 an AI step's result is a file in the run's folder, and a later step that names it in
    `reads_stages` is given its path and opens it: so it needs the read tool. Brain, shared and local steps."""
    out = []
    for i, st in enumerate(stages if isinstance(stages, list) else []):
        if not isinstance(st, dict) or st.get("kind") in NO_MODEL:
            continue  # a gate shows a person what it reads; a bookkeeping or action stage runs no model
        reads, tools = st.get("reads_stages"), st.get("allowed_tools")
        if st.get("kind") == "model" and st.get("tools", "read_only") in MODEL_TOOLS:
            continue  # local engine 3: both tool sets can read
        if isinstance(reads, list) and reads and "read" not in (tools if isinstance(tools, list) else []):
            out.append(f"read_tools: {at(i)}: it reads earlier stages' output (reads_stages), which Desktop hands over "
                       "as files, and its allowed_tools has no read")
    return out


def read_tool_findings(text, tools, where: str, field: str, given: bool = False) -> list[str]:
    have = {t for t in tools or [] if isinstance(t, str)}
    return [f"read_tools: {where}: its {field} asks it to read {what}, and its allowed_tools has no {tool}"
            for what, tool in read_asks(text, given) if tool not in have]


def lite_edges(stage: dict) -> list:
    return [t.get("goto") for k in ("on_pass", "on_fail", "on_exhausted", "on_revise", "on_denied")
            if isinstance(t := stage.get(k), dict)]


def lite_before(stages: list[dict], entry) -> dict[int, set[int]]:
    """For each stage, the stages that can run before it in a run: reachable from the entry, and reaching it."""
    ids = [s.get("stage_id") for s in stages]
    nxt = {i: {ids.index(g) for g in lite_edges(s) if g in ids} for i, s in enumerate(stages)}

    def reach(i: int) -> set[int]:
        seen, todo = set(), [i]
        while todo:
            for k in nxt[todo.pop()]:
                if k not in seen:
                    seen.add(k)
                    todo.append(k)
        return seen

    after = {i: reach(i) for i in range(len(stages))}
    start = ids.index(entry) if entry in ids else 0
    live = {start} | after[start] if stages else set()
    return {i: {j for j in live if j != i and i in after[j]} for i in range(len(stages))}


def produces(stage: dict) -> set[str]:
    req = stage.get("requires") if isinstance(stage.get("requires"), dict) else {}
    docs = {d for d in req.get("documents") or [] if isinstance(d, str)}
    aliases = req.get("document_aliases") if isinstance(req.get("document_aliases"), dict) else {}
    docs |= {a for v in aliases.values() if isinstance(v, list) for a in v if isinstance(a, str)}
    return docs | ({"plan"} if "summary" in docs else set())  # a plan meets a summary requirement (compatibility_aliases)


def lite_reach_findings(workflow: dict, k: int) -> list[str]:
    stages = [s for s in workflow.get("stages") or [] if isinstance(s, dict)]
    before = lite_before(stages, workflow.get("entry"))
    out = []
    for i, st in enumerate(stages):
        where, text = f"playbook {k + 1}, {at(i)}", st.get("template")
        for j in sorted(before[i]):
            if (names_stage(text, stages[j].get("stage_id")) and not produces(stages[j])
                    and stages[j].get("stage_id") not in (st.get("reads_stages") or [])):
                out.append(f"reach: {where}: its template names {at(j)}, whose requires.documents is empty")
        made = set().union(set(), *(produces(stages[j]) for j in before[i]))
        kinds = (DOCUMENT_KIND[d.lower()] for c in ask_clauses(text or "") for m in READS_DOCUMENT.finditer(c)
                 if not negated(c, m.start()) for d in DOCUMENT_NAME.findall(m.group(0)))
        for kind in dict.fromkeys(kinds):
            if kind not in made:
                out.append(f"reach: {where}: its template reads the {kind}, and no stage that can run before it "
                           "produces one (requires.documents)")
    return out


def calls(stage: dict) -> list[str]:
    """Sub-flows a stage starts: Full's coming `sub_flow`, Lite's `spawn`."""
    sub = stage.get("sub_flow")
    out = [sub.get("workflow_id")] if isinstance(sub, dict) else []
    return out + [s.get("workflow_id") for s in stage.get("spawn") or [] if isinstance(s, dict)]


def understood(before: list[dict], key: str, m: Matrix) -> bool:
    kind = target(key, m)
    return any(any(reads_target(kind, r, False) for r in reads(st, m))
               or any(isinstance(c, str) and SUBFLOW.fullmatch(c) for c in calls(st)) for st in before)


def verified(after: list[dict], key: str, m: Matrix, stage: dict | None = None) -> bool:
    kind = target(key, m)
    return (any(reads_target(kind, r, True) for st in after for r in reads(st, m))
            or any(reads_delivery_result(st, stage) for st in after))


# The fields of a delivery call's result (delivery-result) a step that reads it checks: the commit always, where it
# went after a push or a pull request (remote, null with none), the pull request, and whether a merge merged.
DELIVERY = {"push": ("commit", "remote"), "open_pull_request": ("commit", "remote", "pull_request", "number", "url"),
            "merge": ("commit", "merged")}


def delivery_key(stage: dict) -> str | None:
    c = stage.get("call")
    return c["key"] if isinstance(c, dict) and c.get("type") == "git_action" and c.get("key") in DELIVERY else None


def reads_delivery_result(reader: dict, stage: dict | None) -> bool:
    """`reader` checks the result Desktop saves for a delivery call's stage: an AI step that lists the stage in
    reads_stages, names the result's fields in its brief or acceptance checks, and has a failed route, so a result
    with no commit stops it."""
    key = delivery_key(stage) if isinstance(stage, dict) else None
    if not key or reader.get("kind") not in AI or not isinstance(reader.get("reads_stages"), list) \
            or stage.get("stage_id") not in reader["reads_stages"]:
        return False
    if failure_kind(reader) not in ("ask", "goto"):
        return False
    checks = reader.get("acceptance_checks") if isinstance(reader.get("acceptance_checks"), list) else []
    brief = reader.get("brief")
    brief = brief.get("fill") if isinstance(brief, dict) else brief  # a filled brief: its template
    text = " ".join(x for x in [brief, *checks] if isinstance(x, str))
    text = unicodedata.normalize("NFC", text)
    return all(whole_name(f, text) for f in DELIVERY[key])


def whole_name(name: str, text: str) -> bool:
    """`name` appears in `text` as a whole name: no letter, digit, underscore or combining mark touches either end."""
    for m in re.finditer(re.escape(name), text):
        before, after = text[m.start() - 1:m.start()], text[m.end():m.end() + 1]
        if not any(c and (re.match(r"\w", c) or unicodedata.category(c).startswith("M")) for c in (before, after)):
            return True
    return False


def failure_kind(stage: dict) -> str | None:
    """What a stage's failed route does, as tamma's RouteFor reads it (CatalogFlowPolicy.Routes.cs, b36f4da): an explicit
    routes.failed wins, and on_fail is its other spelling, used only when routes.failed is absent. The kind is
    tools/routes.py's (a goto with a loop and an else is a goto). None when there is neither."""
    routes_ = stage.get("routes")
    failed = routes_.get("failed") if isinstance(routes_, dict) else None
    if failed is None and isinstance(stage.get("on_fail"), dict):
        failed = {"goto": stage["on_fail"].get("goto")}
    return routes.parse(failed).kind if failed is not None else None


def clauses(text: str) -> list[str]:
    """The clauses of a text: asides in brackets left out, split at punctuation, a leading "and", "then" or "or"
    dropped."""
    text = re.sub(r"\([^()]*\)", " ", text.lower())  # an aside, like "Phase 2 (Publish):", promises nothing
    parts = re.split(r"[.;:!?,\n]+|\s[-\u2013\u2014]\s", text)
    return [re.sub(r"^(and|then|or)\s+", "", c.strip()) for c in parts if c.strip()]


def promises(text) -> list[str]:
    """The promises a text makes at the start of one of its clauses, unless the clause says never or not."""
    if not isinstance(text, str):
        return []
    found = []
    for c in clauses(text):
        if NEGATED.search(c):
            continue
        for verb, pat, _ in PROMISES:
            if pat.match(c) and verb not in found:
                found.append(verb)
    return found


def keeps(verb: str, actions: set[str]) -> bool:
    prefixes = next(p for v, _, p in PROMISES if v == verb)
    return any(a == p or a.startswith(p + ".") for a in actions for p in prefixes)


def at(j: int) -> str:
    """A stage a route or a read names, by its position: never the text the file gave."""
    return f"stage {j + 1}"


def failure_route(stage: dict, ids: list[str], i: int) -> str | None:
    """None when a Lite stage has a good failure route, else why not ("none" when it has no on_fail at all).
    The stage a route names is given by position, never by the id the file wrote."""
    route = stage.get("on_fail")
    if route is None:
        return "none"
    if route in ("halt", "escalate"):
        return None
    if isinstance(route, dict) and set(route) == {"goto"}:
        to = route["goto"]
        if to not in ids:
            return "its on_fail.goto names no stage"
        if ids.index(to) <= i:
            return f"its on_fail.goto goes back to {at(ids.index(to))}; a failure route goes forward"
        return None
    after = stage.get("on_exhausted")
    if route == "retry" and (after in ("halt", "escalate") or isinstance(after, dict) and set(after) == {"goto"}):
        return failure_route({**stage, "on_fail": after, "on_exhausted": None}, ids, i)
    return "its on_fail neither stops, escalates nor goes to an undo stage"


FAILURE_KEYS = ("failed", "denied", "timed_out")  # the route keys that may lead to an undo stage (engine 5)


# routes.py _parse_object: a goto that may count a loop, with an else
GOTO_FIELDS = {"goto", "loop", "else", "reset", routes.ACCEPTS}


def _route(stages: list[dict], i: int, key: str):
    routes = stages[i].get("routes")
    return routes.get(key) if isinstance(routes, dict) else None


def _undo_ids(stages: list[dict]) -> set:
    return {s.get("stage_id") for s in stages if s.get("only_on_fail") is True}


def _gotos(r) -> list[str]:
    """Every stage a routed goto can go to: its own target, then each else branch in turn (routes.py follows both). A
    goto with a field a goto does not have, or whose target is not a stage name, ends the chain."""
    out = []
    while isinstance(r, dict) and "goto" in r and set(r) <= GOTO_FIELDS and isinstance(r["goto"], str):
        out.append(r["goto"])
        r = r.get("else")
    return out


def _undo_goto(stages: list[dict], i: int, key: str):
    """The stage's `routes.<key>` as {"goto": <undo stage>} when its first branch goes to an undo stage, else None."""
    gotos = _gotos(_route(stages, i, key))
    return {"goto": gotos[0]} if gotos and gotos[0] in _undo_ids(stages) else None


def fail_route(stages: list[dict], i: int):
    """A stage's failure route. An explicit `routes.failed` is taken before `on_fail` at run time (tamma's RouteFor,
    routes.py), so when one is written it decides: a goto to an undo stage is the failure route, anything else is none.
    Without one, the stage's `on_fail`."""
    st = stages[i]
    routes = st.get("routes")
    if isinstance(routes, dict) and routes.get("failed") is not None:
        return _undo_goto(stages, i, "failed")
    return st.get("on_fail")


MAX_ROUTE_NODES = 10_000  # a bound on the routes one walk opens, however they nest


def _reached(r) -> list[str]:
    """Every stage a route can go to: a well-formed goto's target and its else, and the else and each choice of any
    other route, however deep (walked without recursion, each route once, at most MAX_ROUTE_NODES). This is the
    reachability tamma checks: ValidateGoto lets failed, denied and timed_out, and an ask's choices under them, go to a
    later undo stage (CatalogFlowPolicy.Routes.cs:731-741), and the graph walk counts an ask's choices as ways on
    (:996), so an undo stage they name is reached (:774). UndoOf (:355) is the run-time twin, for failed only. A goto
    with a field a goto does not have, or whose target is not a stage name, reaches nothing."""
    out, todo, seen = [], [r], set()
    while todo and len(seen) < MAX_ROUTE_NODES:
        x = todo.pop()
        if not isinstance(x, dict) or id(x) in seen:
            continue
        seen.add(id(x))
        if "goto" in x:
            if set(x) <= GOTO_FIELDS and isinstance(x["goto"], str):
                out.append(x["goto"])
                todo.append(x.get("else"))
            continue
        todo.append(x.get("else"))
        ask = x.get("ask")
        choices = ask.get("choices") if isinstance(ask, dict) else None
        if isinstance(choices, dict):
            todo.extend(reversed(list(choices.values())))
    return out


def undo_routes(stages: list[dict], i: int) -> list[dict]:
    """Every failed, denied or timed_out route of a stage that leads to a later undo stage (engine 5), directly or by a
    choice of an ask under that key: each one reaches that undo stage, whichever of them the run takes. An undo stage
    is no source: the engine lets it go only to next, escalate or halt (CatalogFlowPolicy.Routes.cs:679-681)."""
    if stages[i].get("only_on_fail") is True:
        return []
    ids = [s.get("stage_id") for s in stages]
    undo = _undo_ids(stages)
    return [{"goto": to} for key in FAILURE_KEYS for to in _reached(_route(stages, i, key))
            if to in undo and ids.index(to) > i]


# A recorded procedure (the owner's ruling): deploy.production, secret.rotate and the like are no action key a
# bookkeeping step does. An AI step behind the gate runs the project's recorded procedure, and a separate later step
# confirms the live result. The check reads two facts of those steps, never the wording of a brief (the brief and the
# prompt still tell the agent):
#   - `by_procedure` of the procedure step: the action it does by the recorded procedure;
#   - `confirms` of the live check: the stage id of the procedure step whose live result it confirms (one action may
#     have several procedure steps, such as rotating, retiring and restoring by secret.rotate).
# procedure-steps.json keeps them beside the flow, by flow, version and stage id (tools/procedure_steps.py): tamma
# refuses a stage field it does not know (tools/stage_fields.py). A stage's own field of that name counts for nothing.
# A step does `key` by the recorded procedure when
#   (a) procedures.json flags `key` as one done by a recorded procedure (default off: a new action stays off), and no
#       catalog call does it (CALLED);
#   (b) it has a tool that runs a command (RUN_TOOLS) and its by_procedure is `key`;
#   (c) a separate later AI step confirms it: its confirms names the step, it is no procedure step itself, it has a tool
#       beyond read, grep and glob, and it reads the procedure step or a stage it reads, such as the approved plan;
#       its failed route goes on along every branch it can take (_keeps_on); and every way the run can go on from a
#       successful procedure step to a successful end passes such a check (_success_skips_check). An undo stage has
#       no route of its own (#792), so an undo procedure is checked by a later stage of its own undo.
# A step that only mentions the action, and a procedure step without such a check, do nothing.
RUN_TOOLS = {"bash"}
# A step that confirms a procedure's live result has to be able to look at it: run a command (bash) or fetch it
# (web_fetch). Tools that only write or read the repository cannot see a deploy, a DNS record or infrastructure.
LIVE_TOOLS = RUN_TOOLS | {"web_fetch"}
KEYISH = re.compile(r"(?<![\w.])`?([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)`?(?![\w])")
# git.release.publish is the call key the release flows send (tracker_action, engine 16).
CALLED = {k for keys in (*GIT_ACTIONS.values(), *TRACKER_ACTIONS.values()) for k in keys} | {"git.release.publish"}
PROCEDURES = Path(__file__).resolve().parent.parent / "procedures.json"


@functools.cache
def by_procedure() -> frozenset:
    """The actions procedures.json flags as done by a recorded procedure. A missing or unreadable file flags none."""
    try:
        flags = json.loads(PROCEDURES.read_text("utf-8")).get("by_procedure")
    except (OSError, ValueError, AttributeError):
        return frozenset()
    return frozenset(k for k, on in flags.items() if on is True) if isinstance(flags, dict) else frozenset()


READ_ONLY_TOOLS = {"read", "grep", "glob"}
FAILURES = walk.FAILURES  # the route keys a step takes when it did not succeed
ENDINGS = ("end", "halt", "escalate", "invalid")
MAX_DEPTH = 64  # nested elses and choices followed; routes.py allows far fewer


def repository_steps(doc: dict) -> dict:
    """The procedure facts of a flow version in this repository's procedure-steps.json, {stage: {fact: value}}."""
    props = doc.get("customProperties") if isinstance(doc.get("customProperties"), dict) else {}
    fid, version = doc.get("definitionId"), props.get("tamma:flowVersion")
    path = ROOT / procedure_steps.FILE
    tree = {procedure_steps.FILE: path.read_bytes()} if path.is_file() else {}
    return procedure_steps.of(tree, fid, version) if isinstance(fid, str) and isinstance(version, str) else {}


def marked(stages: list, steps: dict) -> list:
    """Copies of the stages with the procedure facts `steps` gives each, and none of a stage's own."""
    out = []
    for st in stages:
        if isinstance(st, dict):
            st = {k: v for k, v in st.items() if k not in procedure_steps.FACTS}
            sid = st.get("stage_id")
            facts = steps.get(sid) if isinstance(sid, str) and isinstance(steps.get(sid), dict) else {}
            st.update({k: v for k, v in facts.items() if k in procedure_steps.FACTS and isinstance(v, str)})
        out.append(st)
    return out


def _reads(stage: dict) -> list:
    r = stage.get("reads_stages")
    return [x for x in r if isinstance(x, str)] if isinstance(r, list) else []


def _field(stage: dict, name: str) -> str | None:
    v = stage.get(name)
    return v if isinstance(v, str) and v else None


def procedure_names(stage: dict, m: Matrix) -> set[str]:
    """The actions an AI stage names, of those that act on the world: its by_procedure, or for saying why a step
    does not do an action, those its brief mentions."""
    if stage.get("kind") not in AI:
        return set()
    named = {_field(stage, "by_procedure")} - {None}
    if isinstance(stage.get("brief"), str):
        named |= set(KEYISH.findall(stage["brief"].lower()))
    return {m.canon(k) for k in named if m.canon(k) in m and m.acts(m.canon(k))}


def _failed_route(stage: dict):
    """A stage's failed route as tools/routes.py parses it (failure_kind's reading), or None."""
    r = stage.get("routes")
    failed = r.get("failed") if isinstance(r, dict) else None
    if failed is None and isinstance(stage.get("on_fail"), dict):
        failed = {"goto": stage["on_fail"].get("goto")}
    try:
        return routes.parse(failed) if failed is not None else None
    except (ValueError, TypeError, RecursionError):
        return None


def _ids(stages: list[dict]) -> list:
    return [s.get("stage_id") if isinstance(s.get("stage_id"), str) else None for s in stages]


def _keeps_on(stages: list[dict], j: int, r, chosen: bool = False, depth: int = 0) -> bool:
    """Route `r` of stage j never ends the run on any branch it can take: "next" with a later stage that does work
    (not an undo, a finally stage or a gate), a goto to a stage there is (back to itself or earlier only with a loop)
    whose else (taken once its loop runs out) keeps on too, or an ask with a choice that keeps on (a bare ask offers
    retry). A goto with a loop and no else ends once the loop runs out, and so does a retry the route takes by itself;
    a retry a person or the Orchestrator chooses goes on. An ask's other choices, such as a person's stop, are the
    person's to take."""
    if r is None or r.kind in ENDINGS or depth > MAX_DEPTH:
        return False
    if r.kind == "next":
        return any(s.get("only_on_fail") is not True and s.get("finally") is not True and s.get("kind") != "gate"
                   for s in stages[j + 1:])
    if r.kind == "goto":
        ids = _ids(stages)
        if r.target not in ids or (ids.index(r.target) <= j and r.loop is None):
            return False
        if r.other is not None:
            return _keeps_on(stages, j, r.other, chosen, depth + 1)
        return r.loop is None
    if r.kind == "ask":
        return r.choices is None or any(_keeps_on(stages, j, c, True, depth + 1) for c in r.choices.values())
    return r.kind == "retry" and chosen


def _goes_on(stages: list[dict], j: int) -> bool:
    """A stage whose failed route does not end the run on any branch (_keeps_on)."""
    return _keeps_on(stages, j, _failed_route(stages[j]))


def _success_skips_check(stages: list[dict], i: int, checks: set[int], outcomes=None) -> bool:
    """A way on from stage i's success to a successful end (tools/walk.py) that passes none of `checks`."""
    w = walk.Walk(stages, outcomes)
    return w.reaches(w.after(i), walk.OK, covered={j: None for j in checks})


def procedure_gap(stages: list[dict], i: int, key: str, m: Matrix, outcomes=None) -> str | None:
    """Why stage i, which names `key`, does not do it by the recorded procedure; None when it does."""
    st, key = stages[i], m.canon(key)
    if key in CALLED:
        return "a catalog call does that action, never a procedure"
    if key not in by_procedure():
        return "it is not an action done by a recorded procedure (procedures.json)"
    if not RUN_TOOLS & set(st.get("allowed_tools") or []):
        return "has no tool that runs a command"
    if m.canon(_field(st, "by_procedure")) != key:
        return "does not say in by_procedure that it runs it"
    sid, undo = _field(st, "stage_id"), st.get("only_on_fail") is True
    sources = ({sid} if sid else set()) | set(_reads(st))
    checks = [j for j in range(i + 1, len(stages)) if stages[j].get("kind") in AI
              and (stages[j].get("only_on_fail") is True) == undo
              and (not undo or undo_block(stages, j) == undo_block(stages, i))
              and sid is not None and _field(stages[j], "confirms") == sid
              and not _field(stages[j], "by_procedure")
              and set(stages[j].get("allowed_tools") or []) & LIVE_TOOLS
              and sources & set(_reads(stages[j]))]
    if not checks:
        return "no later step reads it, or the plan it runs, and confirms it (confirms)"
    if undo:
        return None
    checks = [j for j in checks if _goes_on(stages, j)]
    if not checks:
        return "every later step that confirms it ends the run when the check fails"
    if _success_skips_check(stages, i, set(checks), outcomes):
        return "a successful run can end without passing a step that confirms it"
    return None


# The removes rule's own reading of routes, as #160 wrote it (tools/walk.py reads them for the other rules).
_REMOVES_END = -1  # the run ends well: a route past the last stage that does work, or an end


def _removes_targets(stages: list[dict], k: int, raw) -> set[int]:
    """Where a stage's route `raw` can take the run: stage indices, or _REMOVES_END. A halt or an escalation stops the run
    for a person, and an undo stage undoes it: neither is a successful end. Every else and every choice counts."""
    try:
        todo = [routes.parse(raw)]
    except (ValueError, TypeError, RecursionError):
        return set()
    ids, out, seen = _ids(stages), set(), 0
    while todo and seen < 1000:
        r, seen = todo.pop(), seen + 1
        if r.kind == "next":
            nxt = next((n for n in range(k + 1, len(stages)) if stages[n].get("only_on_fail") is not True
                        and stages[n].get("finally") is not True), None)
            out.add(_REMOVES_END if nxt is None else nxt)
        elif r.kind == "goto" and r.target in ids:
            n = ids.index(r.target)
            if stages[n].get("only_on_fail") is not True:
                out.add(n)
            if r.other is not None:
                todo.append(r.other)
        elif r.kind == "end":
            out.add(_REMOVES_END)
        elif r.kind == "retry":
            out.add(k)
        elif r.kind == "ask":
            todo += list(r.choices.values()) if r.choices else []
            if r.choices is None:
                out.add(k)
    return out


def _removes_success_next(stages: list[dict], k: int) -> set[int]:
    """Where stage k's successful outcomes take the run: every route key but the failing ones, each declared result
    (a result with no route goes on to the next stage), and pass (by default the next stage)."""
    rs = stages[k].get("routes") if isinstance(stages[k].get("routes"), dict) else {}
    results = stages[k].get("result") if isinstance(stages[k].get("result"), list) else []
    keys = {key for key in rs if key not in FAILURES} | {x for x in results if isinstance(x, str)}
    if not results:
        keys.add("pass")
    out = set()
    for key in keys:
        out |= _removes_targets(stages, k, rs.get(key, "next"))
    return out


# What a recorded procedure can remove: infra.apply, infra.apply.production and dns.apply can delete or replace what
# is live. The step that runs one is reachable only through a plan step that reads the machine-readable plan and
# declares the result `removes` when anything would be deleted or replaced (a replacement and an unreadable plan
# count), and whose removes route is a question for a person (no `answers`) that never leads on to the apply. While
# infra.destroy is off, a yes there ends with the plan handed over. An undo step never runs one: it is reached by a
# failure, not through that question.
REMOVAL_GUARDED = frozenset({"infra.apply", "infra.apply.production", "dns.apply"})
REMOVES = "removes"


def _asks_person_on_removes(stage: dict) -> bool:
    """A plan step: an AI stage that always runs itself (no undo, finally, `when`, for_each or sub_flow), declares the
    result removes and routes it to an ask only a person answers."""
    if stage.get("kind") not in AI or any(stage.get(f) is True for f in ("only_on_fail", "finally")):
        return False
    if any(stage.get(f) is not None for f in ("when", "for_each", "sub_flow")):
        return False
    results = stage.get("result") if isinstance(stage.get("result"), list) else []
    rs = stage.get("routes") if isinstance(stage.get("routes"), dict) else {}
    if REMOVES not in results or REMOVES not in rs:
        return False
    try:
        r = routes.parse(rs[REMOVES])
    except (ValueError, TypeError, RecursionError):
        return False
    return r.kind == "ask" and not r.orchestrator


def _guarded(stage: dict, m: Matrix) -> str | None:
    key = m.canon(_field(stage, "by_procedure"))
    return key if key in REMOVAL_GUARDED else None


def _any_next(stages: list[dict], k: int) -> set[int]:
    """Where stage k can take the run, its failure routes included (an undo stage is never a target), and past it
    when its `when` does not hold."""
    rs = stages[k].get("routes") if isinstance(stages[k].get("routes"), dict) else {}
    out = _removes_success_next(stages, k)
    for key in rs:
        if key in FAILURES:
            out |= _removes_targets(stages, k, rs[key])
    if stages[k].get("when") is not None:
        out |= _removes_targets(stages, k, "next")
    return out


def _reaches(stages: list[dict], starts: set[int], goal: int, blocks: set[int]) -> bool:
    todo, seen = list(starts), set()
    while todo:
        n = todo.pop()
        if n == goal:
            return True
        if n == _REMOVES_END or n in seen or n in blocks:
            continue
        seen.add(n)
        todo += list(_any_next(stages, n))
    return False


def removal_gap(stages: list[dict], i: int, m: Matrix) -> tuple[str, str] | None:
    """(the action, why) when stage i runs an action that can remove what is live by the recorded procedure and is
    not reachable only through a plan step's removes question for a person; None otherwise."""
    key = _guarded(stages[i], m)
    if key is None:
        return None
    if stages[i].get("only_on_fail") is True:
        return key, "an undo step runs only after a failure, never through a plan step's removes question"
    if stages[i].get("finally") is True:
        return key, "a finally step runs at every ending, never only through a plan step's removes question"
    plans = {p for p in range(i) if _asks_person_on_removes(stages[p])}
    if not plans:
        return key, "no earlier plan step declares result removes and asks a person about it"
    if _reaches(stages, {0}, i, plans):
        return key, "the run can reach it without passing a plan step that asks a person about removes"
    if _reaches(stages, _any_next(stages, i), i, plans):
        return key, "the run can come back to it without passing a plan step again"
    for k in range(len(stages)):
        # One plan describes one tool's change: an apply of another action after it needs a plan step of its own.
        other = _guarded(stages[k], m)
        if k != i and other and other != key and _reaches(stages, _any_next(stages, k), i, plans):
            return key, (f"the run can reach it after {_field(stages[k], 'stage_id')}'s {other} without passing a "
                         "plan step again")
    for p in sorted(plans):
        rs, results = stages[p]["routes"], set(stages[p]["result"])
        # The plan's other results go on to the apply; its removes question, failures and revise do not.
        for route in sorted(r for r in rs if r == REMOVES or r not in results):
            if _reaches(stages, _removes_targets(stages, p, rs[route]), i, plans):
                if route == REMOVES:
                    return key, f"a person's answer to {_field(stages[p], 'stage_id')}'s removes question can lead on to it"
                return key, f"{_field(stages[p], 'stage_id')}'s {route} route can lead on to it"
    return None


def procedure_runs(stages: list[dict], m: Matrix, outcomes=None) -> dict[int, set[str]]:
    """The actions each stage does by the recorded procedure, by its index."""
    out = {}
    for i, st in enumerate(stages):
        keys = {k for k in procedure_names(st, m) if procedure_gap(stages, i, k, m, outcomes) is None}
        if keys:
            out[i] = keys
    return out


# A step a tool refusal stops (denied: a tool the run may not use) and that does not route it retries once and then
# escalates (the engine's default). In a flow with an approved action, each step that does or confirms it, and each
# call stage, says itself where denied goes. An unrouted blocked (a sign-in, a missing tool) waits for the person, and
# an unrouted needs_approval waits for the approval: both are fine. A post Desktop cannot make yet is the exception:
# its blocked result goes to the report as a draft (draft_findings).
AFTER_CALLS = frozenset({"git_action", "tracker_action"})  # an `after` entry that is a call a person may refuse


def _action(st: dict, field: str, m: Matrix):
    """The matrix action a stage's field names, or None when it names none."""
    v = st.get(field)
    return m.canon(v) if isinstance(v, str) else None


def _after_changes(st: dict) -> bool:
    after = st.get("after") if isinstance(st.get("after"), list) else []
    return any(isinstance(c, dict) and c.get("type") in AFTER_CALLS and routes._call_changes(c) for c in after)


def stops_findings(stages: list[dict], m: Matrix) -> list[str]:
    """Each stage that a person may refuse routes denied itself, and on a way that goes on (to the report, another
    stage or a person's ask) or stops: an unrouted denied, or one that escalates, hands a refused action back to a
    person with the run's work undone. Held: a stage with a call, a changing call in its `after` (a commit asks the
    person itself), an action_key, or an action that acts on the world (tools/approvals.py does); and in a flow with
    an acting or asking gate, each procedure step and live check too."""
    gated = any(st.get("kind") == "gate" and _action(st, "human_approval_action", m) in m
                and (m.acts(_action(st, "human_approval_action", m)) or m.asks(_action(st, "human_approval_action", m)))
                for st in stages)
    out = []
    for st in stages:
        sid = name(st.get("stage_id"))
        tools = st.get("allowed_tools")
        acts = st.get("kind") != "gate" and (tools is None or isinstance(tools, list)) and bool(does(st, m))
        if not (st.get("call") is not None or _after_changes(st) or _field(st, "action_key") or acts
                or gated and (_field(st, "by_procedure") or _field(st, "confirms"))):
            continue
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        if "denied" not in rs:
            out.append(f"stops: {sid}: routes no denied; in a flow with an approved action it routes a refused tool itself")
            continue
        r = routes.parse(rs["denied"])
        if r.kind == "invalid":
            out.append(f"stops: {sid}: its denied route is not a route the engine reads")
        elif r.kind == "escalate":
            out.append(f"stops: {sid}: its denied route escalates, as an unrouted denied does; a refused action goes on, "
                       "to the report or a person's ask, or stops the run")
    return out


ACCEPTANCE = "review-and-acceptance"
DECLINED = frozenset({"declined"})  # the outcome a run ends with when its plan or result is turned down
NOTHING = "nothing_to_do"  # a declared end for a run that looked and found nothing to do (nothing_findings)
ELSEWHERE = "cause_elsewhere"  # a declared end for a run whose cause lies outside the repository: never a success
# The ways on of a step that did not look: it failed, could not run, could not read, or is not sure.
NOT_LOOKED = walk.FAILURES | {"unknown", "unreadable", "not_run", "unsure"}
WRITES = frozenset({"write", "edit", "multi_edit", "bash"})
DENIED = "denied"  # the route a step takes when a person refused its action
READ_GROUPS = frozenset({"source-control-read", "code-read", "ci-and-test"})


def denial_ran_nothing(stage: dict) -> bool:
    """A step whose denied route means nothing of it ran: a step that is no AI turn and does one action (one
    action_key, one call, or an approved action), with no for_each and no sub_flow. An AI step that writes may be
    refused after its edits, a for_each stage after earlier items, and a sub-flow after its own stages."""
    if stage.get("kind") in AI or stage.get("for_each") is not None or stage.get("sub_flow") is not None:
        return False
    after = stage.get("after") if isinstance(stage.get("after"), list) else []
    acts = len([c for c in [stage.get("call"), *after] if isinstance(c, dict)]) + bool(_field(stage, "action_key"))
    return acts == 1 or (acts == 0 and bool(_field(stage, "human_approval_action")))


def changes(stage: dict, m: Matrix, subs: dict | None = None) -> bool:
    """The stage changes something. A sub-flow call does when `subs` (sub_flow_changes) says the version
    subflows/lock.json pins changes something, or says nothing of it: the engine (routes.Stage.changes) counts every
    sub-flow, and this repository's rules count only one that does. Otherwise as the engine reads it: an action_key, an
    approved action, or a call that changes something (its own, or in `after`: a verify_gate or a read-only call
    such as hygiene-check changes nothing). And by the matrix: a tool that writes or runs commands, or one whose
    action is no read. A read_only step's tools only read: the client refuses every action above a read in it
    (engine 17); its calls still count. A gate changes nothing itself."""
    try:
        st = routes.Stage(stage)
    except (ValueError, TypeError, KeyError, AttributeError):
        st = None
    if stage.get("kind") == "gate":
        return False
    sub = stage.get("sub_flow") if isinstance(stage.get("sub_flow"), dict) else {}
    if st is not None and st.sub_flow and (subs or {}).get(sub.get("workflow_id"), True) is not False:
        return True
    if st is not None and (st.calls_change or _field(stage, "action_key") or _field(stage, "human_approval_action")):
        return True
    if stage.get("read_only") is True:
        return False
    tools = stage.get("allowed_tools") if isinstance(stage.get("allowed_tools"), list) else []
    for t in tools:
        key = m.tool(t) if isinstance(t, str) else None
        if t in WRITES or (key in m and "read" not in key.split(".") and m[key][1] not in READ_GROUPS):
            return True
    return False


def sub_flow_changes(tree: dict, path: str, m: Matrix, _seen: frozenset = frozenset()) -> dict[str, bool]:
    """{sub-flow: whether it changes something} for the sub-flows a Brain version at `path` calls, at the versions
    subflows/lock.json pins for it: one changes something when a stage of its own does (changes), a sub-flow it calls
    in turn included. A pin whose file is missing or not JSON is left out (the call then counts as a change), and so
    is every pin when the lock cannot be read; a sub-flow already on the way (a cycle) changes something."""
    try:
        pins = json.loads(tree["subflows/lock.json"])["calls"].get(path) or {}
    except (KeyError, ValueError, TypeError, AttributeError):
        return {}
    out = {}
    for fid, version in (pins.items() if isinstance(pins, dict) else ()):
        sub = f"brain/{fid}/{version}.json"
        if sub in _seen:
            out[fid] = True
            continue
        try:
            doc = json.loads(tree[sub])
        except (KeyError, ValueError, TypeError):
            continue
        theirs = sub_flow_changes(tree, sub, m, _seen | {path, sub})
        out[fid] = any(changes(st, m, theirs) for spec in catalog_specs(doc) if isinstance(spec.get("stages"), list)
                       for st in spec["stages"] if isinstance(st, dict))
    return out


def _approves(stages: list[dict], g: int, key: str) -> bool:
    """As tamma's Approves (CatalogFlowPolicy.Hashes.cs:93): on a gate with choices, a choice whose route goes to the
    next or a later stage; on a plain gate, pass. decline (tamma's ChoiceDecline) never passes it, wherever it goes.
    A route of no shape this reads approves nothing."""
    st = stages[g]
    if not isinstance(st.get("choices"), dict):
        return key == "pass"
    if key == "decline" or key not in st["choices"]:
        return False
    rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
    r = rs.get(key)
    if r == "next":
        return True
    ids = [x.get("stage_id") if isinstance(x, dict) else None for x in stages]
    return isinstance(r, dict) and isinstance(r.get("goto"), str) and r["goto"] in ids and ids.index(r["goto"]) > g


DECLINED_END = "declined end"  # walk.Walk's mark for an end as declined


def _shown(w: walk.Walk, way, last: str, n: int = 3) -> str:
    return f"{'… → ' if len(way) > n else ''}{' → '.join(f'{w.ids[k]} ({key})' for k, key in way[-n:])} → {last}"


def acceptance_findings(stages: list[dict], m: Matrix, outcomes=None, subs: dict | None = None) -> list[str]:
    """In a flow with acceptance gates (their action is in the matrix's review-and-acceptance group), no way from the
    start to a successful end (tools/walk.py) passes none of them. A gate's way on when it is not approved (any key
    that does not approve it) has not passed it; a gate with `when` may be skipped. A run that ends as stopped or
    escalated did not end well. One that ends as declined did not either, when a person turned the gate down; on any
    other way it is held to what nothing_to_do is: no step on the way changed anything. Unlike nothing_findings, a
    declined end still counts a step's own denied route as a way after its change."""
    w, out = walk.Walk(stages, outcomes, {NOTHING}, marks={o: DECLINED_END for o in DECLINED}), []
    start = w.first()
    escapes = acceptance_gates(w.stages, m)
    gates = sorted(escapes)
    if start is None or not gates:
        return out
    way = w.way([start], walk.OK, "all", covered=escapes)
    if way is not None:
        out += [f"acceptance: {name(w.ids[g])}: a run can end well without passing it: {_shown(w, way, 'a successful end')}"
                for g in gates]
    # A declined end on a way that passes no gate at all, after a step that changed something.
    blocked = {g: frozenset({walk.WHEN}) for g in gates}
    for c in range(len(w.stages)):
        if not changes(w.stages[c], m, subs) or not w.reaches([start], c, "all", covered=blocked):
            continue
        way = w.way([c], DECLINED_END, "all", covered={g: frozenset() for g in gates if g != c})
        if way is not None:
            out += [f"acceptance: {name(w.ids[g])}: a run can end as declined without passing it, after a step that "
                    f"changed something: {_shown(w, way, 'declined')}" for g in gates]
            break
    return list(dict.fromkeys(out))


def _ends_as(raw, outcome: str, depth: int = 0) -> bool:
    if depth > MAX_DEPTH:
        return False
    if isinstance(raw, dict):
        return raw.get("end") == outcome or any(_ends_as(v, outcome, depth + 1) for v in raw.values())
    return False


def _not_looked(key) -> bool:
    return isinstance(key, str) and (key in NOT_LOOKED or bool(UNKNOWN.search(key)))


def nothing_findings(stages: list[dict], m: Matrix, outcomes=None, subs: dict | None = None) -> list[str]:
    """A run ends as nothing_to_do only when a step really looked and no step on the way there changed anything (the
    run looked, found nothing to do and did nothing). A step that failed, could not run, could not read or is not
    sure (NOT_LOOKED, or a key UNKNOWN matches) never leads there: only a step that decides (it declares results)
    takes the run on from it, and the walk stops at one even when it is the end itself. Every way to the end passes
    a step that decides. cause_elsewhere, a cause outside the repository, is its own outcome and never a success."""
    w, out = walk.Walk(stages, outcomes), []
    if isinstance(outcomes, dict) and ELSEWHERE in outcomes and outcomes[ELSEWHERE] != "escalate":
        out.append(f"nothing: {ELSEWHERE}: is declared {outcomes[ELSEWHERE]!r}; a cause outside the repository is "
                   "reported to a person (escalate), never as done")
    start = w.first()
    if start is None:
        return out
    ends = [k for k in range(len(w.stages)) if any(_ends_as(raw, NOTHING) for _, raw in w.raws(k, "all"))]
    deciders = {n for n in range(len(w.stages)) if isinstance(w.stages[n].get("result"), list)}

    def end_key(k: int) -> str:
        return next(key for key, raw in w.raws(k, "all") if _ends_as(raw, NOTHING))

    def shown(steps) -> str:
        return " → ".join(f"{w.ids[n]} ({kk})" for n, kk in steps[-4:])

    for c in range(len(w.stages)):
        if not w.reaches([start], c, "all"):
            continue
        for key, raw in w.raws(c, "all"):
            if not _not_looked(key):
                continue
            hit = (c, key, []) if _ends_as(raw, NOTHING) else None
            # A retry runs the step again: it looks again, or it is the report itself. A step that decides looks
            # itself: the walk stops there.
            for t in sorted(x for x in w.targets(c, raw, key) if isinstance(x, int) and x != c):
                for k in ends if hit is None else []:
                    if k in deciders:
                        continue
                    way = [] if t == k else w.way([t], k, "all", covered={**{d: None for d in deciders}, c: None})
                    if way is not None:
                        hit = (k, end_key(k), way)
                        break
            if hit:
                k, ek, way = hit
                steps = [(c, key)] if k == c else [(c, key), *way, (k, ek)]
                out.append(f"nothing: {name(w.ids[k])}: a run can end as {NOTHING} from a step that did not look: {shown(steps)}")
    for k in ends:
        ek = end_key(k)
        if _not_looked(ek) or k in deciders and ek in w.stages[k]["result"]:
            continue
        way = w.way([start], k, "all", covered={d: None for d in deciders if d != k})
        if way is not None:
            out.append(f"nothing: {name(w.ids[k])}: a run can end as {NOTHING} with no step on the way that decided it "
                       f"(declared results): {shown([*way, (k, ek)])}")
    changing = [c for c in range(len(w.stages)) if changes(w.stages[c], m, subs) and w.reaches([start], c, "all")]

    def changed_way(c: int, k: int):
        """A way from step c, after it changed something, to k ending as nothing_to_do, with the key k ends by. A
        step whose denial ran nothing (denial_ran_nothing) leaves by its other keys the first time only: once the run
        comes back to it, by a loop or a retry, its denied route follows a change too."""
        exempt = denial_ran_nothing(w.stages[c])
        # A key other than denied first, so the finding names a key that counts.
        raws = sorted(w.raws(c, "all"), key=lambda kr: kr[0] == DENIED)
        best = None
        for key, raw in raws:
            if exempt and key == DENIED:
                continue
            if k == c and _ends_as(raw, NOTHING):
                return [], key
            for t in w.targets(c, raw, key):
                rest = [] if t == k else w.way([t], k, "all") if isinstance(t, int) else None
                if rest is not None and (best is None or len(rest) + 1 < len(best)):
                    best = [(c, key), *rest]
        if best is None:
            return None
        ending = sorted((kk for kk, raw in w.raws(k, "all") if _ends_as(raw, NOTHING)), key=lambda kk: kk == DENIED)
        return best, ending[0] if ending else end_key(k)

    for k in ends:
        for c in changing:
            found = changed_way(c, k)
            if found is not None:
                way, ek = found
                out.append(f"nothing: {name(w.ids[k])}: a run can end as {NOTHING} after a step that changed "
                           f"something: {shown([*way, (k, ek)])}")
                break
    return list(dict.fromkeys(out))


# The results of a step that did not get to a verdict: it could not read, ran into an error, skipped or did not check.
UNKNOWN = re.compile(r"(?:^|_)(?:unknown|unreadable|error|skipped|not_checked|not_run|unsure)$")


def unknown_findings(stages: list[dict]) -> list[str]:
    """A step that checks something (a live check: its confirms names the step it confirms; or one marked held in
    procedure-steps.json, naming the results that say the check held) declares an unknown (or unreadable) result and
    routes it itself, to somewhere a held verdict does not lead alone: a source it could not read is never same,
    passed or verified. Where routes go (tools/walk.py) counts, not how they are written."""
    w, out = walk.Walk(stages), []
    for n, st in enumerate(w.stages):
        sid = name(st.get("stage_id"))
        if st.get("kind") not in AI or calls_only(st) or "sub_flow" in st:
            continue
        if not (_field(st, "confirms") or _field(st, "held")):
            continue
        results = [x for x in st.get("result") or [] if isinstance(x, str)] if isinstance(st.get("result"), list) else []
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        unknown = [x for x in results if UNKNOWN.search(x)]
        if not unknown:
            out.append(f"unknown: {sid}: checks something and declares no unknown (or unreadable) result; a source "
                       "it could not read is never a verdict")
            continue
        held = set().union(set(), *(w.targets(n, rs.get(x, "next"), x) for x in procedure_steps.held(st) if x in results))
        for x in unknown:
            if x not in rs:
                out.append(f"unknown: {sid}: does not route {x} itself")
            elif (t := w.targets(n, rs[x], x)) and t <= held:
                out.append(f"unknown: {sid}: routes {x} as it routes a verdict that the check held")
    return out


def _loop_capped(loops: dict, loop) -> bool:
    """The loop has a max: a run goes round it only so often."""
    spec = loops.get(loop) if isinstance(loop, str) else None
    return isinstance(spec, dict) and isinstance(spec.get("max"), int) and not isinstance(spec.get("max"), bool)


def _decides(st: dict) -> bool:
    """A step that checks or decides: a gate, a live check (confirms), a step marked as a check (held), or one with
    declared results. To go to one keeps the run going: it may route the run anywhere."""
    return (st.get("kind") == "gate" or isinstance(st.get("result"), list) or bool(_field(st, "confirms"))
            or bool(_field(st, "held")))


def _persons_ask(raw) -> bool:
    """A route that is, or holds, an ask only a person answers."""
    try:
        r = routes.parse(raw)
    except (ValueError, TypeError, RecursionError):
        return False

    def holds(r, depth=0) -> bool:
        if r is None or depth > MAX_DEPTH:
            return False
        if r.kind == "ask":
            return not r.orchestrator or any(holds(c, depth + 1) for c in (r.choices or {}).values())
        return r.kind == "goto" and holds(r.other, depth + 1)
    return holds(r)


def winding_stages(w: walk.Walk, rstages: list) -> set[int]:
    """The stages whose success only winds the run up: every success way from them reaches the end with no
    person's ask and no stage that decides on the way, through stages that wind up too. A stage winds up when it
    decides nothing and either changes nothing and goes straight to the end (a report), or is off the run's own way
    (a stage only a choice or a failure leads to, such as one that undoes or abandons the work). Read by structure,
    never by a stage's name or title. A least fixed point: a cycle of stages never winds up."""
    main, out = w.main(), set()
    while True:
        more = set()
        for n, st in enumerate(w.stages):
            if n in out or _decides(st) or st.get("only_on_fail") is True:
                continue
            raws = w.raws(n)
            if any(_persons_ask(raw) for _, raw in raws):
                continue
            nxt = set().union(set(), *(w.targets(n, raw, key) for key, raw in raws))
            ends = bool(nxt) and nxt <= {walk.OK, walk.STOP}
            if not (n not in main and nxt and nxt <= {walk.OK, walk.STOP} | out
                    or ends and not rstages[n].changes and not rstages[n].for_each):
                continue
            more.add(n)
        if not more:
            return out
        out |= more


def _orchestrator_asks(r, limit=None, depth=0):
    """Each (ask the Orchestrator may answer, the capped loop whose limit it is on, or None) a route reaches: through
    a goto's else (taken once its loop runs out) and an ask's choices that are asks."""
    if r is None or depth > MAX_DEPTH:
        return
    if r.kind == "goto":
        yield from _orchestrator_asks(r.other, r.loop if r.loop is not None else limit, depth + 1)
    elif r.kind == "ask":
        if r.orchestrator:
            yield r, limit
        for c in (r.choices or {}).values():
            yield from _orchestrator_asks(c, None, depth + 1)


def acceptance_gates(stages: list[dict], m: Matrix) -> dict[int, frozenset]:
    """{acceptance gate: the route keys that leave it not approved}: gates whose action is in the matrix's
    review-and-acceptance group, no undo stage."""
    out = {}
    for g, st in enumerate(stages):
        key = _action(st, "human_approval_action", m)
        if st.get("kind") != "gate" or st.get("only_on_fail") is True or key not in m or m[key][1] != ACCEPTANCE:
            continue
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        choices = st.get("choices") if isinstance(st.get("choices"), dict) else {}
        out[g] = frozenset(k for k in (*rs, *choices, "failed", "revise", "denied") if not _approves(stages, g, k))
    return out


def orchestrator_choice_findings(spec: dict, stages: list[dict], m: Matrix | None = None) -> list[str]:
    """Only the choices the engine lets the Orchestrator pick are held here. tamma's AskWaitOf
    (CatalogFlowPolicy.Routes.cs:451-455 at 74cb1fb) marks a choice of an ask with answers: orchestrator, not on
    needs_approval, only when KeepsGoing (:463-474; routes.keeps_going) holds: an ask, a retry, a next or a goto,
    never halt, end or escalate, a goto to an only_on_fail stage or to one that may run nothing, or a goto by a
    capped loop whose else does not keep going. Those are offered to a person only, and never flagged. Of the
    choices the Orchestrator may pick, a person's alone are:
      - a goto that resets a capped loop without a capped loop of its own (one it does not reset);
      - a goto by a loop with no max;
      - a goto or next, or the else of a goto it picks, to a stage from which the run ends well with no one asked
        (winding_stages, reaching a successful end) or goes round every acceptance gate to a successful end;
      - any choice on the ask a capped loop's else leads to: the cap is reached, and a person decides past it;
      - retry, on an ask with no choices (it offers retry and abort): it goes round with no cap."""
    try:
        rstages = [routes.Stage(s) for s in stages]
    except (ValueError, TypeError, KeyError, AttributeError):
        return []
    loops = spec.get("loops") if isinstance(spec.get("loops"), dict) else {}
    w, out = walk.Walk(stages, spec.get("outcomes")), []
    winding = winding_stages(w, rstages)
    gates = acceptance_gates(w.stages, m) if m is not None else {}
    start = w.first()
    # A stage the run can reach before it has passed an acceptance gate.
    before_gate = [bool(gates) and start is not None and w.reaches([start], n, "all", covered=dict(gates))
                   for n in range(len(w.stages))]

    def where(i: int, r) -> int:
        return (routes._index(rstages, r.target) if r.kind == "goto"
                else routes.next_normal(rstages, i) if r.kind == "next" else -1)

    def wrong_way(i: int, to: int) -> str | None:
        if not (isinstance(to, int) and 0 <= to < len(rstages)):
            return None
        # Only a way forward winds up: a choice back to this stage or an earlier one goes round again.
        if i < to and to in winding and w.reaches([to], walk.OK):
            return "ends the run"
        # A choice goes round acceptance when the stage's own way on passes a gate and the choice's does not.
        own = {t for key, raw in w.raws(i) for t in w.targets(i, raw, key, choices=False)}
        if (gates and to not in gates and before_gate[i] and not w.reaches(own, walk.OK, covered=dict(gates))
                and w.reaches([to], walk.OK, covered=dict(gates))):
            return "goes round the acceptance gate to a successful end"
        return None

    for i, st in enumerate(rstages):
        sid = name(st.id)
        for key, route in (st.routes or {}).items():
            if key == routes.NEEDS_APPROVAL:
                continue
            for ask, limit in _orchestrator_asks(route):
                head = lambda choice: f"orchestrator: {sid}: the Orchestrator may pick {name(choice)} (routes.{name(key)})"  # noqa: E731
                on_limit = limit is not None and _loop_capped(loops, limit)
                choices = ask.choices if ask.choices is not None else {routes.CHOICE_RETRY: routes.Route("retry")}
                for choice, r in choices.items():
                    if not routes.keeps_going(spec, rstages, i, r):
                        continue  # offered to a person only (KeepsGoing)
                    if on_limit:
                        out.append(f"{head(choice)} on the ask once loop {name(limit)} has run out; only a person may "
                                   "decide past a cap")
                    if ask.choices is None:
                        out.append(f"{head(choice)}: an ask with no choices offers retry, which goes round with no "
                                   "cap; only a person may")
                        continue
                    chain = r
                    while chain is not None and chain.kind in ("goto", "next"):
                        if chain.kind == "goto":
                            capped_own = _loop_capped(loops, chain.loop) and chain.loop not in (chain.reset or [])
                            caps = [x for x in chain.reset or [] if _loop_capped(loops, x)]
                            if caps and not capped_own:
                                out.append(f"{head(choice)}, which resets {', '.join(map(name, caps))} without a cap of "
                                           "its own; only a person may reset a cap")
                            if chain.loop is not None and not _loop_capped(loops, chain.loop):
                                out.append(f"{head(choice)}, which goes by loop {name(chain.loop)}, which has no max; "
                                           "only a person may go round a loop with no cap")
                        to = where(i, chain)
                        why = wrong_way(i, to)
                        if why:
                            out.append(f"{head(choice)}, which goes to {name(rstages[to].id)} and {why}; only a person may")
                        chain = chain.other if chain.kind == "goto" and chain.loop is not None else None
    return list(dict.fromkeys(out))


MAX_QUESTION = 1000  # the client's cap on a filled gate question (tamma CatalogFlowPolicy.Fill.cs MaxQuestion)
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


def _cap(field) -> int | None:
    if not isinstance(field, dict):
        return None
    if isinstance(field.get("max_chars"), int) and not isinstance(field.get("max_chars"), bool):
        return field["max_chars"]
    enum = field.get("enum")
    if isinstance(enum, list) and enum and all(isinstance(x, str) for x in enum):
        return max(map(len, enum))
    return None


def question_findings(spec: dict, stages: list[dict]) -> list[str]:
    """A gate question fits the client's cap: plain text at most MAX_QUESTION characters; a filled one at most that
    with each placeholder at its cap (max_chars, or the longest value of a report enum). It fills only a top-level
    field the step declares in output.local or report, of a step that runs on every way to the question."""
    w, out = walk.Walk(stages, spec.get("outcomes")), []
    inputs = spec.get("inputs") if isinstance(spec.get("inputs"), dict) else {}
    start = w.first()
    for g, st in enumerate(w.stages):
        q, sid = st.get("human_approval_question"), name(st.get("stage_id"))
        if isinstance(q, str):
            if len(q) > MAX_QUESTION:
                out.append(f"question: {sid}: is {len(q)} characters; the client shows at most {MAX_QUESTION}")
            continue
        if not (isinstance(q, dict) and isinstance(q.get("fill"), str)):
            continue
        text, total, ok = q["fill"], len(PLACEHOLDER.sub("", q["fill"])), True
        for path in PLACEHOLDER.findall(text):
            src, _, field = path.rpartition(".")
            if src == "input":
                cap = _cap(inputs.get(field))
                if cap is None:
                    out.append(f"question: {sid}: {{{path}}} has no cap (max_chars)")
                    ok = False
                else:
                    total += cap
                continue
            if src not in w.ids:
                continue  # tools/routes.py and tamma refuse a placeholder of no stage
            n = w.ids.index(src)
            output = w.stages[n].get("output") if isinstance(w.stages[n].get("output"), dict) else {}
            found = [part[field] for part in (output.get("local"), output.get("report"))
                     if isinstance(part, dict) and field in part and field not in ("sections", "documents")]
            if not found:
                out.append(f"question: {sid}: {{{path}}} is no top-level field of {name(src)}'s output.local or report")
                ok = False
                continue
            cap = next((c for c in map(_cap, found) if c is not None), None)
            if cap is None:
                out.append(f"question: {sid}: {{{path}}} has no cap (max_chars, or an enum in report)")
                ok = False
            else:
                total += cap
            if start is not None and st.get("only_on_fail") is not True and w.reaches([start], g, "all", covered={n: None}):
                out.append(f"question: {sid}: {{{path}}} is filled from {name(src)}, which a way to the question skips")
        if ok and total > MAX_QUESTION:
            out.append(f"question: {sid}: filled at its caps it can be {total} characters; the client shows at most {MAX_QUESTION}")
    return out


# A merge waits for the run's own pull request's checks to pass (the engine 18 delivery calls, Tam-ma/tamma#853):
# Desktop holds a merge to this at run time; the cell does not.
MERGE = ("git_action", "merge_pull_request")
OPEN_PR = ("git_action", "open_pull_request")
CHECKS_WAIT = ("tracker_action", "forge.pr.checks.wait")
# The tools that only read, for a step without read_only: one that has any other tool may change files.
READ_TOOLS = frozenset({"read", "grep", "glob", "git_read", "forge_read", "tracker_read", "web_fetch", "web_search"})


def _sends(st: dict, call: tuple[str, str], own: bool = False) -> bool:
    """The stage sends this call: as its call, or after its work unless own (the call alone counts)."""
    calls = [st["call"]] if isinstance(st.get("call"), dict) else [] if own else routes._calls_of(st)
    return any((c.get("type"), c.get("key")) == call for c in calls)


def _may_change(st: dict) -> bool:
    """The stage can push or change files: a sub-flow, an approved action, a call that changes something, or a
    step with a tool that does more than read (read_only holds a step's own turn to reading)."""
    if st.get("sub_flow") is not None or any(isinstance(st.get(f), str) and st[f].strip()
                                             for f in ("action_key", "human_approval_action") if st.get("kind") != "gate"):
        return True
    if any(c.get("changes") is True or (c.get("changes") is not False and routes._call_changes(c))
           for c in routes._calls_of(st)):
        return True
    tools = st.get("allowed_tools") if isinstance(st.get("allowed_tools"), list) else []
    return st.get("kind") in AI and st.get("read_only") is not True and any(t not in READ_TOOLS for t in tools)


def merge_findings(stages: list[dict]) -> list[str]:
    """A merge (git_action merge_pull_request) is reached only by the passed route of a wait for checks
    (tracker_action forge.pr.checks.wait) with no pr, the run's own pull request, which the run opened
    (open_pull_request: the stage ran) before it; no stage on the way from that wait to the merge can push or change files. Every
    way into the merge is held to it: checks_failed, failed and still_running lead to it only through a new wait."""
    w = walk.Walk(stages)
    merges = {n for n, st in enumerate(w.stages) if _sends(st, MERGE)}
    start = w.first()
    if not merges or start is None:
        return []
    out: list[str] = []
    # A state: (stage, why the way so far may not merge, or None when a passed wait cleared it, opened).
    first = (start, ("none",), False)
    seen, todo = {first}, [first]
    while todo:
        n, why, opened = todo.pop()
        st = w.stages[n]
        wait = _sends(st, CHECKS_WAIT, own=True)
        if wait and not opened:
            out.append(f"merge: {name(st.get('stage_id'))}: waits for checks on a way that has not opened the pull "
                       "request (open_pull_request) yet")
        for key, raw in w.raws(n, "all"):
            if wait:
                call = st["call"]
                params = call.get("params") if isinstance(call.get("params"), dict) else {}
                after = None if key == "passed" and "pr" not in params else ("pr", n) if "pr" in params else ("key", n, key)
            elif n in merges:
                after = ("none",)
            elif _may_change(st):
                after = ("change", n) if why is None or why[0] == "change" else why
            else:
                after = why
            now = opened or _sends(st, OPEN_PR)  # it ran: a pull request it could not open may be there already
            for t in w.targets(n, raw):
                if not isinstance(t, int):
                    continue
                if t in merges and after is not None:
                    out.append(_merge_why(w, t, after))
                state = (t, after, now)
                if state not in seen:
                    seen.add(state)
                    todo.append(state)
    return list(dict.fromkeys(out))


# What Desktop cannot post yet (0.1.70: tracker_action runs only `file_issue`; any other key ends
# blocked "tracker_action.unsupported"): a tracker_action key that is or stands for (TRACKER_ACTIONS) a tracker key,
# and the two forge comments sent as tracker_action.
UNSUPPORTED_POSTS = ("forge.pr.comment", "forge.pr.review.comment")
READ_BACK_TOOLS = {"tracker_read", "forge_read"}


def _unsupported(key) -> bool:
    if not isinstance(key, str) or key == "file_issue":
        return False
    return key in UNSUPPORTED_POSTS or any(a.startswith("tracker.") for a in TRACKER_ACTIONS.get(key, (key,)))


def _posts(st: dict) -> str | None:
    """The key of the post this stage's own call makes that Desktop cannot do yet, or None. Only a `call` stage is
    held to the rule; its routes are the call's."""
    call = st.get("call")
    if isinstance(call, dict) and call.get("type") == "tracker_action" and _unsupported(call.get("key")):
        return call["key"]
    return None


def _may_post(st: dict) -> bool:
    """The stage may post or read the tracker or forge back: a tracker_action call (its own or in `after`) or an
    `action_key` Desktop sends as one, a tool that writes to or reads the tracker or forge, or a sub-flow, whose steps
    this rule does not see."""
    if st.get("sub_flow") is not None:
        return True
    after = st.get("after") if isinstance(st.get("after"), list) else []
    for c in [st.get("call"), *after]:
        if isinstance(c, dict) and c.get("type") == "tracker_action" and _unsupported(c.get("key")):
            return True
    if st.get("kind") != "gate" and _unsupported(st.get("action_key")):
        return True
    tools = st.get("allowed_tools") if isinstance(st.get("allowed_tools"), list) else []
    return any(isinstance(x, str) and (x in READ_BACK_TOOLS or (x.startswith(("tracker", "forge")) and not x.endswith("_read")))
               for x in tools)


def draft_findings(stages: list[dict]) -> list[str]:
    """A post Desktop cannot make yet ends honestly: on a call stage that makes one, the blocked result goes by a plain
    goto to a later stage (the report, which keeps the exact text as a draft and says it was not posted) from which
    no way, by any route or a person's choice, reaches the post again or any stage that may post, read the tracker or
    forge back, or run a sub-flow. No ask, retry or loop on it."""
    w = walk.Walk(stages)
    out: list[str] = []
    for n, st in enumerate(w.stages):
        key = _posts(st)
        if key is None:
            continue
        sid = name(st.get("stage_id"))
        head = f"draft: {sid}: posts {name(key)}, which Desktop cannot do yet, and its blocked result "
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        if "blocked" not in rs:
            out.append(head + "has no route: route it to the report, which keeps the text as a draft")
            continue
        r = routes.parse(rs["blocked"])
        if r.kind == "invalid":
            out.append(head + "has a route this rule cannot read")
            continue
        if r.kind != "goto" or r.loop is not None or r.other is not None:
            out.append(head + "must go straight to the report by a plain goto, with no ask, retry or loop")
            continue
        if r.target not in w.ids or w.ids.index(r.target) <= n:
            out.append(head + "must go to a later stage, the report")
            continue
        t = w.ids.index(r.target)
        seen, todo = {t}, [t]
        while todo:
            x = todo.pop()
            for k, raw in w.raws(x, "all"):
                for y in w.targets(x, raw, k):
                    if isinstance(y, int) and y not in seen:
                        seen.add(y)
                        todo.append(y)
        if n in seen:
            out.append(head + f"goes to {name(r.target)}, from which a way leads back to the post")
            continue
        bad = next((x for x in sorted(seen) if _may_post(w.stages[x])), None)
        if bad is not None:
            what = name(r.target) if bad == t else f"{name(r.target)}, from which a way reaches {name(w.ids[bad])},"
            out.append(head + f"goes to {what} which may post, read back or run a sub-flow; it goes to the report")
    return out


def _merge_why(w: walk.Walk, m: int, why: tuple) -> str:
    sid = lambda n: name(w.stages[n].get("stage_id"))  # noqa: E731
    head = f"merge: {sid(m)}: "
    if why[0] == "key":
        return head + f"{sid(why[1])}'s {why[2]} leads to it with no new wait for checks between: only passed may"
    if why[0] == "pr":
        return head + (f"the wait at {sid(why[1])} names a pr; only a wait for the run's own pull request (no pr) "
                       "may lead to the merge")
    if why[0] == "change":
        return head + f"{sid(why[1])} can push or change files after the wait for checks and before the merge"
    return head + "a way reaches it with no wait for the run's own pull request's checks before it"


def brain_route(stages: list[dict], i: int) -> str | None:
    """A stage's own Full on_fail, as #792 reads it: None when good, "none" when there is none, else why it is wrong.
    A routed version's failure route to an undo stage counts as its on_fail (fail_route)."""
    st, ids = stages[i], [s.get("stage_id") for s in stages]
    route = fail_route(stages, i)
    if route is None:
        return "none"
    if st.get("only_on_fail") is True:
        return "an undo stage has no on_fail; a failed undo stops the run"
    if not (isinstance(route, dict) and set(route) == {"goto"}):
        return "its on_fail is not {\"goto\": <stage>}, the only form Full has"
    to = route["goto"]
    if to not in ids:
        return "its on_fail.goto names no stage"
    if ids.index(to) <= i:
        return f"its on_fail.goto goes back to {at(ids.index(to))}; a failure route goes forward"
    if stages[ids.index(to)].get("only_on_fail") is not True:
        return f"its on_fail.goto goes to {at(ids.index(to))}, which is not an undo stage (only_on_fail)"
    return None


def route_findings(stages: list[dict]) -> list[str]:
    """Every route of a Full flow, as Tam-ma/tamma#792's ValidateOnFail checks them (CatalogFlowPolicy.cs)."""
    out, ids = [], [s.get("stage_id") for s in stages]
    undo = [s.get("only_on_fail") is True for s in stages]
    targets = set()
    for i, st in enumerate(stages):
        sid = name(st.get("stage_id"))
        why = brain_route(stages, i)
        if why not in (None, "none"):
            out.append(f"failure: {sid}: {why}")
        elif why is None:
            targets.add(ids.index(fail_route(stages, i)["goto"]))
        targets.update(ids.index(r["goto"]) for r in undo_routes(stages, i))
        revise = st.get("on_revise_stage")
        if revise in ids and undo[ids.index(revise)] != undo[i]:
            out.append(f"failure: {sid}: its on_revise_stage crosses between normal and undo stages")
    for i in range(len(stages)):
        if not undo[i]:
            continue
        first = i
        while first > 0 and undo[first - 1] and first not in targets:
            first -= 1
        if first not in targets:
            out.append(f"failure: {name(stages[i].get('stage_id'))}: an undo stage no on_fail leads to")
    if stages and all(undo):
        out.append("failure: the flow is only undo stages; it needs one that runs when nothing failed")
    return out


def undo_block(stages: list[dict], i: int) -> int:
    """The index of the first stage of the run of only_on_fail stages that stage i is in."""
    while i > 0 and stages[i - 1].get("only_on_fail") is True:
        i -= 1
    return i


def undo_findings(stages: list[dict], m: Matrix) -> tuple[list[str], list[str]]:
    """Full's undo stages (engine 4), and the bookkeeping steps whose pending approval now ends the run."""
    out, warn, gated = [], [], set()
    ids = [s.get("stage_id") for s in stages]
    for i, st in enumerate(stages):
        sid, undo = name(st.get("stage_id")), st.get("only_on_fail") is True
        for read in st.get("reads_stages") or [] if isinstance(st.get("reads_stages"), list) else []:
            j = ids.index(read) if read in ids else -1
            if j >= 0 and stages[j].get("only_on_fail") is True:
                if not undo:
                    out.append(f"failure: {sid}: its reads_stages names {at(j)}, which runs only after a failure")
                elif undo_block(stages, j) != undo_block(stages, i):
                    out.append(f"failure: {sid}: its reads_stages names {at(j)}, which belongs to another undo")
        if undo and st.get("action_key") and st.get("proof_kind") != "action_done":
            out.append(f"failure: {sid}: our standard gives an undo stage with an action proof_kind action_done (the "
                       "engine counts its action only when done either way)")
        key = m.canon(st.get("action_key"))
        if st.get("kind") == "bookkeeping" and key in m and m.asks(key) and key not in gated:
            # Engine 4 ends the run when an action comes back still needing approval. The stage's own approval is
            # asked on the server; whether Desktop then runs it unasked is Desktop's own dial.
            warn.append(f"approval: {sid}: does {name(key)}, which Desktop asks approval for at run time, with no earlier "
                        "gate for it; an answer still needing approval now ends the run")
        if st.get("kind") == "gate" and st.get("human_approval_action"):
            gated.add(m.canon(st["human_approval_action"]))
    return out, warn


def calls_only(stage: dict) -> bool:
    """A stage that only calls a sub-flow (its `sub_flow` key): it runs no step of its own, so it states no proof_kind
    or acceptance_checks; the sub-flow's own steps do."""
    return "sub_flow" in stage


def brain_findings(doc: dict, m: Matrix, steps: dict | None = None,
                   subs: dict | None = None) -> tuple[list[str], list[str]]:
    """(failures, warnings) of a Brain catalog flow: every catalog spec it has, in customProperties or on an
    InitCatalogFlow activity (tools/features.py reads both, as tamma does). One that is not valid JSON is left to
    approvals.py. `subs`: sub_flow_changes for this version; without it every sub-flow call counts as a change."""
    out, warn, done = [], [], set()
    steps = repository_steps(doc) if steps is None else steps
    for spec in catalog_specs(doc):
        if not isinstance(spec.get("stages"), list):
            continue
        more, also, did = spec_findings(spec, m, steps, subs)
        out += [f for f in more if f not in out]
        warn += [w for w in also if w not in warn]
        done |= did
    if not any(isinstance(spec.get("stages"), list) for spec in catalog_specs(doc)):
        return [], []
    for verb in dict.fromkeys(promises(doc.get("name")) + promises(doc.get("description"))):
        if not keeps(verb, done):
            out.append(f"promises: the flow's name or description promises to {verb}, and no step does it")
    return out, warn


WALKER_UNREADABLE = "its shape is not one this rule can read"


def walker_rule(rule_: str, run) -> list[str]:
    """A walker rule's findings; one problem of its own, never a crash, when the spec's shape is one it cannot read.
    Named as of no stage ("spec"), so a published version that has it is listed like any other finding."""
    try:
        return run()
    except (AttributeError, TypeError, KeyError, ValueError, IndexError, RecursionError):
        return [f"{rule_}: spec: {WALKER_UNREADABLE}"]


def spec_findings(spec: dict, m: Matrix, steps: dict | None = None,
                  subs: dict | None = None) -> tuple[list[str], list[str], set[str]]:
    """(failures, warnings, the actions its success path does) of one catalog spec, with its version's procedure
    facts."""
    stages = marked([s for s in spec["stages"] if isinstance(s, dict)], steps or {})
    ids = [s.get("stage_id") for s in stages]
    out, warn = [], []
    normal = [s.get("only_on_fail") is not True for s in stages]  # an undo stage never runs in a run that went well
    runs = procedure_runs(stages, m, spec.get("outcomes"))
    for i, st in enumerate(stages):
        sid, kind = name(st.get("stage_id")), st.get("kind")
        before = [s for j, s in enumerate(stages[:i]) if normal[j]]
        later = [s for j, s in enumerate(stages) if j > i and normal[j]]
        acts = all_actions(st, m)
        for key in sorted(k for k in does(st, m) if k in m and outside(k, m)):
            if not understood(before, key, m):
                out.append(f"understand: {sid}: does {name(key)} with no earlier step that reads its target ({target(key, m)})")
        if normal[i]:  # an undo stage's evidence is its own action done (see undo_findings)
            # A delivery call (push, pull request, merge) is checked whatever its action's level.
            for key in sorted(k for k in acts if acting(k, m) or delivery_key(st)):
                if not verified(later, key, m, st):
                    out.append(f"verify: {sid}: does {name(key)} with no later step that reads its target ({target(key, m)})")
        if normal[i] and any(prod(k, m) for k in does(st, m) if k in m) and brain_route(stages, i) == "none":
            warn.append(f"failure: {sid}: changes production, data, access, money or releases; with no on_fail "
                        "a failed stage retries and escalates (needs the on-fail feature)")
        if kind == "work" and not st.get("proof_kind") and not calls_only(st):
            out.append(f"result: {sid}: has no proof_kind (what it produces)")
        if kind in AI and not calls_only(st):
            out += check_findings(st, sid)
        if kind in AI:
            out += step_promises(st, sid, acts | runs.get(i, set()),
                                 approvals_named=bool(said(st)) and not st.get("human_approval_action") and not does(st, m)
                                 and not runs.get(i))
    more, also = undo_findings(stages, m)
    out, warn = out + route_findings(stages) + more, warn + also
    out += brain_reach_findings(stages)
    outcomes = spec.get("outcomes")
    for rule_, run in (("stops", lambda: stops_findings(stages, m)),
                       ("acceptance", lambda: acceptance_findings(stages, m, outcomes, subs)),
                       ("question", lambda: question_findings(spec, stages)),
                       ("nothing", lambda: nothing_findings(stages, m, outcomes, subs)),
                       ("unknown", lambda: unknown_findings(stages)),
                       ("orchestrator", lambda: orchestrator_choice_findings(spec, stages, m)),
                       ("merge", lambda: merge_findings(stages)),
                       ("draft", lambda: draft_findings(stages))):
        out += walker_rule(rule_, run)
    for i, st in enumerate(stages):
        if st.get("kind") in AI and not calls_only(st):
            out += read_tool_findings(st.get("brief"), st.get("allowed_tools"), at(i), "brief", given=bool(st.get("reads_stages")))
    out += handed_findings(stages)
    # Only the success path keeps a promise: an undo stage runs only after something failed.
    done = set().union(set(), *(all_actions(s, m) | called(s, m) | runs.get(j, set())
                                for j, s in enumerate(stages) if normal[j]))
    return out, warn, done


def check_findings(st: dict, sid: str) -> list[str]:
    """A step's acceptance checks: there, and saying more than one word or the step's own title."""
    c = st.get("acceptance_checks")
    real = [x.strip() for x in c if isinstance(x, str) and x.strip()] if isinstance(c, list) else []
    if not real:
        return [f"result: {sid}: has no acceptance_checks (what counts as done)"]
    title = norm(st.get("title"))
    if all(len(x.split()) < 2 or norm(x) == title for x in real):
        return [f"result: {sid}: its acceptance_checks say nothing: one word, or the step's title again"]
    return []


def norm(text) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower())) if isinstance(text, str) else ""


def step_promises(st: dict, sid: str, actions: set[str], approvals_named: bool) -> list[str]:
    """An effect of PROMISES a step says it causes and none of its own actions does. Whether a step changes anything
    is decided by its actions and tools alone, never by other words of its title: a step whose only output is a
    document changes nothing."""
    if approvals_named:
        return []  # tools/approvals.py already names this step for its wording
    said_ = dict.fromkeys(promises(st.get("title")) + promises(st.get("brief")))
    return [f"promises: {sid}: says it will {verb}, and none of its own actions does it"
            for verb in said_ if not keeps(verb, actions)]


def lite_actions(stage: dict) -> set[str]:
    return {LITE_GIT[c["action_key"]] for c in stage.get("exact_calls") or []
            if isinstance(c, dict) and c.get("type") == "git_action" and c.get("action_key") in LITE_GIT}


# Lite playbooks whose gateway takes a receipt of status, the typed triage decision and the role alone and refuses one
# with documents, notes or actions (tamma-brain, triage.rs check_step_receipt): that decision is what it checks.
TYPED_RECEIPTS = frozenset({"lite-triage"})


def lite_produces(stage: dict) -> bool:
    req = stage.get("requires") if isinstance(stage.get("requires"), dict) else {}
    if req.get("documents") or req.get("tests_pass") or req.get("lint_pass"):
        return True
    if stage.get("kind") in ("fanout",) and stage.get("spawn"):
        return True
    return bool(lite_actions(stage)) or any(isinstance(c, dict) and c.get("type") == "verify_gate"
                                            for c in stage.get("exact_calls") or [])


def lite_findings(doc: dict, m: Matrix) -> tuple[list[str], list[str]]:
    """(failures, warnings) of a Lite pack. Lite's actions today are git actions on the repository only, so the
    understand and failure rules have nothing to look at there until a playbook gets an outside action, and verify
    leaves Lite out (see the module's notes)."""
    out, warn = [], []
    for k, w in enumerate(x for x in doc.get("workflows") or [] if isinstance(x, dict)):
        out += lite_reach_findings(w, k)
        for i, st in enumerate(s for s in w.get("stages") or [] if isinstance(s, dict)):
            turns = [c for c in st.get("exact_calls") or [] if isinstance(c, dict) and c.get("type") == "provider_turn"]
            if turns or not st.get("exact_calls"):  # without exact_calls a stage gets its role's default tools
                tools = [t for c in turns for t in c.get("allowed_tools") or []]  # none of them reads a remote
                out += read_tool_findings(st.get("template"), tools, f"playbook {k + 1}, {at(i)}", "template",
                                          given=bool(re.search(r"\{\{\s*prior\.", st.get("template") or "")))
    for w in doc.get("workflows") or []:
        wid = name(w.get("workflow_id"))
        stages = [s for s in w.get("stages") or [] if isinstance(s, dict)]
        ids = [s.get("stage_id") for s in stages]
        for i, st in enumerate(stages):
            sid = f"{wid}/{name(st.get('stage_id'))}"
            acts = {k for k in lite_actions(st) if k in m and outside(k, m)}
            for key in sorted(acts):
                if not understood(stages[:i], key, m):
                    out.append(f"understand: {sid}: does {name(key)} with no earlier step that reads its target ({target(key, m)})")
                if prod(key, m) and (why := failure_route(st, ids, i)):
                    out.append(f"failure: {sid}: {why}")
            out += check_findings(st, sid)
            if wid not in TYPED_RECEIPTS and not lite_produces(st):
                out.append(f"result: {sid}: names no product the engine checks (requires.documents, tests_pass, "
                           "lint_pass, a verify gate, spawned children or a changing git action)")
            turns = [c for c in st.get("exact_calls") or [] if isinstance(c, dict) and c.get("type") == "provider_turn"]
            if turns or st.get("kind") == "deliver":
                # Only the title: a template is a prompt, and approvals.py already names an AI turn that starts so.
                out += step_promises({"title": st.get("title")}, sid, lite_actions(st),
                                     approvals_named=st.get("kind") != "deliver" and bool(turns) and bool(said(st)))
        done = set().union(*(lite_actions(s) for s in stages)) if stages else set()
        for verb in promises(w.get("title")):
            if not keeps(verb, done):
                out.append(f"promises: {wid}: its title promises to {verb}, and no stage does it")
    return out, warn


def findings(tier: str, doc: dict, m: Matrix, steps: dict | None = None,
             subs: dict | None = None) -> tuple[list[str], list[str]]:
    """(failures, warnings) of one flow file of a tier; a Brain version's with its procedure facts (procedure-steps.json
    when not given) and what its sub-flows change (sub_flow_changes)."""
    if tier == "brain":
        return brain_findings(doc, m, steps, subs)
    if tier == "lite":
        return lite_findings(doc, m)
    if tier in ("shared", "local"):
        return handed_findings(doc.get("stages")), []
    return [], []
