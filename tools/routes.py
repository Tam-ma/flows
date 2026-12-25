"""Full's routing rules (engine 5, "R1"), as tamma's checker applies them to a catalog spec.

A port of CatalogFlowPolicy.ValidateSpec for a version that uses routes (Tam-ma/tamma b36f4da7:
apps/tamma-elsa/src/Tamma.ElsaServer/BrainCell/CatalogFlowPolicy.cs, CatalogFlowPolicy.Routes.cs and
CatalogRoutes.cs). A version uses routes as CatalogFlowSpec.UsesRoutes (CatalogFlowPolicy.cs:290-294) says: it has
`loops`, `outcomes`, `inputs` or `hashes`, or a stage with `routes`, `result`, `choices`, `finally: true`, a
filled text or one of the newer stage fields (USES_ROUTES_STAGE). Such a version then follows only these rules: no `on_revise_stage`,
`max_revise_rounds` or Lite-style `on_*` fields, closed route keys, a route for every result and choice,
targets that exist, a `loop` on every way back, `reset` and `retry` only on a person's choice, undo stages
reached only by `failed`, `denied` or `timed_out`, every stage reachable and able to end the run, no failure
that completes the run unless a person picks it, and no stage that changes something reading a stage the run
can skip. The messages are tamma's own, word for word, so a finding here reads the same as the product check.

The point is to catch a mistake before the product check runs, and without .NET. The product check at tamma's
main still runs the real code; tests/test_routes.py holds the cases of tamma's BrainCellRoutesCheckerTests.

Engines: a field's engine comes from tamma's activity catalog (`engines[].spec_fields_added`). check.py reads
it from the tamma clone with `engine_fields`; KNOWN_ENGINES is only what this module expects (R1_FIELDS at
engine 5, and the entries no literal path finds, ROUTE_FIELDS and SHAPE_FIELDS), and the product check fails when the
catalog says otherwise.
"""
from __future__ import annotations

import json
import re
import unicodedata

# CatalogFlowPolicy.Routes.cs
MAX_LOOPS, MAX_LOOP_COUNT, MAX_OUTCOMES, MAX_ROUTES, MAX_RESULTS = 8, 10, 16, 16, 16
MAX_CHOICES, MAX_CHOICE_LABEL, MAX_ELSES, MAX_FINALLY = 6, 40, 3, 2
# CatalogFlowPolicy.cs
MAX_STAGES, MAX_READS, DEFAULT_MAX_RETRIES = 64, 8, 2
COMPLETED = "completed"
END = -1  # the end of the run in the graph

PASS, REVISE, FAILED, BLOCKED, DENIED, NEEDS_APPROVAL, TIMED_OUT = (
    "pass", "revise", "failed", "blocked", "denied", "needs_approval", "timed_out")
HASH_CHANGED, DEPTH_LIMIT = "hash_changed", "depth_limit"
RESERVED = frozenset({PASS, REVISE, FAILED, BLOCKED, DENIED, NEEDS_APPROVAL, TIMED_OUT, HASH_CHANGED, DEPTH_LIMIT})
CHOICE = "choice"  # the key of a route a person picked
HALTED = "halted"  # a child flow that did not finish (OutcomeHalted)
ORCHESTRATOR, NO_TIMEOUT = "orchestrator", "none"  # CatalogAnswerRules.Orchestrator, CatalogFlowPolicy.NoTimeout
# AskRoutes (CatalogFlowPolicy.Routes.cs:427-438): the options of an ask without choices.
CHOICE_RETRY, CHOICE_ABORT, CHOICE_APPROVE, CHOICE_DENY = "retry", "abort", "approve", "deny"

ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
KINDS = ("work", "review_vote", "gate", "bookkeeping")
AI_KINDS = ("work", "review_vote")
PROOF_KINDS = ("tests_passed", "lint_passed", "tests_and_lint", "review_approved", "document", "action_done")
TIERS = ("fast", "balanced", "frontier")
ROLES = frozenset({"orchestrator", "product_owner", "developer", "devops", "sre", "tester", "architect", "reviewer",
                   "pentester", "tech_writer", "ux_designer", "researcher", "dba", "scrum_master", "support"})
READ_ONLY_TOOLS = ("read", "grep", "glob")  # s_defaultAiTools
# The calls that change nothing (CatalogCalls.cs at Tam-ma/tamma b36f4da7, `Changes: false`, exported as
# changes_something in the activity catalog): a verify_gate, these keys, and every project_probe. Any other call,
# a key nobody knows included, changes something (CatalogCall.Changes: Known?.Changes ?? true).
CALLS_THAT_CHANGE_NOTHING = {"git_action": {"hygiene-check", "propose"}, "hygiene_action": {"propose", "scan"},
                             # ProjectProbeKind (BrainCellDtos.cs:252-260), snake_case (CatalogCalls.cs:156, :178)
                             "project_probe": {"git_status", "git_remote", "project_type", "agent_instructions",
                                               "check_discovery", "hygiene_scan"}}
CHILD_ENDINGS = (COMPLETED, "escalated", HALTED)  # s_childEndings (CatalogFlowPolicy.SubFlows.cs:21)
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")  # CatalogPlaceholders.Pattern (CatalogFill.cs:86)
REPLACED_STAGE_FIELDS = ("on_revise_stage", "on_pass", "on_revise", "on_exhausted", "on_denied", "on_depth_limit")
INIT_CATALOG_FLOW = "Tamma.BrainCell.InitCatalogFlow"

# What engine 5 adds to the catalog spec (activity-catalog.json at d00eed47). The catalog is the source.
R1_ENGINE = 5
R1_FIELDS = ("loops", "outcomes", "stages.result", "stages.routes", "stages.choices", "stages.finally")
# BrainEngine.SpecAskAnswers (tamma#826): an ask the Orchestrator may answer.
ANSWERS_FIELD, ANSWERS_ENGINE = "stages.routes.ask.answers", 15
# BrainEngine.SpecAcceptsOpenFindings (tamma#889): a choice that goes on or finishes while something found is open.
ACCEPTS = "accepts_open_findings"
ACCEPTS_FIELD, ACCEPTS_ENGINE = f"stages.routes.{ACCEPTS}", 23
# Entries of tamma's table that no literal path finds (BrainEngine.SpecFieldsIntroduced at 5d2dfb92).
ASK_TIMEOUT_FIELD, ASK_QUESTIONS_FIELD = "stages.routes.ask.timeout", "stages.routes.ask.questions_from"
NEXT_FLOW_FIELD = "stages.routes.end.next_flow"
LOOP_WITHOUT_MAX_FIELD, FLOW_PER_TARGET_FIELD = "loops without max", "stages.for_each with sub_flow"
REVISE_DELIVERY_FIELD = "stages.routes.revise back from a delivery"
# BrainEngine.SpecNothingToDo (tamma#893): where a commit stage goes when there was nothing to commit.
NOTHING_TO_DO = "nothing_to_do"
NOTHING_TO_DO_FIELD = f"stages.routes.{NOTHING_TO_DO}"
ONLY_A_PERSON_ACCEPTS = "only a person's choice may accept open findings; put an ask before it"  # OnlyAPersonAccepts
# The engines this module expects, for a check without tamma's catalog (the structure check).
KNOWN_ENGINES = {**{f: R1_ENGINE for f in R1_FIELDS}, ASK_TIMEOUT_FIELD: 8, LOOP_WITHOUT_MAX_FIELD: 8, ASK_QUESTIONS_FIELD: 9,
                 NEXT_FLOW_FIELD: 10, FLOW_PER_TARGET_FIELD: 11, ANSWERS_FIELD: ANSWERS_ENGINE, REVISE_DELIVERY_FIELD: 20,
                 ACCEPTS_FIELD: ACCEPTS_ENGINE, NOTHING_TO_DO_FIELD: 24}


# --- reading a spec as tamma's System.Text.Json does --------------------------------------------------------

class Invalid(ValueError):
    """The spec does not deserialize: tamma says "catalog spec JSON is invalid"."""


def _int(v) -> bool:
    return type(v) is int and -2**31 <= v < 2**31


def _str(v, null=True) -> bool:
    return isinstance(v, str) or (null and v is None)


def _strings(v) -> bool:
    return v is None or (isinstance(v, list) and all(_str(x) for x in v))


def _flow_text(v) -> bool:
    """CatalogTextConverter (CatalogFill.cs:24-31): a string, or exactly {"fill": "..."} (CatalogFill disallows
    other fields, and fill is a required string)."""
    return v is None or isinstance(v, str) or (isinstance(v, dict) and set(v) == {"fill"} and isinstance(v["fill"], str))


def _call_shape(v) -> bool:
    """CatalogCall (CatalogCalls.cs): an object whose type, and key when given, are strings."""
    return (isinstance(v, dict) and isinstance(v.get("type"), str) and _str(v.get("key"))
            and (v.get("params") is None or isinstance(v["params"], dict)))


STAGE_SHAPE = {
    **{k: _str for k in ("stage_id", "title", "role", "kind", "skill", "recommended_tier", "proof_kind",
                         "human_approval_action", "on_revise_stage", "output_schema", "action_key")},
    **{k: _flow_text for k in ("brief", "human_approval_question")},
    **{k: _strings for k in ("allowed_tools", "reads_stages", "acceptance_checks", "result")},
    "on_fail": lambda v: v is None or (isinstance(v, dict) and "goto" in v and _str(v["goto"])),
    "only_on_fail": lambda v: type(v) is bool,
    "finally": lambda v: type(v) is bool,
    "max_retries": _int,
    "timeout_seconds": lambda v: v is None or _int(v),
    "routes": lambda v: v is None or isinstance(v, dict),
    "choices": lambda v: v is None or (isinstance(v, dict) and all(_str(x) for x in v.values())),
    "call": lambda v: v is None or _call_shape(v),
    "after": lambda v: v is None or (isinstance(v, list) and all(_call_shape(c) for c in v)),
}


