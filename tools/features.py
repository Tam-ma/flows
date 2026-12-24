"""What engine a flow version needs, and when it may become active.

Two kinds of need:
- Desktop engine features. Brain, shared and Local flows run their steps on Desktop, so a version that
  uses a feature Desktop has not released yet must declare it, and stays inactive until the pinned Desktop
  release has it. engine-features.json `features` is the registry: each feature id, the Desktop version
  that brings it (null: none yet), and `detect`, the shapes in a definition that mean it is used.
  `desktop` is the release that brings it to the Brain runs Desktop drives (the brain target); the optional
  `desktop_local`, the release whose own shared and local flow engine has it (the desktop target), when that
  differs: null for none yet, and missing for the same as `desktop`. Only what shared and local flows may use
  has to be in the released Desktop's flow schema (pin_problems).
  A field set to null or false is not used; a shape of `stages.` paths is looked for on catalog spec stages only.
  A version declares its features:
  - brain: customProperties["tamma:needsEngine"], a list of feature ids. tamma's schema allows other keys there.
  - shared and local: engine-needs.json, keyed "<folder>/<id>@<version>". Desktop's schema refuses unknown
    fields, at the top and in `requires`, so the file cannot say it. The value is the list of feature ids, or
    {"features": [...], "min_desktop": "x.y.z"} for a version that needs a newer Desktop than its features say.
- The oldest Desktop that runs a shared or Local version, `min_desktop` in the Desktop index: the newest release
  that brings a feature it uses or declares (`desktop_local`), at least `targets.desktop.floor`, or the higher one
  the version declares. The Desktop index's `active` is for the floor, the oldest release it serves, so an app
  that reads only `active` never gets a version it cannot run; a newer app picks by min_desktop.
- The product engine, `requires`. Full (tamma) and Lite (tamma-brain) each keep a table in their own
  catalog of the engine that added each field. A version's `requires.engine` has to be at least that of
  every field it uses; check.py reads the tables from the product clones it checks with
  (catalog_problems). A version is active only when the target's pinned release meets its `requires`.

engine-features.json `targets` pins what the release each target is checked against (`released` in
flows.json) offers: Desktop's version and engine API version, and the engine (and Lite's gateway) of tamma
and tamma-brain. `targets.desktop.floor` and `floor_engine` are not checked against a product: they are the oldest
Desktop the Desktop index serves and its engine API version. A Desktop feature becomes supported only in a change that also moves Desktop's `released`,
and then only when the released Desktop's flow schema has the feature's fields. A
deploy has no product clone, so it reads the pins; CI makes sure they match those commits (pin_problems).
"""
from __future__ import annotations

import json
import re

from layout import ID, VERSION, meets, minimum, requires, semver
import routes

REGISTRY = "engine-features.json"
NEEDS = "engine-needs.json"
REQUIRED = "review/required-features.json"
BRAIN_KEY = "tamma:needsEngine"
SCHEMA = "tamma.engine-features.v1"
FEATURE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
PATH = re.compile(r"[a-z_]+(?:\.[a-z_]+)*")
NEEDS_KEY = re.compile(rf"(shared|local)/({ID})@({VERSION})")
PINS = {"desktop": {"release", "engine", "floor", "floor_engine"}, "brain": {"engine"}, "lite": {"engine", "gateway"}}
STAGE_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")
DESKTOP = ("shared", "local")
INIT_CATALOG_FLOW = "Tamma.BrainCell.InitCatalogFlow"
# tamma's CatalogFlowPolicy (Tam-ma/tamma#791)
MAX_READS, MAX_ID, DEFAULT_REVISE_ROUNDS, MAX_REVISE_ROUNDS = 8, 64, 3, 10
AI_KINDS = ("work", "review_vote")


# --- the registry and the pins ----------------------------------------------------------

def registry_problems(doc) -> list[str]:
    if not isinstance(doc, dict) or set(doc) != {"schema", "features", "targets"} or doc["schema"] != SCHEMA:
        return [f"{REGISTRY}: has schema ({SCHEMA}), features and targets, and nothing else"]
    out = []
    features, targets = doc["features"], doc["targets"]
    if not isinstance(features, dict):
        return [f"{REGISTRY}: features is an object"]
    for f, e in features.items():
        def bad(what: str):
            out.append(f"{REGISTRY}: {f}: {what}")
        if not FEATURE.fullmatch(f):
            bad("a feature id is lowercase words joined by -")
        if not isinstance(e, dict) or not {"what", "desktop", "detect"} <= set(e) <= {"what", "desktop", "desktop_local", "detect"}:
            bad("has what, desktop and detect, and maybe desktop_local, and nothing else")
            continue
        if not isinstance(e["what"], str) or not e["what"].strip():
            bad("what says what the feature is")
        if e["desktop"] is not None and not (isinstance(e["desktop"], str) and re.fullmatch(VERSION, e["desktop"])):
            bad("desktop is the Desktop version that brings it, major.minor.patch, or null")
        local = e.get("desktop_local")
        if local is not None and not (isinstance(local, str) and re.fullmatch(VERSION, local)):
            bad("desktop_local is the Desktop version whose own shared and local flows have it, major.minor.patch, or null")
        detect = e["detect"]
        if (not isinstance(detect, dict) or set(detect) != {"brain", "desktop"}
                or not all(isinstance(shapes, list) and all(isinstance(s, list) and s and all(isinstance(p, str) and PATH.fullmatch(p) for p in s)
                                                            for s in shapes) for shapes in detect.values())):
            bad("detect has brain and desktop, each a list of shapes; a shape lists the field paths one object has")
    if not isinstance(targets, dict) or set(targets) != set(PINS):
        out.append(f"{REGISTRY}: targets are {', '.join(sorted(PINS))}")
    else:
        for t, keys in PINS.items():
            pin = targets[t]
            if not isinstance(pin, dict) or set(pin) != keys or not all(isinstance(v, str) for v in pin.values()):
                out.append(f"{REGISTRY}: targets.{t} has {', '.join(sorted(keys))}, as strings")
            elif any(not re.fullmatch(VERSION if k in ("release", "gateway", "floor") else r"[1-9][0-9]*", v) for k, v in pin.items()):
                out.append(f"{REGISTRY}: targets.{t}: release, floor and gateway are major.minor.patch, engine and floor_engine a number")
            elif t == "desktop" and (semver(pin["floor"]) > semver(pin["release"]) or int(pin["floor_engine"]) > int(pin["engine"])):
                out.append(f"{REGISTRY}: targets.desktop: the floor is at most the pinned release, and its engine at most the pinned engine")
    return out


