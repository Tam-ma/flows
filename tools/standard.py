"""The parts of the detail standard a rule can check, for a Brain flow's catalog stages and a Lite playbook's stages.

The owner's standard asks each flow to understand what it works on before acting, verify what it did, handle
failure, say what each step produces and when it is done, and do everything it promises. A rule cannot judge how
well a step does any of that; it can see whether the step is there. Five rules, named in every finding:

understand  A step that changes something outside the repository (an action that acts on the world, per
            tools/approvals.py, in deploy control or secrets, or of the deploy, infra, dns, db, access, secret,
            cert, host, flag, env, cloud, billing or purchase families, or that releases, publishes or sends)
            has an earlier step that identifies and reads that target: an AI step with a tool that reads it
            (cloud, db, env, storage, logs; the forge or the web for a release; the tracker, the forge or
            messages for a send), a step whose id says it identifies or inspects (understand, identify, inventory,
            discover, snapshot, preflight, baseline, inspect, survey, profile, assess), or a called sub-flow whose id
            starts with understand or preflight.
verify      Each such step, except a send (its receipt is the evidence) or an undo stage, has a later AI step that
            checks the result: one whose id or title says it verifies, or with a tool that reads the target. Undo
            stages (`only_on_fail`) do not count as understanding or verifying a run that went well: it skips them.
failure     Each such step that changes production, data, access, money or releases has a failure route: an
            `on_fail` that goes forward to an existing stage, or halts or escalates. Full has no on_fail yet: a
            failed stage there uses its retries and escalates, which the rule accepts and reports as a warning
            that needs the on-fail feature. An undo stage (`only_on_fail`) needs none: its failure stops the run.
            Full's on_fail (engine 4) is only {"goto": a later only_on_fail stage}. An undo stage has no on_fail,
            reads no undo stage of another undo (nor does a normal stage read one), and an undo stage with an
            action_key has proof_kind action_done: the engine counts it only when the action is done.
approval    A warning, for Full: a bookkeeping step whose action Desktop asks approval for at run time and that no
            earlier gate approves. From engine 4 an action that comes back still needing approval ends the run.
result      Each step says what it produces and what counts as done, in fields the products already read:
            Full work steps a `proof_kind` and `acceptance_checks`, review votes `acceptance_checks`; Lite stages
            `acceptance_checks`, and a product: `requires.documents`, `tests_pass`/`lint_pass`, a verify gate or a
            changing git action. A gate's product is its decision and a bookkeeping step's is its action receipt.
promises    Every effect the flow promises has a step that can cause it. The flow's name or description, or the
            start of a step's title or of a sentence of its brief, promising to open a pull request, merge,
            publish, release, send or post, file an issue, deploy, roll back, rotate, renew, push or tag: then
            some step does that action (the flow) or the step itself does it (the step). This adds to
            tools/approvals.py's wording rule, which already fails an unapproved AI step that starts with an
            acting verb; a step that rule names is not named again here.

Findings name the rule, stage ids, action keys and verbs from the fixed lists here, never other text from a file.
"""
from __future__ import annotations

import re

from approvals import DIAL, Matrix, catalog_spec, does, name, said

OUTSIDE_GROUPS = {"deploy-control", "secrets"}
OUTSIDE_FAMILIES = {"deploy", "infra", "dns", "db", "access", "secret", "cert", "host", "flag", "env", "cloud",
                    "billing", "purchase"}
OUTSIDE_WORDS = {"release", "publish", "send"}
PROD_WORDS = {"production", "release", "publish", "access", "billing", "purchase", "secret", "dns", "cert", "host",
              "infra", "db", "flag"}
# Words of a stage id or title, matched at the start of a word ("provenance" is no proof).
UNDERSTANDS = re.compile(r"(?<![a-z])(understand|identif|inventor|discover|snapshot|preflight|baseline|inspect|survey|"
                         r"profil|assess|current)", re.I)
VERIFIES = re.compile(r"(?<![a-z])(verif|confirm|check|validat|smoke|prove(?![a-z])|proof|health|probe|monitor|watch|assert)", re.I)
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
# A change a step's title can promise that a step with only read tools cannot make. "Write" and "record" are left
# out: a step writes its report as its output.
CHANGES = re.compile(r"(updates?|apply|applies|creates?|closes?|stores?|commits?|triggers?|deletes?|prunes?|removes?|"
                     r"tears? down|archives?|labels?|assigns?|schedules?|enables?|disables?|turns? (on|off)|configures?|"
                     r"installs?|patch(es)?|upgrades?|migrates?|restarts?|revokes?|grants?|provisions?|rotates?)\b")
