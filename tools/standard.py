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
            the forge after a merge or a push, the tracker, the forge or the messages after a send. Undo stages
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

Brain specs are read wherever tamma reads them: customProperties["tamma:catalogSpec"] and an InitCatalogFlow
activity's specJson (tools/features.py's catalog_specs).

Findings name the rule, the stage's own id, field names, action keys and verbs from the fixed lists here, never other
text from a file. A stage that a route or a read names is given by its position ("stage 3"), not by what the file
wrote there.
"""
from __future__ import annotations

import re

from approvals import DIAL, Matrix, does, name, said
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
# Desktop runs it itself, and it counts only when its receipt says done (tamma's "only done is done"), so it needs no
# later step to verify it as an action a model says it did does.
GIT_ACTIONS = {"commit": "git.commit", "push": "git.push", "open_pull_request": "forge.pr.create",
               "merge": "forge.pr.merge.default"}


def call_action(call) -> str | None:
    if not isinstance(call, dict) or not isinstance(call.get("key"), str):
        return None
    if call.get("type") == "git_action":
        return GIT_ACTIONS.get(call["key"])
    return call["key"] if call.get("type") == "tracker_action" else None


def called(stage: dict, m: Matrix) -> set[str]:
    """The action a bookkeeping stage's call does, for the flow's promises."""
    key = call_action(stage.get("call")) if stage.get("kind") == "bookkeeping" else None
    return {m.canon(key)} if key else set()


def all_actions(stage: dict, m: Matrix) -> set[str]:
    """Every action a Brain stage can do, acting on the world or not."""
    if stage.get("kind") == "bookkeeping":
        return {m.canon(stage["action_key"])} if isinstance(stage.get("action_key"), str) else set()
    if stage.get("kind") in AI:
        return {k for k in map(m.tool, stage.get("allowed_tools") or []) if k}
    return set()


def calls(stage: dict) -> list[str]:
    """Sub-flows a stage starts: Full's coming `sub_flow`, Lite's `spawn`."""
    sub = stage.get("sub_flow")
    out = [sub.get("workflow_id")] if isinstance(sub, dict) else []
    return out + [s.get("workflow_id") for s in stage.get("spawn") or [] if isinstance(s, dict)]


def understood(before: list[dict], key: str, m: Matrix) -> bool:
    kind = target(key, m)
    return any(any(reads_target(kind, r, False) for r in reads(st, m))
               or any(isinstance(c, str) and SUBFLOW.fullmatch(c) for c in calls(st)) for st in before)


def verified(after: list[dict], key: str, m: Matrix) -> bool:
    kind = target(key, m)
    return any(reads_target(kind, r, True) for st in after for r in reads(st, m))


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


def brain_route(stages: list[dict], i: int) -> str | None:
    """A stage's own Full on_fail, as #792 reads it: None when good, "none" when there is none, else why it is wrong."""
    st, ids = stages[i], [s.get("stage_id") for s in stages]
    route = st.get("on_fail")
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
            targets.add(ids.index(st["on_fail"]["goto"]))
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


def brain_findings(doc: dict, m: Matrix) -> tuple[list[str], list[str]]:
    """(failures, warnings) of a Brain catalog flow: every catalog spec it has, in customProperties or on an
    InitCatalogFlow activity (tools/features.py reads both, as tamma does). One that is not valid JSON is left to
    approvals.py."""
    out, warn, done = [], [], set()
    for spec in catalog_specs(doc):
        if not isinstance(spec.get("stages"), list):
            continue
        more, also, did = spec_findings(spec, m)
        out += [f for f in more if f not in out]
        warn += [w for w in also if w not in warn]
        done |= did
    if not any(isinstance(spec.get("stages"), list) for spec in catalog_specs(doc)):
        return [], []
    for verb in dict.fromkeys(promises(doc.get("name")) + promises(doc.get("description"))):
        if not keeps(verb, done):
            out.append(f"promises: the flow's name or description promises to {verb}, and no step does it")
    return out, warn


def spec_findings(spec: dict, m: Matrix) -> tuple[list[str], list[str], set[str]]:
    """(failures, warnings, the actions its success path does) of one catalog spec."""
    stages = [s for s in spec["stages"] if isinstance(s, dict)]
    ids = [s.get("stage_id") for s in stages]
    out, warn = [], []
    normal = [s.get("only_on_fail") is not True for s in stages]  # an undo stage never runs in a run that went well
    for i, st in enumerate(stages):
        sid, kind = name(st.get("stage_id")), st.get("kind")
        before = [s for j, s in enumerate(stages[:i]) if normal[j]]
        later = [s for j, s in enumerate(stages) if j > i and normal[j]]
        acts = all_actions(st, m)
        for key in sorted(k for k in does(st, m) if k in m and outside(k, m)):
            if not understood(before, key, m):
                out.append(f"understand: {sid}: does {name(key)} with no earlier step that reads its target ({target(key, m)})")
        if normal[i]:  # an undo stage's evidence is its own action done (see undo_findings)
            for key in sorted(k for k in acts if acting(k, m)):
                if not verified(later, key, m):
                    out.append(f"verify: {sid}: does {name(key)} with no later step that reads its target ({target(key, m)})")
        if normal[i] and any(prod(k, m) for k in does(st, m) if k in m) and brain_route(stages, i) == "none":
            warn.append(f"failure: {sid}: changes production, data, access, money or releases; with no on_fail "
                        "a failed stage retries and escalates (needs the on-fail feature)")
        if kind == "work" and not st.get("proof_kind") and not calls_only(st):
            out.append(f"result: {sid}: has no proof_kind (what it produces)")
        if kind in AI and not calls_only(st):
            out += check_findings(st, sid)
        if kind in AI:
            out += step_promises(st, sid, acts,
                                 approvals_named=bool(said(st)) and not st.get("human_approval_action") and not does(st, m))
    more, also = undo_findings(stages, m)
    out, warn = out + route_findings(stages) + more, warn + also
    # Only the success path keeps a promise: an undo stage runs only after something failed.
    done = set().union(set(), *(all_actions(s, m) | called(s, m) for j, s in enumerate(stages) if normal[j]))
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
            if not lite_produces(st):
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


def findings(tier: str, doc: dict, m: Matrix) -> tuple[list[str], list[str]]:
    """(failures, warnings) of one flow file of a tier."""
    if tier == "brain":
        return brain_findings(doc, m)
    if tier == "lite":
        return lite_findings(doc, m)
    return [], []