EMPTY = {"schema": SCHEMA, "features": {}, "targets": {}}


def registry(tree) -> dict:
    """The registry in a tree, EMPTY when it has none. ValueError when it is not valid."""
    if REGISTRY not in tree:
        return EMPTY
    doc = json.loads(tree[REGISTRY])
    wrong = registry_problems(doc)
    if wrong:
        raise ValueError(wrong[0])
    return doc


def side_needs(tree) -> dict:
    return json.loads(tree[NEEDS]) if NEEDS in tree else {}


def since(e: dict, target: str) -> str | None:
    """The Desktop release that brings a feature to a target: `desktop` for the Brain runs Desktop drives (brain),
    `desktop_local` for Desktop's own shared and local flows (desktop), the same as `desktop` when it is missing."""
    return e.get("desktop_local", e["desktop"]) if target == "desktop" else e["desktop"]


def supported(reg: dict, target: str, release: str | None = None) -> set[str]:
    """The Desktop features the pinned Desktop release (or `release`) has, for a target whose steps run on Desktop."""
    pin = reg["targets"].get("desktop")
    if target == "lite" or not pin:
        return set()
    at = semver(release or pin["release"])
    return {f for f, e in reg["features"].items() if since(e, target) is not None and at >= semver(since(e, target))}


def floor(reg: dict) -> str | None:
    """The oldest Desktop the Desktop index serves: its `active` is for this release."""
    pin = reg["targets"].get("desktop")
    return pin and pin.get("floor")


# --- what a version uses and declares ------------------------------------------------------

def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def catalog_specs(doc: dict) -> list[dict]:
    """A Brain flow's declarative catalog specs: customProperties["tamma:catalogSpec"], and one written on an
    InitCatalogFlow activity (as tamma's BrainFlowValidator reads them). Either may be a JSON string."""
    found = [(doc.get("customProperties") or {}).get("tamma:catalogSpec")]
    for o in _walk(doc.get("root")):
        expression = o.get("specJson", {}).get("expression") if o.get("type") == INIT_CATALOG_FLOW and isinstance(o.get("specJson"), dict) else None
        if isinstance(expression, dict) and expression.get("type") == "Literal":
            found.append(expression.get("value"))
    out = []
    for spec in found:
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except ValueError:
                continue
        if isinstance(spec, dict):
            out.append(spec)
    return out


def effective_spec(doc: dict) -> dict | None:
    """The spec a run uses, as tamma's CatalogFlowPolicy.EffectiveSpecOf picks it: the first non-blank literal on an
    InitCatalogFlow activity, else customProperties["tamma:catalogSpec"]. None when it is not a JSON object."""
    spec = None
    for o in _walk(doc.get("root")):
        expression = o.get("specJson", {}).get("expression") if o.get("type") == INIT_CATALOG_FLOW and isinstance(o.get("specJson"), dict) else None
        if (isinstance(expression, dict) and expression.get("type") == "Literal" and isinstance(expression.get("value"), str)
                and expression["value"].strip()):
            spec = expression["value"]
            break
    if spec is None:
        spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec")
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except ValueError:
            return None
    return spec if isinstance(spec, dict) else None


def objects(doc: dict):
    """Every object in a definition, its catalog specs written as strings included."""
    yield from _walk(doc)
    for spec in catalog_specs(doc):
        yield from _walk(spec)


def has(obj: dict, path: str) -> bool:
    """`obj` sets the field at `path` to a value: a field left null or false is not used, as tamma reads it."""
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return False
        obj = obj[part]
    return obj is not None and obj is not False


STAGES = "stages."
ANSWERS = routes.ANSWERS_FIELD
DELIVERY_KEYS = ("push", "open_pull_request", "merge")
DELIVERY = "stages.reads_stages names a push, open_pull_request or merge call"


def reads_delivery(spec: dict) -> bool:
    """A stage of `spec` lists in reads_stages a stage whose call is a git_action push, open_pull_request or merge:
    Desktop gives it that call's result (delivery-result)."""
    stages = [s for s in spec.get("stages") or [] if isinstance(s, dict)] if isinstance(spec.get("stages"), list) else []
    delivers = {s.get("stage_id") for s in stages if isinstance(s.get("call"), dict)
                and s["call"].get("type") == "git_action" and s["call"].get("key") in DELIVERY_KEYS}
    return any(isinstance(s.get("reads_stages"), list) and delivers & {r for r in s["reads_stages"] if isinstance(r, str)}
               for s in stages)


RELEASE_KEY = "git.release.publish"
RELEASE = "a stage's call or after sends git.release.publish"


RELEASE_FIELD = f"tracker_action {RELEASE_KEY}"