HARNESS_READS = {"read", "grep", "glob", "read_file", "search"}
# What a Lite git action does, in the same terms.
LITE_GIT = {"push": "git.push", "open_pull_request": "forge.pr.create", "merge": "git.merge.local", "commit": "git.commit"}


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


def sends(key: str, m: Matrix) -> bool:
    return m[key][1] == "external-comms" or "send" in segs(key)


def reads_for(key: str, m: Matrix):
    """Which read actions read the target of an outside action."""
    if sends(key, m):
        return lambda r: segs(r)[0] in ("tracker", "forge", "message", "thread")
    if {"release", "publish"} & set(segs(key)):
        return lambda r: segs(r)[0] in ("forge", "web") or r == "git.read"
    return lambda r: segs(r)[0] in ("cloud", "db", "env", "storage") or r == "data.read.logs"


def reads(stage: dict, m: Matrix) -> set[str]:
    """The read actions an AI stage's tools do."""
    if stage.get("kind") not in AI:
        return set()
    keys = {m.tool(t) for t in stage.get("allowed_tools") or [] if isinstance(t, str)}
    return {k for k in keys if k and ({"read", "observe"} & set(segs(k)) or k in ("web.fetch", "web.search"))}


def all_actions(stage: dict, m: Matrix) -> set[str]:
    """Every action a Brain stage can do, acting on the world or not."""
    if stage.get("kind") == "bookkeeping":
        return {m.canon(stage["action_key"])} if isinstance(stage.get("action_key"), str) else set()
    if stage.get("kind") in AI:
        return {k for k in map(m.tool, stage.get("allowed_tools") or []) if k}
    return set()


def words(stage: dict) -> str:
    return " ".join(x for x in (stage.get("stage_id"), stage.get("title")) if isinstance(x, str))


def calls(stage: dict) -> list[str]:
    """Sub-flows a stage starts: Full's coming `sub_flow`, Lite's `spawn`."""
    sub = stage.get("sub_flow")
    out = [sub.get("workflow_id")] if isinstance(sub, dict) else []
    return out + [s.get("workflow_id") for s in stage.get("spawn") or [] if isinstance(s, dict)]


def understood(before: list[dict], key: str, m: Matrix) -> bool:
    target = reads_for(key, m)
    for st in before:
        if any(target(r) for r in reads(st, m)) or UNDERSTANDS.search(str(st.get("stage_id") or "")):
            return True
        if any(isinstance(c, str) and SUBFLOW.fullmatch(c) for c in calls(st)):
            return True
    return False


def verified(after: list[dict], key: str, m: Matrix) -> bool:
    target = reads_for(key, m)
    return any(st.get("kind") in AI and (VERIFIES.search(words(st)) or any(target(r) for r in reads(st, m)))
               for st in after)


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


def failure_route(stage: dict, ids: list[str], i: int) -> str | None:
    """None when a Lite stage has a good failure route, else why not ("none" when it has no on_fail at all)."""
    route = stage.get("on_fail")
    if route is None:
        return "none"
    if route in ("halt", "escalate"):
        return None
    if isinstance(route, dict) and set(route) == {"goto"}:
        to = route["goto"]
        if to not in ids:
            return f"its on_fail goes to {name(to)}, which is no stage"
        if ids.index(to) <= i:
            return f"its on_fail goes back to {name(to)}; a failure route goes forward"
        return None
    after = stage.get("on_exhausted")
    if route == "retry" and (after in ("halt", "escalate") or isinstance(after, dict) and set(after) == {"goto"}):
        return failure_route({**stage, "on_fail": after, "on_exhausted": None}, ids, i)
    return "its on_fail neither stops, escalates nor goes to an undo stage"


