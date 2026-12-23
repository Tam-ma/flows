"""Approvals that do what they say: the rules a Brain flow's catalog stages and a Lite playbook's stages follow.

A Brain catalog flow runs its stages in order, and a declined approval ends the run as not_delivered: it does not
branch. A stage does an action when it is a bookkeeping stage with that `action_key`, or an AI stage given the
tool for it (tool `deploy_dev` is the action `deploy.dev`, as in tools/flow_review.py), or a stage whose call
does it: a bookkeeping stage's `call`, or a call in a stage's `after` (a key in GIT_ACTIONS or TRACKER_ACTIONS,
or a tracker_action key that names the action; a merge call is either merge, and an approval of one covers it). An action acts on the
world when it is not a read and Desktop's matrix puts it in deploy control, external communication, secrets or
platform automation, or above the default dial of 75. So:

1. A `gate` approves an action that a later stage does. A gate that takes a decision (an action in the
   matrix's review-and-acceptance or planning-and-analysis group) is the decision itself and needs none. A gate
   on a key the matrix lacks fails too: no step can be shown to do it, unless the key is held (rule 4).
2. A stage does not do an action before a later stage asks to approve it.
3. An AI turn that acts on the world has an approval for each action it can do: on the stage itself, or an earlier
   gate for that action. A step's approval covers its other tools of the same matrix group at no higher level
   (deploying to staging covers dev); it never covers another group. A bookkeeping step whose action
   Desktop would not run unasked (deploy control, secrets, or above the dial) has its approval too.
   An AI turn without an approval does not say it opens, merges, publishes, sends, posts, pushes, deploys or
   announces something either: that is a bookkeeping stage with the action key, or an approved step.
4. A key a stage names that is not in the matrix fails: nobody can tell what its approval allows or which step
   does it. A key the matrix lists as an alias of another action is that action. The one exception is a held
   call: a version that sends a key of tools/features.py CALL_FEATURES (as `call` or in `after`) and declares the
   feature that brings it, while the pinned Desktop lacks that feature, is held until it is released. The key's
   absence is then a note, for the call and for an approval of it, never for an `action_key`. Every other rule
   holds the key as an action that needs its approval (with_held), and when the feature is released, a published
   version that declares it fails again like a new one (tools/check.py approval_problems).
5. An AI step that asks to approve an action (not a decision) has the tool that does it: otherwise the step
   promises an effect it cannot cause (a file-editing harness tool does a code-write action). A step that only
   drafts or recommends asks for no action.

A Lite playbook asks for approval on the deliver stage that requests the action, and a run whose every action
was denied ends as not_delivered, so only the wording part of rule 3 applies there.

Findings name stage ids and action keys, never a brief or another value from the file.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None

MATRIX = Path("crates/tamma-decide/src/matrix/action-matrix-v2.toml")  # in a tamma-desktop clone
DECISIONS = {"review-and-acceptance", "planning-and-analysis"}
ACTING = {"deploy-control", "external-comms", "secrets", "platform-automation"}
DIAL = 75
EDITS = {"write", "Write", "edit", "edit_file", "Edit", "MultiEdit"}  # harness tools that change the project's files
ACTS = re.compile(r"(open|merge|publish|send|post|push|deploy|announce)(s|es)?\b", re.I)


class Matrix(dict):
    """Action id -> (level, group); an alias id maps to its action's entry."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.aliases: dict[str, str] = {}  # each matrix its own

    def canon(self, key):
        """The action an id names: itself, or the action it is an alias of."""
        return self.aliases.get(key, key) if isinstance(key, str) else key

    def acts(self, key: str) -> bool:
        """An AI step with this action's tool acts on the world."""
        if key not in self or "read" in key.split("."):
            return False
        level, group = self[key]
        return group in ACTING or level > DIAL

    def asks(self, key: str) -> bool:
        """A bookkeeping step doing this action needs an approval in the flow."""
        if key not in self:
            return False
        level, group = self[key]
        return group in ("deploy-control", "secrets") or level > DIAL or group.startswith("held:")

    def decision(self, key: str) -> bool:
        return key in self and self[key][1] in DECISIONS

    def covers(self, asked: str | None, key: str) -> bool:
        """An AI step's approval of `asked` also covers its tool for `key`: same group, and no higher level."""
        return asked in self and key in self and self[asked][1] == self[key][1] and self[key][0] <= self[asked][0]

    def tool(self, name: str) -> str | None:
        """The action of a tool: `forge_pr_merge_non_default` is `forge.pr.merge.non_default`."""
        if not hasattr(self, "_tools"):
            self._tools = {k.replace(".", "_"): self.canon(k) for k in self}
        return self._tools.get(name)