def table_call_problems(catalog, reg: dict) -> list[str]:
    """At the released Brain pin, tamma's engine table must still name each call a pin brings (TABLE_CALLS):
    catalog_problems is then the only check of a version that sends it, and it checks only new versions, so a table
    that renamed or grouped the entry, or one that named the key only after a version sending it merged, would let
    that version pass at any engine."""
    table = catalog_table("brain", catalog) or {}
    return [f"brain: tamma's engine table names no {field}, so a version that sends it is checked against no "
            "engine; update tools/features.py"
            for feature, field, brought in TABLE_CALLS if brought(reg) and field not in table]


def stage_calls(stage: dict) -> list[dict]:
    """The calls a catalog spec stage makes, as tamma's CatalogFlowPolicy.CallsOf counts them: its `call`, and each
    call in `after` (a work stage's calls once its turn is done)."""
    after = stage.get("after") if isinstance(stage.get("after"), list) else []
    return [c for c in [stage.get("call"), *after] if isinstance(c, dict)]


def sends_call(spec: dict, kind: str, key: str) -> bool:
    """A stage of `spec` makes a call of this type and key, as its `call` or in `after`."""
    stages = spec.get("stages") if isinstance(spec.get("stages"), list) else []
    return any(c.get("type") == kind and c.get("key") == key
               for s in stages if isinstance(s, dict) for c in stage_calls(s))


def sends_release(spec: dict) -> bool:
    """A stage of `spec` sends the tracker_action call that publishes a release (release-publish)."""
    return sends_call(spec, "tracker_action", RELEASE_KEY)


PR_DELIVERY_CALLS = (("git_action", "merge_pull_request"), ("tracker_action", "forge.pr.checks.wait"))
PR_DELIVERY = "a stage's call or after sends git_action merge_pull_request or tracker_action forge.pr.checks.wait"
PR_DELIVERY_FIELDS = tuple(f"{kind} {key}" for kind, key in PR_DELIVERY_CALLS)
PR_DELIVERY_ENGINE = 18


def sends_pr_delivery(spec: dict) -> bool:
    """A stage of `spec` merges the run's pull request on the code host or waits for its checks (pr-delivery)."""
    return any(sends_call(spec, kind, key) for kind, key in PR_DELIVERY_CALLS)


TEARDOWN_KEY = "preview.teardown"
TEARDOWN = "a stage's call or after sends preview.teardown"


def sends_teardown(spec: dict) -> bool:
    """A stage of `spec` sends the tracker_action call that removes a preview environment (preview-teardown)."""
    return sends_call(spec, "tracker_action", TEARDOWN_KEY)


TRACKER_READ = "a read_only stage's allowed_tools include tracker_read"


def reads_tracker_read_only(spec: dict) -> bool:
    """A read_only stage of `spec` may use tracker_read (read-only-tracker-read): Desktop 0.1.71 holds a read_only
    step to reading, but its tracker_read reaches only GitHub issues there; the local tracker comes in 0.1.72."""
    return any(isinstance(st, dict) and st.get("read_only") is True and isinstance(st.get("allowed_tools"), list)
               and "tracker_read" in st["allowed_tools"]
               for st in (spec.get("stages") if isinstance(spec.get("stages"), list) else []))


TEARDOWN_FIELD = f"tracker_action {TEARDOWN_KEY}"
TEARDOWN_ENGINE = 18


def teardown_brought(reg: dict) -> bool:
    """A pin brings preview.teardown: a Desktop release has it, or the pinned tamma is at its engine or later."""
    e = reg["features"].get("preview-teardown") or {}
    engine = (reg["targets"].get("brain") or {}).get("engine")
    return e.get("desktop") is not None or (str(engine).isdigit() and int(engine) >= TEARDOWN_ENGINE)


def pr_delivery_brought(reg: dict) -> bool:
    """A pin brings the pr-delivery calls: a Desktop release has them, or the pinned tamma is at engine 18 or later."""
    e = reg["features"].get("pr-delivery") or {}
    engine = (reg["targets"].get("brain") or {}).get("engine")
    return e.get("desktop") is not None or (str(engine).isdigit() and int(engine) >= PR_DELIVERY_ENGINE)


def pr_delivery_engine_problem(doc: dict) -> str | None:
    """A version that sends a pr-delivery call needs engine 18, which brought both, whatever the pinned engine table
    says: catalog_problems checks against the table only once it names the calls."""
    r = doc.get("requires")
    need = r.get("engine") if isinstance(r, dict) else None
    if not isinstance(need, str):
        need = ">=1"  # no requirement, or one that is not text, takes engine 1
    if minimum(need) >= (PR_DELIVERY_ENGINE,):
        return None
    return f"uses pr-delivery ({PR_DELIVERY}), from engine {PR_DELIVERY_ENGINE}; its requires.engine is lower"


# The call keys a Desktop feature brings: a version that declares the feature while the pinned Desktop lacks it is held
# for the feature (held), so the approval check notes such a call instead of failing it (tools/approvals.py).
CALL_FEATURES = {RELEASE_KEY: "release-publish", TEARDOWN_KEY: "preview-teardown"}


def held_calls(doc: dict, reg: dict) -> dict[str, str]:
    """{call key: feature} for the calls of CALL_FEATURES a Brain version sends (`call` or `after`) whose feature it
    declares and the pinned Desktop does not have yet. A feature the version does not declare holds nothing: its
    call still fails."""
    mine, have = set(declared("brain", "", "", doc, {})), supported(reg, "brain")
    sent = {c.get("key") for spec in catalog_specs(doc) if isinstance(spec.get("stages"), list)
            for s in spec["stages"] if isinstance(s, dict) for c in stage_calls(s) if c.get("type") == "tracker_action"}
    return {k: f for k, f in CALL_FEATURES.items()
            if k in sent and f in mine and f in reg.get("features", {}) and f not in have}