def _loops_shape(v) -> bool:
    return v is None or (isinstance(v, dict) and all(
        # CatalogLoop (CatalogRoutes.cs:41-47 at b36f4da7): only max, which may be left out or null.
        loop is None or (isinstance(loop, dict) and set(loop) <= {"max"} and (loop.get("max") is None or _int(loop["max"])))
        for loop in v.values()))


SPEC_SHAPE = {
    "workflow_id": _str,
    "max_steps": _int,
    "max_revise_rounds": lambda v: v is None or _int(v),
    "loops": _loops_shape,
    "outcomes": lambda v: v is None or (isinstance(v, dict) and all(_str(x) for x in v.values())),
}


class _Fields(dict):
    """An object read from JSON text. `twice`: it had two fields with one name, and the last one was kept."""
    twice = False


def _keep_last(pairs) -> _Fields:
    out = _Fields(pairs)
    out.twice = len(out) < len(pairs)
    return out


def loads(text):
    """json.loads, keeping the last of two fields with one name as System.Text.Json does, and marking the object."""
    return json.loads(text, object_pairs_hook=_keep_last)


MAX_JSON_DEPTH = 64  # JsonSerializer's default MaxDepth; CatalogFlowPolicy.cs:516 deserializes with default options


def too_deep(spec) -> bool:
    """More than MAX_JSON_DEPTH objects and arrays inside one another, counted without recursion."""
    todo = [(spec, 1)]
    while todo:
        v, depth = todo.pop()
        if isinstance(v, (dict, list)):
            if depth > MAX_JSON_DEPTH:
                return True
            todo.extend((x, depth + 1) for x in (v.values() if isinstance(v, dict) else v))
    return False


def read(spec) -> dict:
    """The spec as a dict, after the shape checks deserializing it in tamma makes. Raises Invalid."""
    if isinstance(spec, (str, bytes)):
        try:
            spec = loads(spec)
        except RecursionError:
            raise Invalid("depth") from None
        except ValueError as e:
            raise Invalid(str(e)) from None
    if too_deep(spec):
        raise Invalid("depth")
    if not isinstance(spec, dict):
        raise Invalid("not an object")
    for k, ok in SPEC_SHAPE.items():
        if k in spec and not ok(spec[k]):
            raise Invalid(k)
    if "stages" not in spec:
        raise Invalid("stages is required")
    stages = spec["stages"]
    if stages is not None and not isinstance(stages, list):
        raise Invalid("stages")
    for s in stages or []:
        if not isinstance(s, dict) or not {"stage_id", "title", "role", "kind"} <= s.keys():
            raise Invalid("a stage lacks a required field")
        for k, ok in STAGE_SHAPE.items():
            if k in s and not ok(s[k]):
                raise Invalid(f"stages.{k}")
        # CatalogSubFlowSpec.ReadsStages is a list of strings: anything else does not deserialize.
        if isinstance(s.get("sub_flow"), dict) and not _strings(s["sub_flow"].get("reads_stages")):
            raise Invalid("stages.sub_flow.reads_stages")
    return spec


LATER_SPEC = ("inputs", "hashes")
LATER_STAGE = ("sub_flow", "for_each", "when", "output", "hash", "binds", "timeout", "call", "after", "questions_from",
               "seats", "pass")
FILLED = ("brief", "human_approval_question")


def _within(route):
    """Every route object in a route as written: itself, its else and an ask's choices, and theirs."""
    if not isinstance(route, dict):
        return
    yield route
    yield from _within(route.get("else"))
    ask = route.get("ask")
    if isinstance(ask, dict) and isinstance(ask.get("choices"), dict):
        for r in ask["choices"].values():
            yield from _within(r)


def _has(route, field: str) -> bool:
    return any(field in r for r in _within(route))


def _asks(route, field: str) -> bool:
    return any(isinstance(r.get("ask"), dict) and field in r["ask"] for r in _within(route))


def later_fields(spec) -> list[str]:
    """The fields of engine 6 to 11 a spec uses (sub_flow, for_each, engine 8's values, conditions, locks and
    open waits, engine 9's calls, filled texts and local questions, and engine 10's seats and next_flow). For a
    spec with any of them, findings() applies only the rules of reach_problems and the engines of fields_used;
    tamma's own checker applies the rest, in the product check. Engine 15's `answers` and engine 23's
    `accepts_open_findings` are checked here, so neither is one of them."""
    try:
        spec = loads(spec) if isinstance(spec, (str, bytes)) else spec
    except (ValueError, RecursionError):
        return []
    if not isinstance(spec, dict) or too_deep(spec) or not isinstance(spec.get("stages"), (list, type(None))):
        return []
    found = {k for k in LATER_SPEC if spec.get(k) is not None}
    if isinstance(spec.get("loops"), dict) and any(isinstance(l, dict) and "max" not in l for l in spec["loops"].values()):
        found.add("loops without max")

    for st in spec.get("stages") or []:
        if not isinstance(st, dict):
            continue
        found |= {f"stages.{k}" for k in LATER_STAGE if st.get(k) is not None}
        found |= {f"stages.{k}.fill" for k in FILLED if isinstance(st.get(k), dict)}
        for field in ("timeout", "questions_from"):
            if isinstance(st.get("routes"), dict) and any(_asks(r, field) for r in st["routes"].values()):
                found.add(f"stages.routes.ask.{field}")
        if isinstance(st.get("routes"), dict) and any(_has(r, "next_flow") for r in st["routes"].values()):
            found.add("stages.routes.next_flow")
    return sorted(found)


def offered_flows(spec: dict) -> set[str]:
    """The flows an end only offers (`next_flow`, engine 10): requires.flows lists them, but no run starts them."""
    return _on_routes(spec, "next_flow")


def endings(spec: dict) -> set[str]:
    """The outcome codes a run can end with: what `outcomes` declares, and each `end` a route names."""
    declared = spec.get("outcomes")
    return _on_routes(spec, "end") | (set(declared) if isinstance(declared, dict) else set())


def _on_routes(spec: dict, field: str) -> set[str]:
    """Every text `field` has on a route of the spec, its else and its ask's choices included."""
    found: set[str] = set()

    def walk(route) -> None:
        if not isinstance(route, dict):
            return
        if isinstance(route.get(field), str):
            found.add(route[field])
        walk(route.get("else"))
        ask = route.get("ask")
        if isinstance(ask, dict) and isinstance(ask.get("choices"), dict):
            for r in ask["choices"].values():
                walk(r)

    for st in spec.get("stages") or []:
        if isinstance(st, dict) and isinstance(st.get("routes"), dict):
            for r in st["routes"].values():
                walk(r)
    return found


def uses_routes(spec: dict) -> bool:
    """CatalogFlowSpec.UsesRoutes (CatalogFlowPolicy.cs:290-294 at b36f4da7): a version that follows the routing
    rules. A sub_flow or a for_each alone does not make one."""
    return (any(spec.get(k) is not None for k in USES_ROUTES_SPEC)
            or any(isinstance(s, dict) and (any(s.get(k) is not None for k in USES_ROUTES_STAGE) or s.get("finally") is True
                                            or any(isinstance(s.get(k), dict) for k in FILLED))
                   for s in spec.get("stages") or []))


USES_ROUTES_SPEC = ("loops", "outcomes", "inputs", "hashes")
USES_ROUTES_STAGE = ("routes", "result", "choices", "when", "output", "hash", "binds", "timeout", "call", "after",
                     "questions_from", "seats", "pass")


# --- routes (CatalogRoutes.cs, CatalogRouteConverter) ---------------------------------------------------------

class Route:
    """kind: next, goto, end, escalate, halt, ask, retry or invalid."""

    def __init__(self, kind, target=None, loop=None, other=None, reset=None, ask=None, choices=None,
                 reason=None, attempts=None, problem=None, orchestrator=False, questions_from=None, no_timeout=False,
                 accepts=False):
        self.kind, self.target, self.loop, self.other, self.reset = kind, target, loop, other, reset
        self.ask, self.choices, self.reason, self.attempts, self.problem = ask, choices, reason, attempts, problem
        # "answers": "orchestrator" (engine 15): the client's Orchestrator may pick a choice that keeps the run going.
        self.orchestrator, self.questions_from = orchestrator, questions_from
        self.no_timeout = no_timeout  # CatalogAsk.NoTimeout: "timeout": "none"
        self.accepts = accepts  # accepts_open_findings (engine 23), on a goto or an end


WORDS = {"next": ("next", None), "complete": ("end", COMPLETED), "escalate": ("escalate", None), "halt": ("halt", None),
         "ask": ("ask", None), "retry": ("retry", None)}


def parse(e) -> Route:
    try:
        if isinstance(e, str):
            if e not in WORDS:
                raise ValueError("not a route word (next, complete, escalate, halt, ask or retry)")
            kind, target = WORDS[e]
            return Route(kind, target=target, ask=kind == "ask")
        if isinstance(e, dict):
            return _parse_object(e)
        raise ValueError("a route is a word or an object")
    except ValueError as x:
        return Route("invalid", problem=str(x))


def _fields(e) -> dict:
    """CatalogRouteConverter.Fields: an object, each field once."""
    if not isinstance(e, dict):
        raise ValueError("an object is expected here")
    if getattr(e, "twice", False):
        raise ValueError("a field is written twice")
    return e


def _only(fields: dict, *known: str) -> None:
    if any(k not in known for k in fields):
        raise ValueError(f"only {', '.join(known)} may be used together here")