def brain_route(stages: list[dict], i: int) -> str | None:
    """Full's on_fail (engine 4, Tam-ma/tamma#792) is only {"goto": a later only_on_fail stage}; without it a stage that
    fails for good escalates. None when the route is good, "none" when there is none, else why it is wrong."""
    route, ids = stages[i].get("on_fail"), [s.get("stage_id") for s in stages]
    if route is None:
        return "none"
    if not (isinstance(route, dict) and set(route) == {"goto"}):
        return "its on_fail is not {\"goto\": <stage>}, the only form Full has"
    to = route["goto"]
    if to not in ids:
        return f"its on_fail goes to {name(to)}, which is no stage"
    if ids.index(to) <= i:
        return f"its on_fail goes back to {name(to)}; a failure route goes forward"
    if stages[ids.index(to)].get("only_on_fail") is not True:
        return f"its on_fail goes to {name(to)}, which is not an undo stage (only_on_fail)"
    return None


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
        if undo and st.get("on_fail") is not None:
            out.append(f"failure: {sid}: an undo stage has no on_fail; a failed undo stops the run")
        for read in st.get("reads_stages") or [] if isinstance(st.get("reads_stages"), list) else []:
            j = ids.index(read) if read in ids else -1
            if j >= 0 and stages[j].get("only_on_fail") is True:
                if not undo:
                    out.append(f"failure: {sid}: reads {name(read)}, which runs only after a failure")
                elif undo_block(stages, j) != undo_block(stages, i):
                    out.append(f"failure: {sid}: reads {name(read)}, which belongs to another undo")
        if undo and st.get("action_key") and st.get("proof_kind") != "action_done":
            out.append(f"failure: {sid}: an undo stage with an action counts only when the action is done; its "
                       "proof_kind is action_done")
        key = m.canon(st.get("action_key"))
        if st.get("kind") == "bookkeeping" and key in m and m.asks(key) and key not in gated:
            # Engine 4 ends the run when an action comes back still needing approval. The stage's own approval is
            # asked on the server; whether Desktop then runs it unasked is Desktop's own dial.
            warn.append(f"approval: {sid}: does {name(key)}, which Desktop asks approval for at run time, with no earlier "
                        "gate for it; an answer still needing approval now ends the run")
        if st.get("kind") == "gate" and st.get("human_approval_action"):
            gated.add(m.canon(st["human_approval_action"]))
    return out, warn


def brain_findings(doc: dict, m: Matrix) -> tuple[list[str], list[str]]:
    """(failures, warnings) of a Brain catalog flow."""
    try:
        spec = catalog_spec(doc)
    except ValueError:
        return [], []  # approvals.py names it
    if not isinstance(spec, dict) or not isinstance(spec.get("stages"), list):
        return [], []
    stages = [s for s in spec["stages"] if isinstance(s, dict)]
    ids = [s.get("stage_id") for s in stages]
    out, warn = [], []
    normal = [s.get("only_on_fail") is not True for s in stages]  # an undo stage never runs in a run that went well
    for i, st in enumerate(stages):
        sid, kind = name(st.get("stage_id")), st.get("kind")
        before = [s for j, s in enumerate(stages[:i]) if normal[j]]
        for key in sorted(k for k in does(st, m) if k in m and outside(k, m)):
            if not understood(before, key, m):
                out.append(f"understand: {sid}: does {name(key)} with no earlier step that identifies and reads its target")
            # An undo stage's evidence is its own action_done (see undo_findings).
            if normal[i] and not sends(key, m) and not verified([s for j, s in enumerate(stages) if j > i and normal[j]], key, m):
                out.append(f"verify: {sid}: does {name(key)} with no later step that verifies the result")
        if any(prod(k, m) for k in does(st, m) if k in m) and st.get("only_on_fail") is not True:  # an undo stops
            why = brain_route(stages, i)
            if why == "none":
                warn.append(f"failure: {sid}: changes production, data, access, money or releases; with no on_fail "
                            "a failed stage retries and escalates (needs the on-fail feature)")
            elif why:
                out.append(f"failure: {sid}: {why}")
        if kind == "work" and not st.get("proof_kind"):
            out.append(f"result: {sid}: has no proof_kind (what it produces)")
        if kind in AI and not checks(st):
            out.append(f"result: {sid}: has no acceptance_checks (what counts as done)")
        if kind in AI:
            out += step_promises(st, sid, all_actions(st, m), st.get("allowed_tools") or [], m=m,
                                 approvals_named=bool(said(st)) and not st.get("human_approval_action") and not does(st, m))
    more, also = undo_findings(stages, m)
    out, warn = out + more, warn + also
    done = set().union(*(all_actions(s, m) for s in stages)) if stages else set()
    for verb in dict.fromkeys(promises(doc.get("name")) + promises(doc.get("description"))):
        if not keeps(verb, done):
            out.append(f"promises: the flow's name or description promises to {verb}, and no step does it")
    return out, warn


