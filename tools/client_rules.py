"""Two things a client reads in a Brain version, and that no product check looks at.

1. Which choice of a gate is a yes. tamma (Tam-ma/tamma#895, ApprovesTheAction in CatalogFlowPolicy.Routes.cs at
   314d8b44) marks a wait's option `approves: true` when the gate names a `human_approval_action` and the choice's route
   is `next`, so a client takes it as the person's approval of that action. On such a gate only a choice in YES may
   route `next`: a list of yes ids, so that an id nobody thought of fails. A choice that is not a yes and still goes on
   names its stage with a `goto`. A gate that names no action asks a question, and no answer of it is marked. Whether
   the label of a yes says yes is wording, which the review reads.
2. The fields of a step's `output`. Desktop refuses a step before it runs when they break these rules, and neither the
   cell nor the gateway checks them all (the description of schemas/contract/brain-protocol-contract.v1.json in
   Tam-ma/tamma-brain at f5eb13b):
   - a field of `local` declares `max_chars` (1 to 10,000), `max_items` (1 to 100) or both, and nothing else;
     `sections` and `documents` are supported by no client;
   - the names in RESULT_NAMES are a step result's own, in `report` and `local`; `summary` may be in `local` only;
   - no name is in both `report` and `local`;
   - the caps of `local` together, max_items (or 1) times max_chars, are within KEPT, all Desktop keeps of a step.
     A field with `max_items` and no `max_chars` adds nothing, as in Desktop: nothing caps its entries (10,000 is the
     most max_chars may say, not a default), so any number for it would be made up and would refuse a step Desktop
     runs. The sum does not bound such a list: if the saved output turns out too large, the step fails when it runs.

Every Brain version is held to both, the published ones too: none broke them when the rules were added.

3. What a `reviewer` step is, for new versions only (published ones cannot change). From 0.1.75 Desktop
   (tamma-desktop#1250) reads it from the declaration: `review_vote` or a review output make it a review, an
   `output.report` alone, or any other `output_schema`, makes it a report, which neither gives nor clears an approval. A new version says which. This
   cannot tell whether a report was meant as a review: the flow's review reads that.
"""
from __future__ import annotations

import json

import routes
from features import catalog_specs
from layout import FLOW_PATH, Tree

# The ids of a choice that approves the gate's action. Add one here only when picking it can mean nothing but yes.
YES = frozenset({"accept", "add", "approve", "create", "file", "go", "post", "publish", "run"})
# The answer names Desktop up to 0.1.73 reads as a refusal (tamma-brain-client is_plan_rejection_choice), in any case.
REFUSALS = frozenset({"reject", "no", "cancel", "abort", "stop", "edit", "change", "deny", "ask-later", "ask_later"})

CAPS = {"max_chars": 10_000, "max_items": 100}  # the most each may say
KEPT = 64 * 1024
RESULT_NAMES = ("status", "data", "files", "full_json_path", "data_omitted_inline")
ID_LISTS = ("sections", "documents")


def _plain(v) -> bool:
    """An id a message may repeat from a flow."""
    return isinstance(v, str) and routes.ID.fullmatch(v) is not None


def _no_action(v) -> bool:
    """Blank as tamma reads it (.NET's IsNullOrWhiteSpace): unlike str.strip, U+001C to U+001F are text there."""
    return v is None or (isinstance(v, str) and all(c.isspace() and not "\x1c" <= c <= "\x1f" for c in v))


def gate_problems(stage: dict) -> list[str]:
    action, choices, ways = (stage.get(k) for k in ("human_approval_action", "choices", "routes"))
    if stage.get("kind") != "gate" or not isinstance(choices, dict) or not isinstance(ways, dict):
        return []  # without choices the one that goes on is `approve`
    out = []
    for c in choices:
        if c not in ways or routes.parse(ways[c]).kind != "next":
            continue
        name = f"choice {c}" if _plain(c) else "a choice"
        if c.lower() in REFUSALS:
            out.append(f"choice {c} routes next on a gate, and Desktop up to 0.1.73 takes an answer of that name for a "
                       "refusal, which needs no verified plan: give it another id")
        elif c not in YES and not _no_action(action):
            out.append(f"{name} routes next on a gate that names a human_approval_action, so a client takes it as the "
                       f"approval: only {', '.join(sorted(YES))} may; send another choice on with a goto")
    return out