def load_matrix(desktop: Path) -> Matrix:
    if tomllib is None:
        raise SystemExit("reading Desktop's action matrix needs Python 3.11 or later")
    with open(desktop / MATRIX, "rb") as f:
        actions = tomllib.load(f)["action"]
    m = Matrix({a["id"]: (int(a["level"]), a["traits"]["group"]) for a in actions})
    # Plain ids only: "tool:..." and "effect:..." aliases name what a runtime reports, not a key a flow uses.
    m.aliases = {al: a["id"] for a in actions for al in a.get("aliases") or [] if ":" not in al and al not in m}
    for al, key in m.aliases.items():
        m[al] = m[key]
    return m


def catalog_spec(doc: dict) -> dict | None:
    spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec")
    return json.loads(spec) if isinstance(spec, str) else spec


def name(x) -> str:
    """A stage id or key as it may appear in a log: an identifier, or nothing of it."""
    return x if isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}", x) else "(not an identifier)"


def does(stage: dict, matrix: Matrix) -> set[str]:
    """The actions a stage does that act on the world."""
    if stage.get("kind") == "bookkeeping":
        return {matrix.canon(stage["action_key"])} if stage.get("action_key") else set()
    if stage.get("kind") in ("work", "review_vote"):
        return {k for k in map(matrix.tool, stage.get("allowed_tools") or []) if k and matrix.acts(k)}
    return set()


# The call keys of Tamma's catalog (CatalogCalls.cs) that act, and the actions each can be. A merge is the merge to
# the default branch or to another one, as Desktop decides by the pull request's base: the first is the one
# reported when neither is approved. stage, apply, propose and hygiene-check change nothing outside the run's
# own branch. A tracker_action key not listed here is a matrix id or alias itself.
GIT_ACTIONS = {"commit": ("git.commit",), "git-commit-push.commit": ("git.commit",), "push": ("git.push",),
               "git-commit-push.push": ("git.push",), "open_pull_request": ("forge.pr.create",),
               "merge": ("forge.pr.merge.default", "forge.pr.merge.non_default"),
               "merge_pull_request": ("forge.pr.merge.default", "forge.pr.merge.non_default")}
# forge.pr.checks.wait (engine 18) only reads a pull request's checks.
TRACKER_ACTIONS = {"triage.mark": ("tracker.issue.label",), "triage.unmark": ("tracker.issue.label",),
                   "labels.write": ("tracker.issue.label",), "split.create": ("tracker.issue.create",),
                   "forge.pr.checks.wait": ()}


def call_actions(call) -> tuple[str, ...]:
    """The actions a bookkeeping call can be, the one to report first; empty for a call that acts on nothing."""
    if not isinstance(call, dict) or not isinstance(call.get("key"), str):
        return ()
    if call.get("type") == "git_action":
        return GIT_ACTIONS.get(call["key"], ())
    if call.get("type") == "tracker_action":
        return TRACKER_ACTIONS.get(call["key"], (call["key"],))
    return ()


def unknown_git_actions(stage: dict) -> list[str]:
    """The git_action keys a stage sends (its bookkeeping `call`, or in `after`) that are not in GIT_ACTIONS: such a
    call acts on nothing call_actions can name, so no approval rule would see it."""
    after = stage.get("after") if isinstance(stage.get("after"), list) else []
    sent = ([stage.get("call")] if stage.get("kind") == "bookkeeping" else []) + after
    return list(dict.fromkeys(c["key"] for c in sent if isinstance(c, dict) and c.get("type") == "git_action"
                              and isinstance(c.get("key"), str) and c["key"] not in GIT_ACTIONS))