def checks(stage: dict) -> bool:
    c = stage.get("acceptance_checks")
    return isinstance(c, list) and any(isinstance(x, str) and x.strip() for x in c)


def step_promises(st: dict, sid: str, actions: set[str], tools: list, approvals_named: bool, m: Matrix) -> list[str]:
    """What a step says it does and cannot: an effect of PROMISES none of its actions has, or a change while every
    tool it has only reads."""
    if approvals_named:
        return []  # tools/approvals.py already names this step for its wording
    said_ = dict.fromkeys(promises(st.get("title")) + promises(st.get("brief")))
    out = [f"promises: {sid}: says it will {verb}, and none of its own actions does it"
           for verb in said_ if not keeps(verb, actions)]
    first = clauses(st["title"])[:1] if isinstance(st.get("title"), str) else []
    change = next((c for c in first if not NEGATED.search(c) and CHANGES.match(c)), None)
    if not out and change and tools and all(t in HARNESS_READS or reads({"kind": "work", "allowed_tools": [t]}, m)
                                            for t in tools):
        out.append(f"promises: {sid}: its title says it will {CHANGES.match(change)[1]}, and every tool it has only reads")
    return out


def lite_actions(stage: dict) -> set[str]:
    return {LITE_GIT[c["action_key"]] for c in stage.get("exact_calls") or []
            if isinstance(c, dict) and c.get("type") == "git_action" and c.get("action_key") in LITE_GIT}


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
    understand, verify and failure rules have nothing to look at there until a playbook gets an outside action."""
    out, warn = [], []
    for w in doc.get("workflows") or []:
        wid = name(w.get("workflow_id"))
        stages = [s for s in w.get("stages") or [] if isinstance(s, dict)]
        ids = [s.get("stage_id") for s in stages]
        for i, st in enumerate(stages):
            sid = f"{wid}/{name(st.get('stage_id'))}"
            acts = {k for k in lite_actions(st) if k in m and outside(k, m)}
            for key in sorted(acts):
                if not understood(stages[:i], key, m):
                    out.append(f"understand: {sid}: does {name(key)} with no earlier step that identifies and reads its target")
                if not sends(key, m) and not verified(stages[i + 1:], key, m):
                    out.append(f"verify: {sid}: does {name(key)} with no later step that verifies the result")
                if prod(key, m) and (why := failure_route(st, ids, i)):
                    out.append(f"failure: {sid}: {why}")
            if not checks(st):
                out.append(f"result: {sid}: has no acceptance_checks (what counts as done)")
            if not lite_produces(st):
                # A warning: a Lite turn's text output is a product too, and its template (which no rule reads) may
                # name it. Declaring it lets the engine check it.
                warn.append(f"result: {sid}: names no product the engine checks (requires.documents, tests_pass, "
                            "lint_pass, a verify gate or a changing git action)")
            turns = [c for c in st.get("exact_calls") or [] if isinstance(c, dict) and c.get("type") == "provider_turn"]
            if turns or st.get("kind") == "deliver":
                tools = [t for c in turns for t in c.get("allowed_tools") or []]
                # Only the title: a template is a prompt, and approvals.py already names an AI turn that starts so.
                out += step_promises({"title": st.get("title")}, sid, lite_actions(st), tools, m=m,
                                     approvals_named=st.get("kind") != "deliver" and bool(turns) and bool(said(st)))
        done = set().union(*(lite_actions(s) for s in stages)) if stages else set()
        for verb in promises(w.get("title")):
            if not keeps(verb, done):
                out.append(f"promises: {wid}: its title promises to {verb}, and no stage does it")
    return out, warn


def findings(tier: str, doc: dict, m: Matrix) -> tuple[list[str], list[str]]:
    """(failures, warnings) of one flow file of a tier."""
    if tier == "brain":
        return brain_findings(doc, m)
    if tier == "lite":
        return lite_findings(doc, m)
    return [], []