def _text(fields: dict, name: str) -> str:
    if not isinstance(fields[name], str):
        raise ValueError(f"{name} is a string")
    return fields[name]


def _accepts(fields: dict) -> bool:
    """CatalogRouteConverter.Accepts (CatalogRoutes.cs:228-230 at 5d2dfb92)."""
    if ACCEPTS in fields and fields[ACCEPTS] is not True:
        raise ValueError(f"{ACCEPTS} is true, or left out")
    return ACCEPTS in fields


def _parse_object(e: dict) -> Route:
    fields = _fields(e)
    if "goto" in fields:
        _only(fields, "goto", "loop", "else", "reset", ACCEPTS)
        target = _text(fields, "goto")
        loop = _text(fields, "loop") if "loop" in fields else None
        other = parse(fields["else"]) if "else" in fields else None
        reset = None
        if "reset" in fields:
            r = fields["reset"]
            if not (isinstance(r, list) and r and all(isinstance(x, str) for x in r)):
                raise ValueError("reset is a list of loop names")
            reset = list(r)
        return Route("goto", target=target, loop=loop, other=other, reset=reset, accepts=_accepts(fields))
    if "next_flow" in fields:
        raise ValueError("next_flow is not supported by this engine yet")
    if "end" in fields:
        _only(fields, "end", ACCEPTS)
        return Route("end", target=_text(fields, "end"), accepts=_accepts(fields))
    if "ask" in fields:
        _only(fields, "ask")
        ask = fields["ask"]
        if not isinstance(ask, dict):
            raise ValueError("ask is an object with choices, reason, timeout, answers and questions_from")
        _fields(ask)
        _only(ask, "choices", "reason", "timeout", "answers", "questions_from")
        # CatalogRoutes.cs:163-169. timeout and questions_from are later fields (later_fields), read here only so
        # that answers can be refused next to questions_from.
        if "timeout" in ask and _text(ask, "timeout") != NO_TIMEOUT:
            raise ValueError("timeout is none, or left out")
        if "answers" in ask and _text(ask, "answers") != ORCHESTRATOR:
            raise ValueError("answers is orchestrator, or left out")
        choices = {k: parse(v) for k, v in _fields(ask["choices"]).items()} if "choices" in ask else None
        reason = _text(ask, "reason") if "reason" in ask else None
        return Route("ask", ask=True, choices=choices, reason=reason, orchestrator="answers" in ask,
                     questions_from=ask.get("questions_from"), no_timeout=ask.get("timeout") == NO_TIMEOUT)
    if "retry" in fields:
        _only(fields, "retry")
        inner = _fields(fields["retry"])
        _only(inner, "attempts")
        if inner.get("attempts") != 1 or type(inner.get("attempts")) is not int:
            raise ValueError('retry takes only {"attempts": 1}')
        return Route("retry", attempts=1)
    raise ValueError("a route object holds goto, end, ask or retry")


# --- the checker (CatalogFlowPolicy.ValidateSpec and ValidateRoutes) -----------------------------------------

def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _is_id(v) -> bool:
    return isinstance(v, str) and ID.fullmatch(v) is not None


def _stage_id_ok(v) -> bool:
    """SanitizeIdentifier(v) == v: letters (any script), digits, . _ - :, at most 64, no space around."""
    if _blank(v) or v != v.strip() or len(v.encode("utf-16-le")) // 2 > 64:
        return False
    return all(c in "._-:" or (ord(c) <= 0xFFFF and (unicodedata.category(c).startswith("L") or unicodedata.category(c) == "Nd"))
               for c in v)


class Stage:
    def __init__(self, raw: dict):
        self.raw = raw
        self.id = raw.get("stage_id")
        self.kind = raw.get("kind")
        self.gate = self.kind == "gate"
        self.ai = self.kind in AI_KINDS
        self.only_on_fail = raw.get("only_on_fail") is True
        self.final = raw.get("finally") is True
        self.result = raw.get("result")
        self.choices = raw.get("choices")
        self.routes = {k: parse(v) for k, v in raw["routes"].items()} if raw.get("routes") is not None else None
        self.has_on_fail = isinstance(raw.get("on_fail"), dict)
        self.on_fail = raw["on_fail"]["goto"] if self.has_on_fail else None
        self.max_retries = raw.get("max_retries", DEFAULT_MAX_RETRIES)
        # CatalogStageSpec.Reads (CatalogFlowPolicy.cs:244): a sub-flow's own reads_stages, else the stage's.
        self.reads = (raw["sub_flow"].get("reads_stages") if isinstance(raw.get("sub_flow"), dict)
                      else None if raw.get("sub_flow") is not None else raw.get("reads_stages"))
        self.requires_approval = self.gate or not _blank(raw.get("human_approval_action"))
        self.sub_flow = raw.get("sub_flow") is not None
        self.calls_change = any(_call_changes(c) for c in _calls_of(raw))
        # ChangesSomething (CatalogFlowPolicy.Routes.cs:899-903 at b36f4da7; a read_only step changes nothing by its
        # tools, Routes.cs:903 at f61e0c2)
        self.changes_itself = (self.sub_flow or (raw.get("read_only") is not True
                                                 and any(t not in READ_ONLY_TOOLS for t in raw.get("allowed_tools") or []))
                               or not _blank(raw.get("action_key")) or not _blank(raw.get("human_approval_action")))
        self.changes = self.changes_itself or self.calls_change
        self.when = raw.get("when") is not None
        self.hash_match = isinstance(raw.get("hash"), dict) and raw["hash"].get("match") is not None
        self.for_each = raw.get("for_each") is not None
        self.per_target = self.sub_flow and self.for_each  # RunsFlowPerTarget (CatalogFlowPolicy.EachChild.cs:32)
        self.timeout = raw.get("timeout")
        # AsksLocalText (CatalogFlowPolicy.Fill.cs:18)
        self.asks_local_text = isinstance(raw.get("human_approval_question"), dict) or raw.get("questions_from") is not None
        self.questions_from = _stage_of(raw.get("questions_from"))
        self.asks_questions = raw.get("questions_from") is not None  # as tamma's QuestionsFrom is not null
        self.needed = _needed_by(raw)

    def reads_when_sent_back(self, at: int, read: int, rid) -> bool:
        """Tam-ma/tamma#821: a step a model works on may read a later stage, which tells it why it was sent back;
        the first time round that stage has not run, and the run leaves it out. Not a stage that needs its output
        (a fill or questions from it), cleanup, an undo, a sub-flow, a loop over items or a changing call."""
        return (read > at and self.ai and not (self.sub_flow or self.for_each or self.only_on_fail or self.final)
                and not self.calls_change and rid not in self.needed
                and not any(_asks_from(r, rid) for r in (self.raw.get("routes") or {}).values()))

    def route_for(self, key: str) -> Route | None:
        """RouteFor: on_fail is another spelling of routes.failed."""
        r = (self.routes or {}).get(key)
        if r is None and key == FAILED and self.has_on_fail:
            r = Route("goto", target=self.on_fail)
        return r


def _calls_of(raw: dict) -> list:
    """CallsOf (CatalogFlowPolicy.Calls.cs:16-17): the call, else the calls of after."""
    if isinstance(raw.get("call"), dict):
        return [raw["call"]]
    return [c for c in raw.get("after") or [] if isinstance(c, dict)] if isinstance(raw.get("after"), list) else []


def _call_changes(call: dict) -> bool:
    """CatalogCall.Changes (CatalogCalls.cs:32-35): a verify_gate changes nothing (Verify, :104); a known key says
    whether it does; a key nobody knows does."""
    kind, key = call.get("type"), call.get("key")
    if kind == "verify_gate":
        return False
    return key not in CALLS_THAT_CHANGE_NOTHING.get(kind, ())


def _fills(raw: dict) -> list[str]:
    """TemplatesOf (CatalogFlowPolicy.Fill.cs:20-28): the brief, the question, and each fill among the calls' params."""
    out = [raw[k]["fill"] for k in FILLED if isinstance(raw.get(k), dict) and isinstance(raw[k].get("fill"), str)]
    for c in _calls_of(raw):
        for v in (c.get("params") or {}).values() if isinstance(c.get("params"), dict) else []:
            for e in v if isinstance(v, list) else [v]:
                if isinstance(e, dict) and isinstance(e.get("fill"), str):
                    out.append(e["fill"])
    return out


def _needed_by(raw: dict) -> set:
    """NeededBy (CatalogFlowPolicy.Fill.cs:31-33): the stages a filled text or the questions cannot do without."""
    found = set()
    for text in _fills(raw):
        found |= {stage for stage, _ in _placeholders(text) if stage is not None}
    if isinstance(_stage_of(raw.get("questions_from")), str):
        found.add(_stage_of(raw.get("questions_from")))
    return found


def _placeholders(text: str) -> list:
    """CatalogPlaceholders.Read (CatalogFill.cs:92-102): (stage, field) for each placeholder, stage None for an
    input; none at all when a brace is not part of a placeholder or a placeholder is not a name, a dot and a name."""
    if "{" in PLACEHOLDER.sub("", text) or "}" in PLACEHOLDER.sub("", text):
        return []
    found = []
    for m in PLACEHOLDER.finditer(text):
        dot = m[1].rfind(".")
        if not (dot > 0 and _is_id(m[1][dot + 1:])):  # Split, CatalogFill.cs:105-106
            return []
        found.append((None if m[1][:dot] == "input" else m[1][:dot], m[1][dot + 1:]))
    return found


def _stage_of(source):
    return source.get("stage") if isinstance(source, dict) else None