def call_alternatives(stage: dict, matrix: Matrix) -> tuple[str, ...]:
    keys = call_actions(stage.get("call")) if stage.get("kind") == "bookkeeping" else ()
    return tuple(dict.fromkeys(matrix.canon(k) for k in keys))


def call_groups(stage: dict, matrix: Matrix) -> list[tuple[str, ...]]:
    """The actions of each call a stage makes, each as the alternatives it can be: a bookkeeping stage's `call`, and
    the calls in a stage's `after` (a work stage's calls once its turn is done), as tools/features.py stage_calls
    counts them."""
    after = stage.get("after") if isinstance(stage.get("after"), list) else []
    groups = [call_alternatives(stage, matrix)] + [tuple(dict.fromkeys(matrix.canon(k) for k in call_actions(c))) for c in after]
    return [g for g in groups if g]


def called(stage: dict, matrix: Matrix) -> set[str]:
    """Every action a stage's calls can be: a bookkeeping stage's `call`, and its `after` calls."""
    return set().union(*call_groups(stage, matrix))


HELD_LEVEL = 101  # a held key is treated as an action Desktop asks approval for: above the dial, a group of its own


def with_held(matrix: Matrix, held: dict[str, str]) -> Matrix:
    """The matrix with each held call key Desktop's matrix lacks as an action that needs an approval in the flow, of a
    group of its own, so every approval rule applies to it until the feature is released."""
    m = Matrix({**matrix, **{k: (HELD_LEVEL, f"held:{k}") for k in held if k not in matrix}})
    m.aliases = matrix.aliases
    return m


def can_do(stage: dict, key: str, matrix: Matrix) -> bool:
    """Whether an AI stage's tools can do an action: its own tool, or a file-editing tool for a code-write action."""
    tools = stage.get("allowed_tools") or []
    return key in {matrix.tool(t) for t in tools} or (matrix[key][1] == "code-write" and bool(EDITS & set(tools)))


def said(stage: dict) -> str | None:
    """The acting verb an AI stage's title or brief starts with (one of ACTS, never other text)."""
    for text in (stage.get("title"), stage.get("brief")):
        m = ACTS.match((text or "").strip()) if isinstance(text, str) else None
        if m:
            return m[1].lower()
    return None