# (feature, the engine table's field, whether a pin brings it): release-publish is in every pinned table already.
TABLE_CALLS = [("release-publish", RELEASE_FIELD, lambda reg: True),
               ("preview-teardown", TEARDOWN_FIELD, teardown_brought),
               *(("pr-delivery", field, pr_delivery_brought) for field in PR_DELIVERY_FIELDS)]


def seen(shape: list[str], doc: dict) -> bool:
    """One object in `doc` has every path of `shape`. A shape of `stages.` paths is looked for only on the
    stages of the catalog specs."""
    if all(p.startswith(STAGES) for p in shape):
        stages = (s for spec in catalog_specs(doc) if isinstance(spec.get("stages"), list) for s in spec["stages"])
        return any(all(has(s, p[len(STAGES):]) for p in shape) for s in stages)
    return any(all(has(o, p) for p in shape) for o in objects(doc))


def used(tier: str, doc: dict, reg: dict, shared_ids=frozenset()) -> dict[str, str]:
    """{feature: what shows it}, for the Desktop features a Brain, shared or Local version can be seen to use."""
    if tier == "lite":
        return {}
    group = "brain" if tier == "brain" else "desktop"
    out = {}
    for f, e in reg["features"].items():
        for shape in e["detect"][group]:
            if seen(shape, doc):
                out[f] = " and ".join(shape)
                break
    # An ask the Orchestrator may answer (engine 15) sits under a route key, which a detect path cannot name.
    if tier == "brain" and "orchestrator-asks" in reg["features"] and any(
            ANSWERS in routes.fields_used(spec) for spec in catalog_specs(doc)):
        out["orchestrator-asks"] = ANSWERS
    if tier == "brain" and "delivery-result" in reg["features"] and any(reads_delivery(spec) for spec in catalog_specs(doc)):
        out["delivery-result"] = DELIVERY
    if tier == "brain" and "release-publish" in reg["features"] and any(sends_release(spec) for spec in catalog_specs(doc)):
        out["release-publish"] = RELEASE
    if tier == "brain" and "pr-delivery" in reg["features"] and any(sends_pr_delivery(spec) for spec in catalog_specs(doc)):
        out["pr-delivery"] = PR_DELIVERY
    if tier == "brain" and "preview-teardown" in reg["features"] and any(sends_teardown(spec) for spec in catalog_specs(doc)):
        out["preview-teardown"] = TEARDOWN
    if tier == "brain" and "read-only-tracker-read" in reg["features"] and any(reads_tracker_read_only(spec) for spec in catalog_specs(doc)):
        out["read-only-tracker-read"] = TRACKER_READ
    if tier == "brain" and "subflow-call" in reg["features"]:
        named = (doc.get("requires") or {}).get("flows") or {}
        if isinstance(named, dict) and set(named) & set(shared_ids):
            out["subflow-call"] = "requires.flows names a shared flow"
    return out


def side_entry(got) -> tuple[object, str | None]:
    """A line of engine-needs.json: (its feature ids, the min_desktop it declares or None). The line is the list
    of ids, or {"features": [...], "min_desktop": "x.y.z"}."""
    if isinstance(got, dict):
        says = got.get("min_desktop")
        return got.get("features", []), says if isinstance(says, str) and re.fullmatch(VERSION, says) else None
    return got, None


def declared(tier: str, flow: str, version: str, doc: dict, needs: dict) -> list[str]:
    if tier == "brain":
        got = (doc.get("customProperties") or {}).get(BRAIN_KEY) or []
    elif tier in DESKTOP:
        got = side_entry(needs.get(f"{tier}/{flow}@{version}"))[0] or []
    else:
        got = []
    return sorted(got) if isinstance(got, list) and all(isinstance(f, str) for f in got) else []


def features_need(tier: str, flow: str, version: str, doc: dict, reg: dict, needs: dict) -> str | None:
    """The newest Desktop release that brings a feature a shared or Local version uses or declares, to Desktop's own
    flows (`desktop_local`). A feature no release has yet is left out: the version's `features` says it."""
    names = set(declared(tier, flow, version, doc, needs)) | set(used(tier, doc, reg))
    found = [since(reg["features"][f], "desktop") for f in names if f in reg["features"]]
    return max((v for v in found if v), key=semver, default=None)


def min_desktop(tier: str, flow: str, version: str, doc: dict, reg: dict, needs: dict) -> str | None:
    """The oldest Desktop that runs a shared or Local version: what its features need, at least the floor, or the
    higher min_desktop it declares. None for Brain and Lite, and without a Desktop pin."""
    low = floor(reg)
    if tier not in DESKTOP or not low:
        return None
    says = side_entry(needs.get(f"{tier}/{flow}@{version}"))[1]
    return max((v for v in (low, features_need(tier, flow, version, doc, reg, needs), says) if v), key=semver)


def held(target: str, tier: str, flow: str, version: str, doc: dict, reg: dict, needs: dict) -> dict | None:
    """Why a version may not be active in `target` yet: {"waiting_for": the Desktop features the pinned Desktop
    lacks, "requires": what the pinned tamma or tamma-brain does not meet}, and for the Desktop index
    "min_desktop" when the version declares one above the floor. None when nothing holds it back.
    The Desktop index is for its floor, the oldest release it serves; Brain runs for the pinned release."""
    low = floor(reg) if target == "desktop" else None
    waiting = sorted(set(declared(tier, flow, version, doc, needs)) - supported(reg, target, low))
    pin = reg["targets"].get(target)
    offer = pin and ({"engine": pin["floor_engine"]} if target == "desktop" else pin)  # the floor's engine API
    unmet = {k: v for k, v in requires(tier, doc).items() if not meets(offer, {k: v})} if offer else {}
    says = low and tier in DESKTOP and side_entry(needs.get(f"{tier}/{flow}@{version}"))[1]
    above = says if says and semver(says) > semver(low) else None
    if not (waiting or unmet or above):
        return None
    return {"waiting_for": waiting, "requires": unmet, **({"min_desktop": above} if above else {})}