def _asks_from(route, rid) -> bool:
    """AsksFrom: an ask on this route, its else or one of its choices takes its questions from stage `rid`."""
    if not isinstance(route, dict):
        return False
    ask = route.get("ask") if isinstance(route.get("ask"), dict) else {}
    choices = ask.get("choices") if isinstance(ask.get("choices"), dict) else {}
    return (_stage_of(ask.get("questions_from")) == rid or _asks_from(route.get("else"), rid)
            or any(_asks_from(c, rid) for c in choices.values()))


def validate(spec) -> list[str]:
    """CatalogFlowPolicy.ValidateSpec, for any spec; the routing rules for one that uses routes. [] when valid.
    The older rules (on_fail, reads_stages) of a version without routes are not ported here."""
    try:
        raw = read(spec)
    except Invalid as e:
        return [f"catalog spec JSON is invalid: {e}"]
    errors: list[str] = []
    if not raw.get("stages"):
        return ["catalog spec must define at least one stage"]
    if len(raw["stages"]) > MAX_STAGES:
        errors.append(f"catalog spec exceeds maximum stage count ({MAX_STAGES})")
    ids: set = set()
    for n, s in enumerate(raw["stages"], 1):
        sid = s.get("stage_id")
        if _blank(sid):
            errors.append(f"stage {n}: stage_id is required")
        elif sid in ids:
            errors.append(f"stage {n}: stage_id repeats an earlier one")
        else:
            ids.add(sid)
        if _blank(s.get("title")):
            errors.append(f"stage {n}: title is required")
        role = s.get("role")
        if _blank(role) or role.strip() not in ROLES:
            errors.append(f"stage {n}: role is not one of the 15 canonical roles")
        if s.get("kind") not in KINDS:
            errors.append(f"stage {n}: kind is not one of {', '.join(KINDS)}")
        if s.get("proof_kind") not in (None, "", *PROOF_KINDS):
            errors.append(f"stage {n}: proof_kind is not a known proof kind")
        tier = s.get("recommended_tier")
        if tier is not None and tier.strip().lower() not in TIERS:
            errors.append(f"stage {n}: recommended_tier is not a known tier")
    for n, s in enumerate(raw["stages"], 1):
        if not _blank(s.get("on_revise_stage")) and s["on_revise_stage"] not in ids:
            errors.append(f"stage {n}: on_revise_stage does not match any stage_id")
    errors += _accepts_on_fail(raw)
    errors += _mixed_reads(raw)
    if uses_routes(raw):
        _validate_routes(raw, errors)
    return errors


def _accepts_on_fail(raw: dict) -> list[str]:
    """ValidateNobodyChoosesOnFail (CatalogFlowPolicy.cs:666-672 at 5d2dfb92): nobody chooses an on_fail, so it never
    has the field, whatever its value. For every spec, with or without routes."""
    return [f"stage {n}: on_fail: {ONLY_A_PERSON_ACCEPTS}" for n, s in enumerate(raw["stages"] or [], 1)
            if isinstance(s.get("on_fail"), dict) and ACCEPTS in s["on_fail"]]


def _accepts_problems(raw: dict) -> list[str]:
    """The rules of accepts_open_findings on the routes of a spec with later fields, which _validate_stage does not
    see: the route can have the field, it is true, and a person picks the route (ValidateRoute,
    CatalogFlowPolicy.Routes.cs:743 at 5d2dfb92). It walks the routes as written, as parse refuses an end's next_flow."""
    errors = []

    def walk(route, at: str, by_person: bool) -> None:
        if not isinstance(route, dict):
            return
        ask = route["ask"] if isinstance(route.get("ask"), dict) else {}
        if ACCEPTS in route or ACCEPTS in ask:
            readable = route
            if "next_flow" in route and "end" in route and not getattr(route, "twice", False):
                readable = {k: v for k, v in route.items() if k != "next_flow"}
            problem = parse(readable).problem
            if problem or not by_person:
                errors.append(f"{at}: {problem or ONLY_A_PERSON_ACCEPTS}")
        walk(route.get("else"), at, by_person)
        if isinstance(ask.get("choices"), dict):
            for choice in ask["choices"].values():
                walk(choice, at, True)

    for i, s in enumerate(raw["stages"]):
        stage = Stage(s)
        for n, (key, route) in enumerate((s.get("routes") or {}).items(), 1):
            walk(route, f"stage {i + 1}: {_route_name(stage, key, n)}", key in (stage.choices or {}))
    return errors


def _mixed_reads(raw: dict) -> list[str]:
    """CatalogFlowPolicy.SubFlows.cs:76 at b36f4da7: a sub-flow names what it reads in sub_flow.reads_stages."""
    return [f"stage {n}: reads_stages cannot be used with sub_flow; use sub_flow.reads_stages"
            for n, s in enumerate(raw["stages"] or [], 1) if s.get("sub_flow") is not None and s.get("reads_stages") is not None]


UNWALKABLE = ("depth", "stages.sub_flow.reads_stages", "stages.call", "stages.after")


def reach_problems(spec) -> list[str]:
    """For a spec with later fields (later_fields), whose other rules only tamma's checker applies: the rules of
    accepts_open_findings (_accepts_on_fail, _accepts_problems), the sub-flow reads rule (SubFlows.cs:76), and for
    a routed spec the replaced fields (Routes.cs:553-561), ValidateReadsStages'
    rules and the reach rule (Routes.cs:795-809), all at b36f4da7. [] for a spec without routes, or one this module
    cannot read, which tamma's checker reports, except what it cannot walk at all (UNWALKABLE)."""
    try:
        raw = read(spec)
    except Invalid as e:
        # What this module cannot walk without crashing is refused here; tamma's checker reports the rest.
        return [f"catalog spec JSON is invalid: {e}"] if str(e) in UNWALKABLE else []
    if not raw.get("stages"):
        return []
    errors = _accepts_on_fail(raw) + _mixed_reads(raw)  # ValidateSubFlows (CatalogFlowPolicy.cs:570) comes before UsesRoutes decides
    if not uses_routes(raw):
        return errors
    errors += _replaced_fields(raw) + _accepts_problems(raw)
    stages = [Stage(s) for s in raw["stages"]]
    if len({s.id for s in stages}) == len(stages):
        # The other graph rules are tamma's to apply to such a spec; ValidateReadsStages' and the reach rule stay.
        _validate_graph(raw, stages, [], errors)
    return errors


def _replaced_fields(raw: dict) -> list[str]:
    """ValidateReplacedFields (CatalogFlowPolicy.Routes.cs:553-561): fields a version with routes may not use."""
    errors = []
    if "max_revise_rounds" in raw:
        errors.append("max_revise_rounds cannot be used with routes; name a loop instead")
    for n, s in enumerate(raw["stages"], 1):
        for f in REPLACED_STAGE_FIELDS:
            if f in s:
                errors.append(f"stage {n}: {f} cannot be used with routes")
    return errors


def _index(stages: list[Stage], sid) -> int:
    if _blank(sid):
        return END
    return next((i for i, s in enumerate(stages) if s.id == sid), END)


def _next(stages: list[Stage], start: int, wanted) -> int:
    return next((i for i in range(start + 1, len(stages)) if wanted(stages[i])), END)


def next_normal(stages, start):
    return _next(stages, start, lambda s: not s.only_on_fail and not s.final)


def next_finally(stages, start):
    return _next(stages, start, lambda s: s.final)


def next_in_undo(stages, start):
    n = _next(stages, start, lambda s: not s.final)
    return n if n != END and stages[n].only_on_fail else END


def may_run_nothing(stages: list[Stage], start: int) -> bool:
    """MayRunNothing (CatalogFlowPolicy.When.cs:158-163): no stage from `start` on always runs; each has a `when`."""
    i = start
    while i != END:
        if not stages[i].when:
            return False
        i = next_normal(stages, i)
    return True


def _complete_outcome(raw: dict, outcome) -> bool:
    return outcome == COMPLETED or (outcome is not None and (raw.get("outcomes") or {}).get(outcome) == "complete")


def reserved_keys(stage: Stage) -> list[str]:
    keys = [FAILED]
    if stage.gate:
        keys.append(TIMED_OUT)
        if stage.choices is None:
            keys += [PASS, DENIED]
        return keys
    if stage.result is None:
        keys.append(PASS)
    keys += [REVISE, BLOCKED, DENIED, NEEDS_APPROVAL]
    if stage.requires_approval:
        keys.append(TIMED_OUT)
    return keys


def declared_keys(stage: Stage) -> list:
    return list(stage.result or []) + list(stage.choices or {})


def _validate_routes(raw: dict, errors: list[str]) -> None:
    errors += _replaced_fields(raw)
    loops = raw.get("loops")
    if loops is not None:
        if len(loops) > MAX_LOOPS:
            errors.append(f"loops: at most {MAX_LOOPS}")
        for name, loop in loops.items():
            if not _is_id(name):
                errors.append("loops: a name is lower-case letters, digits, _ and -, at most 32, starting with a letter")
            if not (isinstance(loop, dict) and (loop.get("max") is None or 1 <= loop["max"] <= MAX_LOOP_COUNT)):
                errors.append(f"loops: max is 1 to {MAX_LOOP_COUNT}")
    outcomes = raw.get("outcomes")
    if outcomes is not None:
        if len(outcomes) > MAX_OUTCOMES:
            errors.append(f"outcomes: at most {MAX_OUTCOMES}")
        for name, end in outcomes.items():
            if not _is_id(name):
                errors.append("outcomes: a name is lower-case letters, digits, _ and -, at most 32, starting with a letter")
            if end not in ("complete", "escalate"):
                errors.append("outcomes: each is complete or escalate")
            if name == COMPLETED and end != "complete":
                errors.append(f"outcomes: {COMPLETED} is always complete")

    stages = [Stage(s) for s in raw["stages"]]
    if sum(s.final for s in stages) > MAX_FINALLY:
        errors.append(f"at most {MAX_FINALLY} stages may be finally")
    if next_normal(stages, -1) == END:
        errors.append("catalog spec needs at least one stage without only_on_fail or finally")
    if any(s.has_on_fail for s in stages) and any(FAILED in (s.routes or {}) for s in stages):
        errors.append("a version uses either on_fail or routes.failed, not both")
    for i in range(len(stages)):
        _validate_stage(raw, stages, i, errors)
    if errors:  # the graph checks need every target to exist
        return
    _validate_graph(raw, stages, errors)