def brain_findings(doc: dict, matrix: Matrix, steps: dict | None = None,
                   held: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """(failures, warnings). `held`: {call key: feature} for the calls the version is held for (features.held_calls):
    while Desktop's matrix lacks such a key, its absence is a warning, in a call (`call` or `after`) or in the
    approval of one; every other rule holds it as an action that needs an approval (with_held)."""
    try:
        spec = catalog_spec(doc)
    except ValueError:
        return ["its catalog spec is not JSON"], []
    if not spec:
        return [], []  # not a catalog flow: its own code decides what follows an answer
    stages = spec.get("stages") if isinstance(spec, dict) else None
    if not isinstance(stages, list) or not all(isinstance(s, dict) for s in stages):
        return ["its catalog spec has no list of stages"], []
    out, warn = [], []
    held, known = held or {}, matrix
    matrix = with_held(matrix, held)
    from standard import marked, procedure_gap, procedure_names, procedure_runs, removal_gap, repository_steps  # standard.py imports this module
    stages = marked(stages, repository_steps(doc) if steps is None else steps)  # procedure-steps.json, never a stage
    outcomes = spec.get("outcomes")
    runs = procedure_runs(stages, matrix, outcomes)  # what a step does by the recorded procedure (standard.py)
    approved: set[str] = set()  # by a gate so far
    for i, st in enumerate(stages):
        sid, kind, later = name(st.get("stage_id")), st.get("kind"), stages[i + 1:]
        removal = removal_gap(stages, i, matrix)
        if removal:
            out.append(f"{sid}: runs {name(removal[0])} by the recorded procedure, but {removal[1]}")
        asks = matrix.canon(st.get("human_approval_action"))
        groups = call_groups(st, matrix)
        calls = set().union(*groups)
        done = does(st, matrix) | {g[0] for g in groups} | runs.get(i, set())
        for key in unknown_git_actions(st):
            out.append(f"{sid}: git_action {name(key)} is not a call Desktop runs")
        for key in dict.fromkeys(filter(None, (st.get("human_approval_action"), st.get("action_key"), *calls))):
            if key in known:
                continue
            if key in held and key != st.get("action_key"):
                warn.append(f"{sid}: {name(key)} waits for the {held[key]} feature, which the pinned Desktop does not "
                            "have yet, so the version is held")
            else:
                out.append(f"{sid}: {name(key)} is not an action in Desktop's action matrix")
        if (kind in ("work", "review_vote") and asks in matrix and not matrix.decision(asks)
                and not can_do(st, asks, matrix) and asks not in runs.get(i, set()) and asks not in calls):
            out.append(f"{sid}: asks to approve {name(asks)}, but none of its tools does it")
        if kind == "gate" and asks and not matrix.decision(asks):
            if asks in matrix and not any(asks in does(s, matrix) | called(s, matrix) | runs.get(j, set())
                                          for j, s in enumerate(stages) if j > i):
                # A later step that names the action, and why it does not do it: never its text.
                named = [j for j in range(i + 1, len(stages)) if asks in procedure_names(stages[j], matrix)]
                why = f": stage {named[0] + 1} names it but {procedure_gap(stages, named[0], asks, matrix, outcomes)}" if named else ""
                out.append(f"{sid}: approves {name(asks)}, and no later step does it{why}")
        mine = approved | ({asks} if asks else set())
        for g in groups:
            if mine & set(g):  # the call is one of these, and one of them is approved
                done -= set(g)
        for key in sorted(k for k in done - mine if not (kind in ("work", "review_vote") and matrix.covers(asks, k))):
            if any(matrix.canon(s.get("human_approval_action")) == key for s in later):
                out.append(f"{sid}: does {name(key)} before a later step asks to approve it")
            elif kind in ("work", "review_vote") and key not in calls:
                out.append(f"{sid}: an AI turn does {name(key)} with no approval for it")
            elif (kind == "bookkeeping" or key in calls) and key in held and key not in known:
                out.append(f"{sid}: does {name(key)}, which the {held[key]} feature brings, with no approval for it")
            elif (kind == "bookkeeping" or key in calls) and matrix.asks(key):
                out.append(f"{sid}: does {name(key)}, which Desktop's matrix keeps from running unasked, with no approval for it")
        if kind in ("work", "review_vote") and not asks and not done and said(st):
            out.append(f"{sid}: an AI turn's title or brief starts with \"{said(st)}\"; that is a bookkeeping step "
                       "with its action key, or an approved step")
        if kind == "gate" and asks:
            approved.add(asks)
    return out, warn


def lite_findings(doc: dict) -> list[str]:
    out = []
    for w in doc.get("workflows") or []:
        for st in w.get("stages") or []:
            turn = any(c.get("type") == "provider_turn" for c in st.get("exact_calls") or [])
            if st.get("kind") != "deliver" and turn and said(st):
                out.append(f"{name(w.get('workflow_id'))}/{name(st.get('stage_id'))}: an AI turn's title or brief starts with "
                           f"\"{said(st)}\"; that is a deliver stage")
    return out


def findings(tier: str, doc: dict, matrix: Matrix, steps: dict | None = None,
             held: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """(failures, warnings) of one flow file of a tier; a Brain version's with its procedure facts."""
    if tier == "brain":
        return brain_findings(doc, matrix, steps, held)
    if tier == "lite":
        return lite_findings(doc), []
    return [], []


def main(argv):
    """approvals.py DESKTOP FILE...: print the findings of each file; exit 1 if any fails."""
    m = load_matrix(Path(argv[0]))
    failed = False
    for path in argv[1:]:
        fail, warn = findings(Path(path).parts[-3], json.loads(Path(path).read_bytes()), m)
        failed = failed or bool(fail)
        for f in fail:
            print(f"{path}: {f}")
        for w in warn:
            print(f"{path}: warning: {w}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