# --- Full's reads_stages rules (Tam-ma/tamma#791, CatalogFlowPolicy.ValidateReadsStages) -------------

def is_stage_id(value) -> bool:
    """ASCII only: tamma's char.IsLetterOrDigit would also take other scripts, but a stage id is ASCII here."""
    return isinstance(value, str) and STAGE_ID.fullmatch(value) is not None


def can_run_before(spec: dict, stages: list[dict], start: int, to: int) -> bool:
    """The run can reach stage `to` after stage `start` within the revise budget. Stages run in order; any stage
    but a gate can send the run to its on_revise_stage, which costs one round."""
    ids = [s.get("stage_id") for s in stages]
    rounds = spec.get("max_revise_rounds", DEFAULT_REVISE_ROUNDS)
    budget = min(max(rounds if type(rounds) is int else DEFAULT_REVISE_ROUNDS, 0), MAX_REVISE_ROUNDS)
    earliest = start
    for _ in range(budget):
        if earliest <= to:
            break
        targets = [ids.index(s["on_revise_stage"]) for s in stages[earliest:]
                   if s.get("kind") != "gate" and isinstance(s.get("on_revise_stage"), str) and s["on_revise_stage"].strip() and s["on_revise_stage"] in ids]
        nxt = min([earliest, *targets])
        if nxt == earliest:
            return False
        earliest = nxt
    return earliest <= to


def reads_allowed(s: dict) -> bool:
    """Which stages may have reads_stages (CatalogFlowPolicy.ValidateReadsStages, tamma 5444175a): work and review_vote
    stages, a stage with a call or a sub-flow, and a gate that shows a filled text or questions (AsksLocalText)."""
    return (s.get("kind") in AI_KINDS or s.get("sub_flow") is not None or s.get("call") is not None
            or isinstance(s.get("human_approval_question"), dict) or s.get("questions_from") is not None)


def reads_stages_problems(spec: dict) -> list[str]:
    """Stages are named by their place (1 = first): a message never holds a value from the file. A version that uses
    routes (routes.uses_routes, which newer fields such as a call, a when or inputs also make one) follows
    tools/routes.py instead: its graph decides which stage can run before which, and routes.findings applies these
    rules to it, through reach_problems for a spec with later fields."""
    if routes.uses_routes(spec):
        return []
    stages = [s if isinstance(s, dict) else {} for s in (spec.get("stages") if isinstance(spec.get("stages"), list) else [])]
    ids = [s.get("stage_id") for s in stages]
    out = []
    for i, s in enumerate(stages):
        reads = s.get("reads_stages")
        if reads is None or reads == []:
            continue
        at = f"stage {i + 1}"
        if not isinstance(reads, list):
            out.append(f"{at}: reads_stages is a list of stage ids")
            continue
        if not reads_allowed(s):
            out.append(f"{at}: reads_stages is only allowed on work and review_vote stages, a stage with call, and a gate that shows a filled text or questions")
        if len(reads) > MAX_READS:
            out.append(f"{at}: reads_stages names more than {MAX_READS} stages")
            continue
        seen = set()
        for r in reads:
            if not is_stage_id(r):
                out.append(f"{at}: reads_stages holds a value that is not a stage id (letters, digits, . _ - :, at most {MAX_ID})")
                continue
            if r in seen:
                out.append(f"{at}: reads_stages repeats a stage")
                continue
            seen.add(r)
            j = ids.index(r) if r in ids else -1
            if j < 0:
                out.append(f"{at}: reads_stages names a stage the flow does not have")
            elif j == i:
                out.append(f"{at}: reads_stages must not name the stage itself")
            elif stages[j].get("kind") == "gate" and stages[j].get("questions_from") is None:  # its answers are its output
                out.append(f"{at}: reads_stages names stage {j + 1}, a gate, which has no output")
            elif not can_run_before(spec, stages, j, i):
                out.append(f"{at}: reads_stages names stage {j + 1}, which always runs later")
    return out


# --- the structure check -----------------------------------------------------------------------