def _key_name(stage: Stage, key: str) -> str:
    """A route key by where the stage declares it, as a definition's own values never go into a message."""
    if key in RESERVED:
        return key
    if key in (stage.result or []):
        return f"result {list(stage.result).index(key) + 1}"
    return f"choice {list(stage.choices or {}).index(key) + 1}"


def _route_name(stage: Stage, key: str, n: int) -> str:
    """The stage's `n`th route for a message, also when its key is a sub-flow's ending or not one the stage declares."""
    if key in RESERVED or (stage.sub_flow and key in CHILD_ENDINGS):
        return f"routes.{key}"  # the engine's own names
    if key in declared_keys(stage):
        return f"the route of {_key_name(stage, key)}"
    return f"route {n}"  # an ending the child flow declares: its name is a definition's own value


def _validate_stage(raw: dict, stages: list[Stage], index: int, errors: list[str]) -> None:
    stage = stages[index]
    loops = raw.get("loops") or {}

    def error(text: str) -> None:
        errors.append(f"stage {index + 1}: {text}")

    def check_ids(field: str, values) -> None:
        for n, v in enumerate(values, 1):
            if not _is_id(v):
                error(f"{field}: an id is lower-case letters, digits, _ and -, at most 32, starting with a letter")
            elif v in RESERVED:
                error(f"{field}: value {n} is a reserved key")

    if stage.result is not None:
        results = stage.result
        if stage.gate:
            error("a gate has choices, not a result")
        if not 0 < len(results) <= MAX_RESULTS:
            error(f"result lists 1 to {MAX_RESULTS} values")
        if len(set(results)) != len(results):
            error("result repeats a value")
        check_ids("result", results)
    if stage.choices is not None:
        choices = stage.choices
        if not stage.gate:
            error("choices are only allowed on a gate")
        if stage.only_on_fail:
            error("an only_on_fail gate has no choices of its own; it is approved or declined")
        if not 0 < len(choices) <= MAX_CHOICES:
            error(f"choices lists 1 to {MAX_CHOICES} choices")
        if any(_blank(label) or len(label.encode("utf-16-le")) // 2 > MAX_CHOICE_LABEL
               or any(unicodedata.category(c) == "Cc" for c in label) for label in choices.values()):
            error(f"a choice label is one line of 1 to {MAX_CHOICE_LABEL} characters")
        check_ids("choices", choices)
    if stage.final:
        if stage.gate:
            error("a finally stage cannot be a gate")
        if stage.only_on_fail:
            error("a stage is either finally or only_on_fail")
        if stage.has_on_fail:
            error("a finally stage cannot have on_fail")
    if stage.has_on_fail:
        if stage.max_retries > 0:
            error("on_fail goes to the undo at once, so max_retries must be 0; use routes.failed to retry first")
        target = _index(stages, stage.on_fail)
        if stage.only_on_fail:
            error("an only_on_fail stage cannot have on_fail; a failed undo stops the run")
        elif target < 0:
            error("on_fail.goto does not match any stage_id")
        elif not stages[target].only_on_fail:
            error("on_fail.goto must name a stage with only_on_fail")
        elif target <= index:
            error("on_fail.goto must name a later stage")

    routes = stage.routes or {}
    if len(routes) > MAX_ROUTES:
        error(f"routes holds at most {MAX_ROUTES}")
    declared = declared_keys(stage)
    for missing in dict.fromkeys(declared):
        if missing not in routes:
            error(f"routes has no route for {_key_name(stage, missing)}")
    reserved = reserved_keys(stage)

    def check_route(route: Route | None, key: str, by_person: bool, elses: int) -> None:
        at = f"routes.{key}" if key in RESERVED else f"the route of {_key_name(stage, key)}"
        if route is None or route.kind == "invalid":
            error(f"{at}: {route.problem if route and route.problem else 'a route is a word or an object'}")
            return
        if stage.final and route.kind != "next":
            error(f"{at}: a finally stage only goes to next")
            return
        if stage.only_on_fail and route.kind not in ("next", "escalate", "halt"):
            error(f"{at}: an only_on_fail stage only goes to next, escalate or halt")
            return
        if route.accepts and not by_person:  # CatalogFlowPolicy.Routes.cs:743 at 5d2dfb92
            error(f"{at}: {ONLY_A_PERSON_ACCEPTS}")
        # A step that did not succeed must not become a finished run without a person's say.
        completes = (_complete_outcome(raw, route.target) if route.kind == "end"
                     else route.kind == "next" and next_normal(stages, index) == END)
        if completes and not by_person and not stage.final and not stage.only_on_fail and key in RESERVED and key != PASS:
            error(f"{at}: only a pass, a result or a person's choice may complete the run")
        if key == NEEDS_APPROVAL and route.kind == "next" and not by_person and not stage.final:
            error(f"{at}: an action that still needs approval is not done, so the run cannot go on to next")
        if route.kind == "goto":
            check_goto(route, key, at, by_person, elses)
        elif route.kind == "end":
            if route.target != COMPLETED and route.target not in (raw.get("outcomes") or {}):
                error(f"{at}: end does not name a declared outcome")
        elif route.kind == "retry" and not by_person:
            error(f"{at}: retry is only for a person's choice; use max_retries")
        elif route.kind == "ask":
            if route.reason is not None and not _is_id(route.reason):
                error(f"{at}: the ask reason is not an id")
            # CatalogFlowPolicy.Routes.cs:718-719 (tamma#826)
            if route.orchestrator and route.questions_from is not None:
                error(f"{at}: questions_from asks the person, so answers must not be orchestrator")
            if route.orchestrator and key == NEEDS_APPROVAL:
                error(f"{at}: only a person approves, so answers must not be orchestrator")
            if route.choices is None:
                return
            if not 0 < len(route.choices) <= MAX_CHOICES:
                error(f"{at}: an ask has 1 to {MAX_CHOICES} choices")
            for cid, choice in route.choices.items():
                if not _is_id(cid):
                    error(f"{at}: a choice is not an id")
                check_route(choice, key, True, 0)

    def check_goto(route: Route, key: str, at: str, by_person: bool, elses: int) -> None:
        target = _index(stages, route.target)
        if target < 0:
            error(f"{at}: goto does not match any stage_id")
        elif stages[target].final:
            error(f"{at}: a finally stage runs by itself, so goto must not name it")
        elif stages[target].only_on_fail:
            if key not in (FAILED, DENIED, TIMED_OUT):
                error(f"{at}: only failed, denied and timed_out may go to an only_on_fail stage")
            elif target <= index:
                error(f"{at}: an only_on_fail stage must come later than the stage it undoes")
        elif target <= index and route.loop is None:
            error(f"{at}: going back needs a loop")
        if route.loop is not None and route.loop not in loops:
            error(f"{at}: loop is not declared")
        if route.reset is not None:
            if not by_person:
                error(f"{at}: only a person's choice may reset a loop")
            if any(r not in loops for r in route.reset):
                error(f"{at}: reset names a loop that is not declared")
        if route.other is None:
            return
        if route.loop is None:
            error(f"{at}: else needs a loop")
        elif route.other.loop == route.loop:
            error(f"{at}: else must not use the same loop")
        if elses >= MAX_ELSES:
            error(f"{at}: at most {MAX_ELSES} elses")
        else:
            check_route(route.other, key, by_person, elses + 1)

    for key, route in routes.items():
        if key in (HASH_CHANGED, DEPTH_LIMIT):
            error(f"routes.{key} is not supported by this engine yet")
        elif key not in declared and key not in reserved:
            error(f"routes.{key} cannot fire on this stage" if key in RESERVED
                  else "routes has a key that is not a reserved key, a declared result or a choice")
        else:
            check_route(route, key, stage.choices is not None and key in stage.choices, 0)


def undo_of(stages: list[Stage], stage: Stage) -> int:
    """The first undo stage a stage's failed route can lead to."""
    def find(route: Route | None) -> int:
        if route is None:
            return END
        if route.kind == "goto":
            t = _index(stages, route.target)
            if t >= 0 and stages[t].only_on_fail:
                return t
        other = find(route.other)
        if other != END:
            return other
        for choice in (route.choices or {}).values():
            found = find(choice)
            if found != END:
                return found
        return END
    return find(stage.route_for(FAILED))


def graph_keys(stage: Stage) -> list:
    """ReservedKeysOf then DeclaredKeysOf (CatalogFlowPolicy.Routes.cs:564-590 at b36f4da7), with the keys of the
    later fields: a sub-flow's depth_limit and its child's endings, a gate without a timeout, and hash_changed."""
    keys = [FAILED]
    if stage.sub_flow:
        keys.append(DEPTH_LIMIT)
    elif stage.gate:
        if stage.timeout != NO_TIMEOUT:
            keys.append(TIMED_OUT)
        if stage.choices is None:
            keys += [PASS, DENIED]
    else:
        if stage.result is None:
            keys.append(PASS)
        keys += [REVISE, BLOCKED, DENIED, NEEDS_APPROVAL]
        if stage.requires_approval:
            keys.append(TIMED_OUT)
        if stage.hash_match:
            keys.append(HASH_CHANGED)
    if stage.per_target:
        return keys + list(CHILD_ENDINGS)
    if stage.sub_flow:
        return keys + list(dict.fromkeys([*CHILD_ENDINGS, *(k for k in (stage.raw.get("routes") or {}) if k not in RESERVED)]))
    return keys + declared_keys(stage)