def _caps_ok(caps) -> bool:
    return (isinstance(caps, dict) and bool(caps)
            and all(k in CAPS and type(v) is int and 1 <= v <= CAPS[k] for k, v in caps.items()))


def output_problems(stage: dict) -> list[str]:
    output = stage.get("output")
    if not isinstance(output, dict):
        return []
    report = output["report"] if isinstance(output.get("report"), dict) else {}
    local = output.get("local")
    if local is None:
        local = {}
    elif not isinstance(local, dict):
        return ["output.local is an object of fields"]
    out = []
    for part, fields, own in (("report", report, (*RESULT_NAMES, "summary")), ("local", local, RESULT_NAMES)):
        out += [f"output.{part}.{n}: a step's result has that name for itself" for n in fields if n in own]
    out += [f"output: {n if _plain(n) else 'a name'} is in both report and local" for n in local if n in report]
    total = 0
    for n, caps in local.items():
        if n in ID_LISTS:
            out.append(f"output.local.{n} is supported by no client: declare a field with max_items")
        elif not _caps_ok(caps):
            out.append(f"output.local{f'.{n}' if _plain(n) else ': a field'} declares max_chars (1 to {CAPS['max_chars']}), "
                       f"max_items (1 to {CAPS['max_items']}) or both, and nothing else")
        else:
            total += caps.get("max_items", 1) * caps.get("max_chars", 0)
    if total > KEPT:
        out.append(f"output.local: its caps together allow {total} characters, and Desktop keeps {KEPT} bytes (64 KiB) of a step")
    return out


def findings(doc: dict) -> list[str]:
    out = []
    for spec in catalog_specs(doc):
        stages = spec.get("stages")
        for i, stage in enumerate(stages if isinstance(stages, list) else [], 1):
            if isinstance(stage, dict):
                at = stage["stage_id"] if _plain(stage.get("stage_id")) else i
                out += [f"stage {at}: {p}" for p in gate_problems(stage) + output_problems(stage)]
    return out


def problems(head: Tree) -> list[str]:
    out = []
    for path in sorted(head):
        m = FLOW_PATH.fullmatch(path)
        if not (m and m[1] == "brain"):
            continue
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # check.py says so
        if isinstance(doc, dict):
            out += [f"{path}: {f}" for f in findings(doc)]
    return out


REVIEW_SCHEMAS = ("review_vote", "review_findings")


def _undeclared(stage: dict) -> str | None:
    """Why a reviewer step does not say what it is. A sub-flow stage sends no step of its own."""
    role = stage.get("role")
    if not isinstance(role, str) or role.strip() != "reviewer" or stage.get("kind") != "work" or stage.get("sub_flow"):
        return None
    output = stage.get("output")
    report = output.get("report") if isinstance(output, dict) else None
    schema = stage.get("output_schema")
    if schema in REVIEW_SCHEMAS:
        return None
    if schema or not (isinstance(report, dict) and report):
        return ("a reviewer step declares whether it is a review (kind review_vote, or output_schema "
                f"{' or '.join(REVIEW_SCHEMAS)}) or a report (output.report, and no other output_schema)")
    if stage.get("proof_kind") == "review_approved":
        return "proof_kind review_approved needs a verdict, and a step that only reports gives none: use kind review_vote"
    return None


def undeclared(base: Tree, head: Tree) -> list[str]:
    out = []
    for path in sorted(head.keys() - base.keys()):
        m = FLOW_PATH.fullmatch(path)
        if not (m and m[1] == "brain"):
            continue
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # check.py says so
        for spec in catalog_specs(doc) if isinstance(doc, dict) else []:
            stages = spec.get("stages")
            for i, stage in enumerate(stages if isinstance(stages, list) else [], 1):
                if isinstance(stage, dict) and (why := _undeclared(stage)):
                    at = stage["stage_id"] if _plain(stage.get("stage_id")) else i
                    out.append(f"{path}: stage {at}: {why}")
    return out