def problems(base, head, parts) -> list[str]:
    """What is wrong with the registry, the side file, or the Desktop features of a new version. `parts` is check.parts."""
    if REGISTRY in base and REGISTRY not in head:
        return [f"{REGISTRY} was removed: every deploy reads it"]
    try:
        reg = json.loads(head[REGISTRY]) if REGISTRY in head else EMPTY
    except ValueError:
        return [f"{REGISTRY}: not valid JSON"]
    wrong = registry_problems(reg) if REGISTRY in head else []
    if wrong:
        return wrong
    known = set(reg["features"])
    out = []

    def desktop_released(tree):
        try:
            return json.loads(tree["flows.json"])["sources"]["shared"]["tooling"]["released"]
        except (KeyError, TypeError, ValueError):
            return None
    try:
        before_reg = json.loads(base[REGISTRY]) if REGISTRY in base else EMPTY
        pin = before_reg.get("targets", {}).get("desktop") if isinstance(before_reg.get("targets"), dict) else None
        if isinstance(pin, dict) and "release" in pin:
            pin.setdefault("floor", pin["release"])  # a registry from before the floor pin
            pin.setdefault("floor_engine", pin.get("engine"))
        before_sup = set() if registry_problems(before_reg) and REGISTRY in base else \
            {(t, f) for t in ("brain", "desktop") for f in supported(before_reg, t)}
    except ValueError:
        before_sup = set()
    if desktop_released(base) == desktop_released(head):
        now = {(t, f) for t in ("brain", "desktop") for f in supported(reg, t)}
        out += [f"{REGISTRY}: {f} becomes supported only with a Desktop release: move Desktop's released in flows.json "
                "in the same change, where the check reads the pins and the schema" for f in sorted({f for _, f in now - before_sup})]
        # Taking support back would release a held version's calls unchecked when it comes back (tools/check.py
        # approval_problems checks published versions again only when their feature is released).
        out += [f"{REGISTRY}: {f} stops being supported only with a Desktop release: move Desktop's released in flows.json "
                "back in the same change" for f in sorted({f for _, f in before_sup - now})]

    def ids_problem(got) -> str | None:
        if not isinstance(got, list) or not got or not all(isinstance(f, str) for f in got) or len(set(got)) != len(got):
            return "a non-empty list of feature ids, each once"
        unknown = [str(n) for n, f in enumerate(got, 1) if f not in known]  # by place: its own text is the definition's
        return f"item {', '.join(unknown)} is not a feature id {REGISTRY} lists" if unknown else None

    def read_needs(tree) -> dict | None:
        try:
            got = side_needs(tree)
        except ValueError:
            return None
        return got if isinstance(got, dict) else None

    needs, before = read_needs(head), read_needs(base) or {}
    if needs is None:
        out.append(f"{NEEDS}: not a JSON object")
        needs = {}
    for key in sorted(needs.keys() | before.keys()):
        m = NEEDS_KEY.fullmatch(key)
        path = m and f"{m[1]}/{m[2]}/{m[3]}.json"
        if key not in needs:
            if path in base:
                out.append(f"{NEEDS}: {key} was published with these needs; they never change")
            continue
        if not m:
            out.append(f"{NEEDS}: a key is not <shared|local>/<id>@<major.minor.patch>")
            continue
        if path not in head:
            out.append(f"{NEEDS}: {key}: no such flow version")
        elif path in base and (key not in before or needs[key] != before[key]):
            out.append(f"{NEEDS}: {key} was published; its needs never change")
        got = needs[key]
        if isinstance(got, dict):
            if set(got) - {"features", "min_desktop"} or side_entry(got)[1] is None:
                out.append(f"{NEEDS}: {key}: an object has min_desktop (major.minor.patch) and maybe features, and nothing else")
                continue
        why = ids_problem(got["features"] if isinstance(got, dict) else got) if not isinstance(got, dict) or "features" in got else None
        if why:
            out.append(f"{NEEDS}: {key}: {why}")
            continue
        says = side_entry(needs[key])[1]
        if says and path in head:
            try:
                need = features_need(m[1], m[2], m[3], json.loads(head[path]), reg, needs)
            except (AttributeError, TypeError, ValueError):
                need = None  # its shape is said below
            if need and semver(says) < semver(need):
                out.append(f"{NEEDS}: {key}: min_desktop is lower than its features need ({need})")

    shared_ids = {p[1] for p in map(parts, head) if p and p[0] == "shared"}
    for path in sorted(p for p in head if p not in base and parts(p)):
        tier, flow, version = parts(path)
        if tier == "lite":
            continue
        version = ".".join(map(str, version))
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # problems() says so
        if not isinstance(doc, dict):
            continue
        try:
            if tier == "brain":
                props = doc.get("customProperties") or {}
                if BRAIN_KEY in props:
                    why = ids_problem(props[BRAIN_KEY])
                    if why:
                        out.append(f"{path}: customProperties.{BRAIN_KEY}: {why}")
                for spec in catalog_specs(doc):
                    out += [f"{path}: {w}" for w in reads_stages_problems(spec)]
            have = set(declared(tier, flow, version, doc, needs))
            where = f"customProperties.{BRAIN_KEY}" if tier == "brain" else f"{NEEDS} under {tier}/{flow}@{version}"
            found = used(tier, doc, reg, shared_ids)
            for f, shown in sorted(found.items()):
                if f not in have:
                    out.append(f"{path}: uses {f} ({shown}) but does not declare it in {where}")
            if "pr-delivery" in found and pr_delivery_engine_problem(doc):
                out.append(f"{path}: {pr_delivery_engine_problem(doc)}")
        except (AttributeError, TypeError, ValueError):
            out.append(f"{path}: its shape is not one the engine-feature check can read")
    return out + required_problems(head, reg, ids_problem, shared_ids)


def required_problems(head, reg: dict, ids_problem, shared_ids) -> list[str]:
    """Each version review/required-features.json lists, when it is here, uses each feature listed for it. A listed
    version not here yet is checked once its file is; one whose flow has no version here at all fails."""
    if REQUIRED not in head:
        return []
    try:
        doc = json.loads(head[REQUIRED])
    except ValueError:
        return [f"{REQUIRED}: not valid JSON"]
    listed = doc.get("versions") if isinstance(doc, dict) else None
    if not isinstance(listed, dict):
        return [f"{REQUIRED}: an object whose versions maps a flow version's path to the features it must use"]
    out = []
    for n, (path, want) in enumerate(sorted(listed.items()), 1):
        m = isinstance(path, str) and re.fullmatch(rf"(brain|shared|local)/({ID})/({VERSION})\.json", path)
        if not m:
            out.append(f"{REQUIRED}: entry {n} is not brain|shared|local/<id>/<major.minor.patch>.json")
            continue
        if path not in head:
            # A version not written yet waits for its file; a flow with no version here is a wrong path.
            folder = f"{m[1]}/{m[2]}/"
            if not any(isinstance(p, str) and p.startswith(folder) for p in head):
                out.append(f"{REQUIRED}: {path}: no version of {m[1]}/{m[2]} is here; is the path right?")
            continue
        why = ids_problem(want)
        if why:
            out.append(f"{REQUIRED}: {path}: {why}")
            continue
        try:
            doc = json.loads(head[path])
            have = used(m[1], doc, reg, shared_ids) if isinstance(doc, dict) else {}
            if m[1] == "brain" and isinstance(doc, dict):
                # A feature seen on stages counts only on the spec tamma runs: that is the one its start check reads.
                spec = effective_spec(doc)
                ran = {"customProperties": {"tamma:catalogSpec": spec}} if spec else {}
                found = used(m[1], ran, reg, shared_ids)
                for f in [f for f in have if f in reg["features"] and not have[f].startswith("requires.flows")]:
                    shapes = reg["features"][f]["detect"]["brain"]
                    if not shapes and f not in found:  # one found by code, not by a shape: on the spec tamma runs
                        del have[f]
                    elif shapes and not any(seen(sh, ran) if all(p.startswith(STAGES) for p in sh) else seen(sh, doc) for sh in shapes):
                        del have[f]
        except (ValueError, AttributeError, TypeError):
            continue  # problems() says what is wrong with the file
        out += [f"{path}: {REQUIRED} says it must use {f}, and it does not" for f in want if f not in have]
    return out