def edges_of(stages: list[Stage], index: int, unasked: bool = False) -> tuple[set, set]:
    """EdgesOf (CatalogFlowPolicy.Routes.cs:914-1009 at b36f4da7), its Ran and NotRan: every stage the run can go
    to after a step that ran, and after one that did not start, and END. With `unasked`, without the ways back that a
    person picks (StageEdges.Unasked, :1098 and :1165-1170 at 5d2dfb92)."""
    stage = stages[index]
    ran_edges: set = set()
    not_ran: set = set()
    if stage.final:
        return {END}, set()
    fired: set = set()

    def to(target: int, ran: bool, by_person: bool = False) -> None:
        if unasked and by_person and target <= index:
            return
        # Without a start, an undo is entered only for earlier work (:958).
        if stage.per_target and target != END and stages[target].only_on_fail:
            ran = True
        (ran_edges if ran else not_ran).add(target)

    def falls_back_on_failed(key: str) -> bool:
        return key in (REVISE, HASH_CHANGED) or (stage.gate and (key == TIMED_OUT or (key == DENIED and stage.route_for(FAILED) is not None)))

    def fire(key: str, ran: bool) -> None:
        if (key, ran) in fired:
            return
        fired.add((key, ran))
        route = stage.route_for(key)
        if route is not None:
            add(route, key, ran, key in (stage.choices or {}))
        elif key == PASS:
            add(Route("next"), key, ran)
        elif key == NEEDS_APPROVAL and not stage.only_on_fail:
            fire(DENIED, ran)
        elif falls_back_on_failed(key):
            fire(FAILED, ran)
        else:
            to(END, ran)

    def add(route: Route, key: str, ran: bool, by_person: bool = False) -> None:
        if route.kind == "next":
            to(next_in_undo(stages, index) if stage.only_on_fail else next_normal(stages, index), ran)
        elif route.kind == "goto":
            to(_index(stages, route.target), ran, by_person)
            if route.other is not None:
                add(route.other, key, ran, by_person)
            elif route.loop is None:
                pass
            elif key == FAILED:
                to(END, ran)
            else:
                fire(FAILED, ran)
        elif route.kind == "ask":
            if route.choices is not None:
                for choice in route.choices.values():
                    add(choice, CHOICE, ran, True)
            else:
                to(END, ran)
            undo = undo_of(stages, stage)
            # Unanswered, it leads to the undo of the failed route (:999-1000).
            if ran and (not route.no_timeout or route.questions_from is not None) and undo != END:
                to(undo, ran)
            elif route.questions_from is not None:
                to(END, ran)
        elif route.kind == "retry":
            pass
        else:
            to(END, ran)

    for key in graph_keys(stage):
        # A gate fails only where another key falls back on failed, or when it cannot show its question (:931).
        if stage.gate and key == FAILED and not stage.asks_local_text:
            continue
        # A sub-flow per target fails only when it could not start (:936).
        fire(key, key != DEPTH_LIMIT and not (key == FAILED and stage.per_target))
        if key == HASH_CHANGED:  # noticed before the step starts: only a route of its own goes anywhere (:938-942)
            if stage.route_for(key) is None:
                to(END, False)
            else:
                fire(key, False)
        if not stage.gate and stage.requires_approval and key in (DENIED, TIMED_OUT):
            fire(key, False)
    if not stage.gate and stage.asks_local_text:  # the question before the step could not be shown (:949)
        to(END, False)
    if stage.only_on_fail and stage.for_each:  # :950
        fire(PASS, False)
    return ran_edges, not_ran


def _walk(start: int, nxt) -> set:
    seen = {start}
    queue = [start]
    while queue:
        at = queue.pop(0)
        if at == END:
            continue
        for t in nxt(at):
            if t not in seen:
                seen.add(t)
                queue.append(t)
    return seen


def _validate_graph(raw: dict, stages: list[Stage], errors: list[str], reach_errors: list[str] | None = None) -> None:
    """The graph rules; the reads rules' and the reach rule's errors go to `reach_errors` when it is given."""
    reach_errors = errors if reach_errors is None else reach_errors
    split = [edges_of(stages, i) for i in range(len(stages))]
    edges = [ran | not_ran for ran, not_ran in split]
    entry = next_normal(stages, -1)
    # StageGraph._skips (CatalogFlowPolicy.Routes.cs:846): where a run goes on when a stage's `when` does not hold.
    # Walk (:886-898) takes them from every stage it passes.
    skips = [{next_normal(stages, i)} if s.when else set() for i, s in enumerate(stages)]

    def reach(start: int) -> set:
        return _walk(start, lambda at: edges[at] | skips[at])

    reached = reach(entry)
    for i, s in enumerate(stages):
        if s.final or i in reached:
            continue
        errors.append(f"stage {i + 1}: only_on_fail, but no failed, denied or timed_out route leads to it" if s.only_on_fail
                      else f"stage {i + 1}: no route leads to it")
    ends = {END}
    while True:
        more = [i for i in range(len(stages)) if i not in ends and edges[i] & ends]
        if not more:
            break
        ends.update(more)
    for stuck in sorted(i for i in reached if i != END and i not in ends):
        errors.append(f"stage {stuck + 1}: none of its routes ever ends the run")

    _validate_reads(stages, reach_errors, lambda a, b: stages[b].final or any(e != END and b in reach(e) for e in edges[a]))

    def can_skip(read: int, reader: int) -> bool:
        """True when some way to the reader has no output of the stage it reads."""
        if stages[read].final:  # finally stages all run in turn; only an approval of its own stops one
            return stages[read].requires_approval
        # The budget can send a run from a gate to the undo of its failed route.
        seen = _walk(entry, lambda at: (split[at][1] if at == read
                     else edges[at] | {undo_of(stages, stages[at])} if stages[at].gate else edges[at]) | skips[at])
        # The budget can end a run after any step, and then the finally stages come next.
        if stages[reader].final:
            return any(at == END or (at != read and not stages[at].gate) for at in seen)
        return reader in seen

    # CatalogFlowPolicy.Routes.cs:795-809 at b36f4da7: what a stage that changes something reads, and what a stage
    # that changes nothing needs in its texts or questions (NeededBy, whether or not it reads it), must not be
    # skippable on the way to it.
    for i, s in enumerate(stages):
        reads = s.reads if isinstance(s.reads, list) else []
        for r in reads if s.changes else sorted(s.needed):
            j = _index(stages, r)
            if r not in s.needed and s.reads_when_sent_back(i, j, r):
                continue
            if j >= 0 and j != i and can_skip(j, i):
                what = (f"reads_stages {reads.index(r) + 1} names stage {j + 1}" if s.changes or r in reads
                        else f"a text of this stage needs stage {j + 1}")
                why = "this stage changes something" if s.changes else "a text of this stage needs it"
                reach_errors.append(f"stage {i + 1}: {what}, which can be skipped on the way here"
                                    + ("" if what.startswith("a text") else f", and {why}"))


def _validate_reads(stages: list[Stage], errors: list[str], can_run_before) -> None:
    """ValidateReadsStages, with the routing graph's idea of which stage can run before which."""
    for i, s in enumerate(stages):
        reads = s.reads
        if not reads:
            continue
        # ValidateReadsStages: a stage with a call or a sub-flow, and a gate that shows a filled text or questions.
        if not (s.ai or s.sub_flow or s.raw.get("call") is not None
                or isinstance(s.raw.get("human_approval_question"), dict) or s.questions_from is not None):
            errors.append(f"stage {i + 1}: reads_stages is only allowed on work and review_vote stages, a stage with call, and a gate that shows a filled text or questions")
        if len(reads) > MAX_READS:
            errors.append(f"stage {i + 1}: reads_stages names more than {MAX_READS} stages")
            continue
        seen: set = set()
        for k, r in enumerate(reads, 1):
            if r is None or not _stage_id_ok(r):
                errors.append(f"stage {i + 1}: reads_stages holds a value that is not a stage id (letters, digits, . _ - :, at most 64)")
                continue
            if r in seen:
                errors.append(f"stage {i + 1}: reads_stages {k} repeats an earlier one")
                continue
            seen.add(r)
            j = _index(stages, r)
            if j < 0:
                errors.append(f"stage {i + 1}: reads_stages {k} does not match any stage_id")
            elif j == i:
                errors.append(f"stage {i + 1}: reads_stages must not name the stage itself")
            elif stages[j].gate and not stages[j].asks_questions:  # a gate with questions_from keeps the answers
                errors.append(f"stage {i + 1}: reads_stages {k} names stage {j + 1}, which is a gate and has no output")
            elif stages[j].only_on_fail and not s.only_on_fail and not s.final:
                errors.append(f"stage {i + 1}: reads_stages {k} names stage {j + 1}, which runs only after a failure")
            elif stages[j].only_on_fail and not s.final and not all(
                    x.only_on_fail or x.final for x in stages[min(i, j):max(i, j) + 1]):
                errors.append(f"stage {i + 1}: reads_stages {k} names stage {j + 1}, which belongs to another undo")
            elif stages[j].final and not (s.final and j < i):
                errors.append(f"stage {i + 1}: reads_stages {k} names stage {j + 1}, which runs only at the end")
            elif not can_run_before(j, i):
                errors.append(f"stage {i + 1}: reads_stages {k} names stage {j + 1}, which always runs later")