# --- with the product clones: the engine each field needs, and the pins -------------------------------

def brain_spec_fields(catalog: dict) -> dict[str, int]:
    """{"stages.reads_stages": 3}: from tamma's activity catalog, the engine that added each catalog spec field."""
    return catalog_table("brain", catalog) or {}


CODED_RULE = re.compile(rf"({ID}) ([a-z][a-z0-9_]*)")
# Rules of a coded flow (BrainEngine.CodedRulesIntroduced) that are no end code of a flow it starts, in tamma at 5d2dfb9
# (src/Tamma.ElsaServer/BrainCell): so a flow of ours that ends with that name tells it nothing. The end codes
# desktop-coding reads are in DesktopCodingPolicy.Refusals.cs:536-548. A rule not listed here counts as an end code, so
# that a new code is never skipped without a word; add it here when it is none.
NO_END_CODES = frozenset({
    "desktop-issue-cycle unverified_change",  # why its own question is asked (DesktopCyclePolicy.cs:269)
    "desktop-coding red_change_repeat",       # a field of a receipt (BrainCellDtos.cs:867)
    "desktop-coding refusal_disputed",        # why its own question is asked (DesktopCodingPolicy.Refusals.cs:90)
    "desktop-coding refusal_flow",            # what the run waits for (DesktopCodingPolicy.Refusals.cs:87)
    "desktop-coding tool_vouched_for",        # why it starts no flow again (DesktopCodingPolicy.Refusals.cs:318)
})


def outcome_codes(catalogs) -> dict[str, tuple[str, int]]:
    """{"install_requested": ("desktop-coding", 23)}: the end codes of a flow that a coded flow honours, and from which
    engine on, from the `coded_rules_added` ("<coded flow> <code>") of the engines tables of tamma's `catalogs`, all
    taken together. A rule written as a sentence names no code. When two coded flows honour one code, the later engine
    counts: a flow is published before what starts it, so either may."""
    out: dict[str, tuple[str, int]] = {}
    for catalog in catalogs:
        if catalog_table("brain", catalog) is None:
            continue
        for e in catalog["engines"]:
            for rule in e.get("coded_rules_added") or []:
                m = CODED_RULE.fullmatch(rule)
                if m and rule not in NO_END_CODES and (m[2] not in out or e["engine"] > out[m[2]][1]):
                    out[m[2]] = m[1], e["engine"]
    return out


def outcome_problems(codes: dict[str, tuple[str, int]], versions: dict[str, bytes]) -> list[str]:
    """A Brain version that can end with a code of outcome_codes, and declares an engine from before it was honoured."""
    out = []
    for path, data in sorted(versions.items()):
        try:
            doc = json.loads(data)
            says = minimum((doc.get("requires") or {}).get("engine") or ">=1")
            ends = set().union(*(routes.endings(spec) for spec in catalog_specs(doc)))
        except (AttributeError, TypeError, ValueError):
            continue  # problems() and the product's own checks say so
        out += [f"{path}: can end with {code}, which {coded} honours from engine {since}; its requires.engine is lower"
                for code, (coded, since) in sorted(codes.items()) if says < (since,) and code in ends]
    return out


def spec_uses(node, path: list[str]) -> bool:
    """As tamma's RequiredEngine counts a field: there and not null; a flag only when true. An empty list counts."""
    if not path:
        return node is not None and node is not False
    if isinstance(node, list):
        return any(spec_uses(v, path) for v in node)
    return isinstance(node, dict) and path[0] in node and spec_uses(node[path[0]], path[1:])


CALL_FIELD = re.compile(r"([a-z_]+) (\S+)")


def spec_field_used(spec: dict, field: str) -> bool:
    """A spec uses an entry of tamma's engines table: a field path ("stages.reads_stages"), or a call by its type and
    key ("tracker_action git.release.publish", BrainEngine.SpecReleasePublish), sent as a `call` or in `after`. An
    entry for a group of calls ("tracker_action data_calls") names no one key, so no spec matches it here. A field on
    a route sits under a key the flow names, and some entries name a shape ("loops without max"): tools/routes.py
    finds those (routes.ROUTE_FIELDS and SHAPE_FIELDS)."""
    m = CALL_FIELD.fullmatch(field)
    if m:
        return sends_call(spec, m[1], m[2])
    if field in routes.ROUTE_FIELDS or field in routes.SHAPE_FIELDS:
        return field in routes.fields_used(spec)
    return spec_uses(spec, field.split("."))


def lite_key_used(key: str, workflow: dict) -> bool:
    """Whether a Lite playbook uses a catalog feature key. Keys of the pack's own shape can be seen: field:WorkflowDef.*,
    field:StageDef.*, field:SpawnDef.*, template_var:*, role:* and stage_kind:*. The rest are not written in a playbook."""
    kind, _, name = key.partition(":")
    stages = [s for s in (workflow.get("stages") if isinstance(workflow.get("stages"), list) else []) if isinstance(s, dict)]
    if kind == "field":
        typ, _, field = name.partition(".")
        spawns = [sp for s in stages for sp in (s["spawn"] if isinstance(s.get("spawn"), list) else [s.get("spawn")])]
        found = {"WorkflowDef": [workflow], "StageDef": stages, "SpawnDef": spawns}.get(typ, [])
        return any(isinstance(o, dict) and field in o for o in found)
    if kind == "template_var":
        var = re.compile(r"\{\{\s*" + re.escape(name) + r"(?![\w])")
        return any(isinstance(s.get("template"), str) and var.search(s["template"]) for s in stages)
    if kind == "role":
        return any(s.get("role") == name for s in stages)
    if kind == "stage_kind":
        return any(s.get("kind") == name for s in stages)
    return False


def lite_workflows(doc: dict) -> list[dict]:
    flows = doc.get("workflows") or []
    return [w for w in (flows.values() if isinstance(flows, dict) else flows) if isinstance(w, dict)]


def catalog_problems(tier: str, catalog: dict, versions: dict[str, bytes]) -> list[str]:
    """A version that uses a field its declared `requires.engine` is too low for, by the product's own catalog:
    tamma's engines table (spec_fields_added) for Brain, tamma-brain's engine.features for Lite. tamma's own
    checker covers the activities and inputs of its table; outcome_problems the codes a version can end with."""
    out = []
    for path, data in sorted(versions.items()):
        try:
            doc = json.loads(data)
            if tier == "brain":
                says = minimum((doc.get("requires") or {}).get("engine") or ">=1")
                for field, since in sorted(brain_spec_fields(catalog).items()):
                    if says < (since,) and any(spec_field_used(spec, field) for spec in catalog_specs(doc)):
                        out.append(f"{path}: uses the catalog spec field {field}, from engine {since}; its requires.engine is lower")
            elif tier == "lite":
                keys = catalog_table("lite", catalog) or {}
                for n, w in enumerate(lite_workflows(doc), 1):
                    says = minimum((w.get("requires") or {}).get("engine") or ">=1")
                    for key, since in sorted(keys.items()):
                        if says < (since,) and lite_key_used(key, w):
                            out.append(f"{path}: playbook {n} uses {key}, from engine {since}; its requires.engine is lower")
        except (AttributeError, TypeError, ValueError):
            continue  # problems() and the product's own checks say so
    return out


def desktop_release(cargo_toml: str) -> str | None:
    section = re.search(r"^\[workspace\.package\]\s*$(.*?)(?=^\[|\Z)", cargo_toml, re.M | re.S)
    version = section and re.search(r'^version\s*=\s*"([^"]+)"', section[1], re.M)
    return version[1] if version else None


def desktop_engine(shared_flows_rs: str) -> str | None:
    m = re.search(r"^pub const ENGINE_API_VERSION: u32 = ([0-9]+);", shared_flows_rs, re.M)
    return m[1] if m else None


def schema_fields(schema) -> set[str]:
    """Every property name a JSON schema declares, anywhere in it."""
    return {k for o in _walk(schema) if isinstance(o.get("properties"), dict) for k in o["properties"]}


def pin_problems(tier: str, reg: dict, offer: dict[str, str], files: dict[str, str] | None = None) -> list[str]:
    """Where the pin of `tier`'s target differs from its released commit. `offer` is check.offer_of at that commit;
    for Desktop, `files` holds its Cargo.toml, shared_flows.rs and shared-flow.schema.json there (a missing one is a
    problem). Each Desktop feature the pins call supported has to have its fields in that schema."""
    pins = reg["targets"]
    if not pins:
        return []
    if tier not in DESKTOP:
        return [] if offer == pins[tier] else [f"{REGISTRY}: targets.{tier} is {pins[tier]}, the released product offers {offer}"]
    files = files or {}
    out = []
    for name, have, pinned in (("Cargo.toml", desktop_release, "release"), ("shared_flows.rs", desktop_engine, "engine")):
        got = have(files[name]) if name in files else None
        if got is None:
            out.append(f"{REGISTRY}: the released Desktop has no {name} to read its {pinned} from")
        elif got != pins["desktop"][pinned]:
            out.append(f"{REGISTRY}: targets.desktop.{pinned} is {pins['desktop'][pinned]}, the released Desktop has {got}")
    if "shared-flow.schema.json" not in files:
        return out + [f"{REGISTRY}: the released Desktop has no shared-flow.schema.json"]
    try:
        fields = schema_fields(json.loads(files["shared-flow.schema.json"]))
    except ValueError:
        return out + [f"{REGISTRY}: the released Desktop's shared-flow.schema.json is not JSON"]
    for f in sorted(supported(reg, "desktop")):
        missing = sorted({part for shape in reg["features"][f]["detect"]["desktop"] for path in shape for part in path.split(".")} - fields)
        if missing:
            out.append(f"{REGISTRY}: {f}: supported by the pins, but the released Desktop's flow schema has no {', '.join(missing)}")
    return out


def catalog_table(tier: str, catalog) -> dict[str, int] | None:
    """{field or key: the engine that added it}, from the product's own catalog; None when it has no such table.
    tamma's engines table names no spec field before tamma#791: that is an empty table, not a missing one."""
    if not isinstance(catalog, dict):
        return None
    if tier == "brain":
        engines = catalog.get("engines")
        if not isinstance(engines, list) or not engines or not all(isinstance(e, dict) and type(e.get("engine")) is int for e in engines):
            return None
        return {f: e["engine"] for e in engines for f in e.get("spec_fields_added") or []}
    features = (catalog.get("engine") or {}).get("features") if isinstance(catalog.get("engine"), dict) else None
    return features if isinstance(features, dict) and features else None