# --- asks the Orchestrator may answer (tamma#826, engine 15) ---------------------------------------------------
# What the cell does at run time, for a flow's own tests and reviews; the checker above refuses only what
# CatalogFlowPolicy.Routes.cs:718-719 refuses.

def keeps_going(raw: dict, stages: list[Stage], index: int, route: Route | None) -> bool:
    """KeepsGoing (CatalogFlowPolicy.Routes.cs:461-472): the Orchestrator may pick this route. Not when it could
    end the run (escalate, halt, end; a next or goto with no stage from there on that always runs; a goto to an
    only_on_fail stage, which undoes and ends; a loop with a max whose else is one of these, or that has none), nor
    a retry of a step with a hash to match: whether its lock has an approval (MatchProblem,
    CatalogFlowPolicy.Hashes.cs:77) is in the run, which this module does not read, so the person decides. Nor a
    route that accepts open findings (engine 23, Routes.cs:513 at 5d2dfb92), whatever its loop has left."""
    if route is None or route.accepts:
        return False
    if route.kind == "ask":
        return True
    if route.kind == "retry":
        return not stages[index].hash_match
    if route.kind == "next":
        return not may_run_nothing(stages, next_normal(stages, index))
    if route.kind == "goto":
        to = _index(stages, route.target)
        loop = (raw.get("loops") or {}).get(route.loop) if route.loop is not None else None
        return (to >= 0 and not stages[to].only_on_fail and not may_run_nothing(stages, to)
                and (not isinstance(loop, dict) or loop.get("max") is None or keeps_going(raw, stages, index, route.other)))
    return False


def _ask_reached(route: Route | None) -> Route | None:
    """The ask a route leads to: the route itself, or through a goto, the ask of its else, which the run takes
    once the loop has run out (before that it goes round the loop and asks nothing)."""
    while route is not None and route.kind == "goto":
        route = route.other
    return route if route is not None and route.kind == "ask" else None


def orchestrator_options(spec, stage_id: str, key: str, declined: bool = False) -> dict[str, bool]:
    """{option: the Orchestrator may pick it} of the ask that stage `stage_id`'s route `key` leads to, {} when it
    leads to none (AskWaitOf, CatalogFlowPolicy.Routes.cs:440-456). Through a goto with a loop, that is the ask of
    its else, once the loop has run out (_ask_reached). Only an ask with `answers` and not on
    needs_approval marks any; and none after a person declined an approval (`declined`, Routes.cs:180), which
    holds through a loop that ran out."""
    raw = loads(spec) if isinstance(spec, (str, bytes)) else spec  # also a spec with engine 6 to 11 fields
    stages = [Stage(s) for s in raw["stages"]]
    index = _index(stages, stage_id)
    ask = _ask_reached(stages[index].route_for(key)) if index >= 0 else None
    if ask is None:
        return {}
    approval = key == NEEDS_APPROVAL
    options = ask.choices if ask.choices is not None else (
        {CHOICE_APPROVE: Route("retry"), CHOICE_DENY: Route("escalate")} if approval
        else {CHOICE_RETRY: Route("retry"), CHOICE_ABORT: Route("escalate")})
    marks = ask.orchestrator and not approval and not declined
    return {k: marks and keeps_going(raw, stages, index, r) for k, r in options.items()}


def child_stop_may_cancel(stage: Stage) -> bool:
    """When a person stopped the child flow, an ask with `answers` that `halted` leads to is not asked: the run
    ends as cancelled (CatalogFlowPolicy.Routes.cs:165, SubFlows.cs:133). Through a goto with a loop, only once
    the loop has run out: until then the run goes round it, so this says the run may end so, not that it will."""
    ask = _ask_reached(stage.route_for(HALTED))
    return ask is not None and ask.orchestrator


def _label(choice: str) -> str:
    """LabelOf (CatalogFlowPolicy.Routes.cs:474-479)."""
    if choice == CHOICE_RETRY:
        return "Try again"
    if choice == CHOICE_ABORT:
        return "Stop the run"
    return choice[0].upper() + choice[1:].replace("_", " ").replace("-", " ")


def wait_options(marks: dict[str, bool]) -> list[dict]:
    """The wait's options as the cell sends them (OptionsJsonOf, DesktopWaitOption): `"orchestrator": true` on
    each the Orchestrator may pick, and no such field on the others."""
    return [{"id": k, "label": _label(k), **({"orchestrator": True} if m else {})} for k, m in marks.items()]


# --- marks that do nothing (Tam-ma/tamma eaf749c4, tamma#880, engine 22) ---------------------------------------
# keeps_going above is the released cell's rule. From tamma#880 on the Orchestrator starts no limit over, so more
# choices are the person's. idle_marks finds an ask whose every choice is the person's whatever the run's state is.
# findings asks it only of a version that declares that engine: an older cell may still let the Orchestrator pick there.
IDLE_MARKS_ENGINE = 22

# The calls that change nothing (CatalogCalls.cs:238 and :249 at eaf749c4) that came after CALLS_THAT_CHANGE_NOTHING.
LATER_CALLS_THAT_CHANGE_NOTHING = {("tracker_action", "forge.pr.checks.wait"), ("tracker_action", "local_flow.run")}


def _changes_again(stage: Stage) -> bool:
    """RepeatsChanges (CatalogFlowPolicy.ForEach.cs:157 at eaf749c4): a changing call, or a for_each that changes
    something, a flow per target included. ChangesAgain (Routes.cs:519-520) adds any sub-flow the run does not list
    as repeatable; that list is the run's, so a sub-flow alone does not count here."""
    return (stage.for_each and stage.changes_itself) or any(
        _call_changes(c) and (c.get("type"), c.get("key")) not in LATER_CALLS_THAT_CHANGE_NOTHING for c in _calls_of(stage.raw))


def may_keep_going(raw: dict, stages: list[Stage], index: int, route: Route | None) -> bool:
    """Whether KeepsGoing (CatalogFlowPolicy.Routes.cs:502-516 at eaf749c4) can be true in some state of the run.
    What the run holds counts as in the Orchestrator's favour: a try left (HasTryLeft, :492-495), a round left
    (HasRoundLeft, :250-251; a max of 0 never has one), an approved hash (MatchProblem) and a repeatable sub-flow.
    So a plain retry passes on a sub-flow, and on a failed route whose tries are mostly used up by then.
    Of RepeatsAChange (:514, :993) only a goto to the stage itself is mirrored; a longer way back over a stage that changes something passes
    here. tamma's checker refuses it in a version that declares engine 20 or later (OrchestratorRepeatProblems,
    :928-933); in an older one the run leaves that choice to the person.
    A route that accepts open findings (engine 23, :513 at 5d2dfb92) is always the person's; one whose else does is
    not, while a round is left."""
    if route is None or route.accepts:
        return False
    if route.kind == "ask":  # :505
        return True
    if route.kind == "retry":  # :506
        return route.attempts is None and not _changes_again(stages[index])
    if route.kind == "next":  # :507
        return not may_run_nothing(stages, next_normal(stages, index))
    if route.kind == "goto":
        most = ((raw.get("loops") or {}).get(route.loop) or {}).get("max") if route.loop is not None else None
        if route.reset or (route.loop is not None and most is None):
            return False  # :509
        to = _index(stages, route.target)  # :512-514
        if ((route.loop is None or most > 0) and to >= 0 and not stages[to].only_on_fail and not may_run_nothing(stages, to)
                and not (to == index and _changes_again(stages[index]))):
            return True
        return route.loop is not None and may_keep_going(raw, stages, index, route.other)  # :510, no round left
    return False  # :515: end, escalate, halt


def _idle_asks(raw: dict, stages: list[Stage], index: int, route: Route | None, key: str) -> list[bool]:
    """The marked asks on this route, its elses and its choices that have no choice the Orchestrator can ever pick: for
    each, whether one of its choices, an else there included, accepts open findings."""
    if route is None:
        return []
    found = _idle_asks(raw, stages, index, route.other, key)
    if route.kind != "ask":
        return found
    # MayPickItself (:485-487): not on needs_approval, and never abort (AutomaticAnswers.IsAbort). Nor after a person's
    # no (Declined, :192), the only thing that takes a gate's denied route (Decline, :450-452).
    persons = key == NEEDS_APPROVAL or (stages[index].gate and key == DENIED)
    # AskRoutes (:454-465): an ask without choices offers retry and abort.
    choices = route.choices if route.choices is not None else {CHOICE_RETRY: Route("retry"), CHOICE_ABORT: Route("escalate")}
    if route.orchestrator and (persons or not any(
            c.lower() != CHOICE_ABORT and may_keep_going(raw, stages, index, r) for c, r in choices.items())):
        found = [*found, any(_accepts_on_the_way(r) for r in choices.values())]
    # An ask behind a choice has the key of a picked route (ChoiceKey, :45), whatever led to the first one.
    return found + [a for r in choices.values() for a in _idle_asks(raw, stages, index, r, CHOICE)]


def _accepts_on_the_way(route: Route | None) -> bool:
    return route is not None and (route.accepts or _accepts_on_the_way(route.other))


def idle_marks(spec) -> list[str]:
    """Each route with an ask the Orchestrator may answer (`"answers": "orchestrator"`) but whose every choice is
    always the person's, so that the mark does nothing. One choice that can keep the run going is enough. [] for a
    spec this module cannot read, which the other rules report."""
    try:
        raw = read(spec)
    except Invalid:
        return []
    stages = [Stage(s) for s in raw.get("stages") or []]
    out = []
    for i, stage in enumerate(stages):
        for n, (key, route) in enumerate((stage.routes or {}).items(), 1):
            out += [f"stage {i + 1}: {_route_name(stage, key, n)}: answers is orchestrator, but every choice of this ask "
                    "is always the person's; "
                    f"leave answers out, or add a choice {f'without {ACCEPTS} ' if accepts else ''}that keeps the run going within its limits"
                    for accepts in _idle_asks(raw, stages, i, route, key)]
    return out


# --- engines (CatalogFlowPolicy.RequiredEngine, activity-catalog.json) --------------------------------------

def engine_fields(catalog: dict) -> dict[str, int]:
    """{"stages.routes": 5, ...}: the engine that added each catalog spec field, from tamma's activity catalog."""
    out = {}
    for e in catalog.get("engines") or []:
        for f in e.get("spec_fields_added") or []:
            out.setdefault(f, e["engine"])
    return out


# The fields under a route key, which a flow names itself: a table path cannot be looked up as written. tamma's
# HasOpenEndedAsk, HasQuestions, NextFlowsIn, HasOrchestratorAsk and HasAcceptsOpenFindings (at 5d2dfb92). A field with a
# wrong value counts too; the version is refused for that anyway.
ROUTE_FIELDS = {
    ASK_TIMEOUT_FIELD: lambda r: _asks(r, "timeout"),
    ASK_QUESTIONS_FIELD: lambda r: _asks(r, "questions_from"),
    NEXT_FLOW_FIELD: lambda r: _has(r, "next_flow"),
    ANSWERS_FIELD: lambda r: _asks(r, "answers"),
    ACCEPTS_FIELD: lambda r: _has(r, ACCEPTS),
}


def _loop_without_max(spec: dict) -> bool:
    """CatalogFlowPolicy.cs:620 at 5d2dfb92: a loop whose max is left out or null."""
    loops = spec.get("loops")
    return isinstance(loops, dict) and any(isinstance(l, dict) and l.get("max") is None for l in loops.values())


def _flow_per_target(spec: dict) -> bool:
    """RunsFlowPerTarget: a stage with both for_each and sub_flow."""
    return any(isinstance(s, dict) and s.get("for_each") is not None and s.get("sub_flow") is not None for s in _stages(spec))


DELIVERY_CALLS = ("push", "open_pull_request", "merge", "merge_pull_request")


def _revises_a_delivery(spec: dict) -> bool:
    """StageGraph.RevisesADelivery (CatalogFlowPolicy.Routes.cs:1013 at 5d2dfb92): the revise route of a push, a pull
    request or a merge (ChangeOf, :913-921) goes back, and the run comes to that stage again with nobody asked. In a
    valid version only that route may do so; False for a spec this module cannot read."""
    def delivers(s) -> bool:
        call = s.get("call") if isinstance(s, dict) else None
        return (isinstance(call, dict) and call.get("type") == "git_action" and call.get("key") in DELIVERY_CALLS
                and isinstance(s.get("routes"), dict) and "revise" in s["routes"]
                and s.get("for_each") is None and s.get("sub_flow") is None)
    if not any(delivers(s) for s in _stages(spec)):
        return False
    try:
        raw = read(spec)
    except Invalid:
        return False
    stages = [Stage(s) for s in raw["stages"]]

    def ways(at: int) -> set:
        ran, not_ran = edges_of(stages, at, unasked=True)
        return ran | not_ran | ({next_normal(stages, at)} if stages[at].when else set())

    for i, stage in enumerate(stages):
        route = stage.routes.get(REVISE) if delivers(stage.raw) else None
        while route is not None and route.kind == "goto":
            to = _index(stages, route.target)
            if 0 <= to <= i and i in _walk(to, ways):
                return True
            route = route.other
    return False


# The entries of tamma's engine table that name no literal path, by how a spec uses them.
def _nothing_to_commit(spec: dict) -> bool:
    """TakesNothingToDo (CatalogFlowPolicy.NothingToDo.cs at 314d8b4): a stage whose own call is the commit, with a route
    for nothing_to_do. On any other stage, or as a result the stage declares, it is a name the flow chose."""
    def takes(s) -> bool:
        call = s.get("call") if isinstance(s, dict) else None
        return (isinstance(call, dict) and call.get("type") == "git_action" and call.get("key") == "commit"
                and s.get("for_each") is None and isinstance(s.get("routes"), dict) and NOTHING_TO_DO in s["routes"]
                and not (isinstance(s.get("result"), list) and NOTHING_TO_DO in s["result"]))
    return any(takes(s) for s in _stages(spec))


SHAPE_FIELDS = {LOOP_WITHOUT_MAX_FIELD: _loop_without_max, FLOW_PER_TARGET_FIELD: _flow_per_target,
                REVISE_DELIVERY_FIELD: _revises_a_delivery, NOTHING_TO_DO_FIELD: _nothing_to_commit}


def _stages(spec: dict) -> list:
    return spec["stages"] if isinstance(spec.get("stages"), list) else []


def fields_used(spec: dict) -> set[str]:
    """The catalog spec fields RequiredEngine counts and this module knows (KNOWN_ENGINES): a top field when not null, a
    stage field as tamma reads it. The other later fields are literal paths, which tools/features.py looks up."""
    used = {f for f in ("loops", "outcomes") if spec.get(f) is not None}
    used |= {f for f, has in SHAPE_FIELDS.items() if has(spec)}
    for s in _stages(spec):
        if not isinstance(s, dict):
            continue
        for f in ("reads_stages", "on_fail", "result", "routes", "choices"):
            if s.get(f) is not None:
                used.add(f"stages.{f}")
        for f in ("only_on_fail", "finally"):
            if s.get(f) is True:
                used.add(f"stages.{f}")
        if isinstance(s.get("routes"), dict):
            used |= {f for f, has in ROUTE_FIELDS.items() if any(has(r) for r in s["routes"].values())}
    return used


def required_engine(spec: dict, table: dict[str, int]) -> int:
    return max([1, *(table[f] for f in fields_used(spec) if f in table)])


# --- in a flow file ------------------------------------------------------------------------------------------

def _objects(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _objects(v)
    elif isinstance(node, list):
        for v in node:
            yield from _objects(v)


def catalog_specs(doc: dict) -> list:
    """customProperties["tamma:catalogSpec"] and a literal spec on an InitCatalogFlow activity, as tamma reads them."""
    found = [(doc.get("customProperties") or {}).get("tamma:catalogSpec")]
    for o in _objects(doc.get("root")):
        if o.get("type") == INIT_CATALOG_FLOW and isinstance(o.get("specJson"), dict):
            e = o["specJson"].get("expression")
            if isinstance(e, dict) and e.get("type") == "Literal" and e.get("value") is not None:
                # LiteralSpec: expression["value"]?.ToString(), so an object or a number is read as its JSON.
                v = e["value"]
                v = v if isinstance(v, str) else json.dumps(v)
                if v.strip():
                    found.append(v)
    return [s for s in found if s is not None]


def declared_engine(doc: dict) -> int | None:
    needs = doc.get("requires") or {}
    m = re.fullmatch(r">=\s*([0-9]+)", str(needs.get("engine", ">=1")).strip()) if isinstance(needs, dict) else None
    return int(m[1]) if m else None


def findings(doc: dict, table: dict[str, int] | None = None) -> list[str]:
    """What tamma's checker refuses in a Brain flow version that uses routes, and a catalog spec it cannot read at
    all; [] for a readable one without routes (the older rules are checked elsewhere). Also, from engine 22
    on, a mark that does nothing (idle_marks), which tamma itself accepts. With `table` (engine_fields of tamma's catalog), also a `requires.engine` below what its fields need."""
    out = []

    def engine_problem(parsed: dict) -> list[str]:
        need = required_engine(parsed, table or KNOWN_ENGINES)
        return ([f"routes: requires.engine is >={have}, but its catalog spec uses fields from engine {need}"]
                if have is not None and have < need else [])

    have = declared_engine(doc)
    idle = idle_marks if have is not None and have >= IDLE_MARKS_ENGINE else lambda _: []
    if not isinstance((doc.get("customProperties") or {}).get("tamma:catalogSpec"), (dict, str, type(None))):
        # BrainFlowCatalog does not load such a file.
        out.append("routes: customProperties.tamma:catalogSpec must be an object or JSON string")
    for spec in catalog_specs(doc):
        if not isinstance(spec, (dict, str)):
            continue
        if later_fields(spec):
            # Fields of engine 6 and later: tamma's checker, in the product check, applies the other rules.
            out += [f"routes: {e}" for e in reach_problems(spec) + idle(spec)]
            try:
                out += engine_problem(read(spec))
            except Invalid:
                pass  # reach_problems, or tamma's checker, reports it
            continue
        try:
            parsed = read(spec)
        except Invalid as e:
            out.append(f"routes: catalog spec JSON is invalid: {e}")  # tamma's first error, with or without routes
            continue
        if not uses_routes(parsed):
            out += [f"routes: {e}" for e in _accepts_on_fail(parsed)]
            continue  # the older rules are checked elsewhere
        out += [f"routes: {e}" for e in validate(parsed) or idle(parsed)]
        out += engine_problem(parsed)
    return out


def catalog_problems(catalog: dict) -> list[str]:
    """What is wrong with the engines this module expects (KNOWN_ENGINES), by tamma's own catalog. A field the
    catalog does not name yet (a tamma before R1, #826 or #889) has nothing to compare."""
    table = engine_fields(catalog)
    if not any(f in table for f in R1_FIELDS):
        return []  # a tamma before R1: nothing to compare
    return [f"tamma's catalog puts {f} at engine {table.get(f)}, not {e}; update tools/routes.py"
            for f, e in KNOWN_ENGINES.items() if (f in R1_FIELDS or f in table) and table.get(f) != e]
