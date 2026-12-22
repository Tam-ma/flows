"""What engine a flow version needs, and when it may become active.

Two kinds of need:
- Desktop engine features. Brain, shared and Local flows run their steps on Desktop, so a version that
  uses a feature Desktop has not released yet must declare it, and stays inactive until the pinned Desktop
  release has it. engine-features.json `features` is the registry: each feature id, the Desktop version
  that brings it (null: none yet), and `detect`, the shapes in a definition that mean it is used.
  A version declares its features:
  - brain: customProperties["tamma:needsEngine"], a list of feature ids. tamma's schema allows other keys there.
  - shared and local: engine-needs.json, keyed "<folder>/<id>@<version>". Desktop's schema refuses unknown
    fields, at the top and in `requires`, so the file cannot say it.
- The Full path's gateway. Full runs reach Desktop through tamma-brain's gateway, which reads each call into its
  own types. A feature may say `gateway`: the gateway release that relays it (null: none yet). For Full it is
  supported only when both the pinned Desktop and the pinned gateway (targets.lite.gateway) have it.
- The product engine, `requires`. Full (tamma) and Lite (tamma-brain) each keep a table in their own
  catalog of the engine that added each field. A version's `requires.engine` has to be at least that of
  every field it uses; check.py reads the tables from the product clones it checks with
  (catalog_problems). A version is active only when the target's pinned release meets its `requires`.

engine-features.json `targets` pins what the release each target is checked against (`released` in
flows.json) offers: Desktop's version and engine API version, and the engine (and Lite's gateway) of tamma
and tamma-brain. A Desktop feature becomes supported only in a change that also moves Desktop's `released`,
and then only when the released Desktop's flow schema has the feature's fields. A
deploy has no product clone, so it reads the pins; CI makes sure they match those commits (pin_problems).
"""
from __future__ import annotations

import json
import re

from layout import ID, VERSION, meets, minimum, requires, semver

REGISTRY = "engine-features.json"
NEEDS = "engine-needs.json"
BRAIN_KEY = "tamma:needsEngine"
SCHEMA = "tamma.engine-features.v1"
FEATURE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
PATH = re.compile(r"[a-z_]+(?:\.[a-z_]+)*")
NEEDS_KEY = re.compile(rf"(shared|local|brain)/({ID})@({VERSION})")
PINS = {"desktop": {"release", "engine"}, "brain": {"engine"}, "lite": {"engine", "gateway"}}
# Lists the Desktop pin may also have: what the released Desktop's Brain executor takes (crates/tammad/src/brain_exec.rs).
DESKTOP_LISTS = {"tools": "allowed_tools names a provider_turn may have", "git_action_keys": "git_action keys it runs"}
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
        if not isinstance(e, dict) or not {"what", "desktop", "detect"} <= set(e) <= {"what", "desktop", "gateway", "detect"}:
            bad("has what, desktop and detect, may have gateway, and nothing else")
            continue
        if "gateway" in e and e["gateway"] is not None and not (isinstance(e["gateway"], str) and re.fullmatch(VERSION, e["gateway"])):
            bad("gateway is the gateway version that relays it, major.minor.patch, or null")
        if not isinstance(e["what"], str) or not e["what"].strip():
            bad("what says what the feature is")
        if e["desktop"] is not None and not (isinstance(e["desktop"], str) and re.fullmatch(VERSION, e["desktop"])):
            bad("desktop is the Desktop version that brings it, major.minor.patch, or null")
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
            lists = {k: v for k, v in pin.items() if t == "desktop" and k in DESKTOP_LISTS} if isinstance(pin, dict) else {}
            if any(not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v) or len(set(v)) != len(v)
                   for v in lists.values()):
                out.append(f"{REGISTRY}: targets.desktop: {', '.join(DESKTOP_LISTS)} are lists of names, each once")
                continue
            pin = {k: v for k, v in pin.items() if k not in lists} if isinstance(pin, dict) else pin
            if not isinstance(pin, dict) or set(pin) != keys or not all(isinstance(v, str) for v in pin.values()):
                out.append(f"{REGISTRY}: targets.{t} has {', '.join(sorted(keys))}, as strings")
            elif any(not re.fullmatch(VERSION if k in ("release", "gateway") else r"[1-9][0-9]*", v) for k, v in pin.items()):
                out.append(f"{REGISTRY}: targets.{t}: release and gateway are major.minor.patch, engine a number")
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


def supported(reg: dict, target: str) -> set[str]:
    """The Desktop features the pinned Desktop release has, for a target whose steps run on Desktop. For Full
    (brain), whose calls pass the gateway, a feature that names a gateway needs the pinned gateway to have it too."""
    pin = reg["targets"].get("desktop")
    if target == "lite" or not pin:
        return set()
    out = {f for f, e in reg["features"].items() if e["desktop"] is not None and semver(pin["release"]) >= semver(e["desktop"])}
    if target == "brain":
        gateway = (reg["targets"].get("lite") or {}).get("gateway")
        out = {f for f in out if "gateway" not in reg["features"][f] or (
            reg["features"][f]["gateway"] is not None and gateway is not None and semver(gateway) >= semver(reg["features"][f]["gateway"]))}
    return out


def desktop_list(reg: dict, name: str) -> set[str] | None:
    """A list the Desktop pin has (DESKTOP_LISTS), or None when it has none."""
    got = (reg["targets"].get("desktop") or {}).get(name)
    return set(got) if isinstance(got, list) else None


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


def objects(doc: dict):
    """Every object in a definition, its catalog specs written as strings included."""
    yield from _walk(doc)
    for spec in catalog_specs(doc):
        yield from _walk(spec)


def has(obj: dict, path: str) -> bool:
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return False
        obj = obj[part]
    return True


def used(tier: str, doc: dict, reg: dict, shared_ids=frozenset()) -> dict[str, str]:
    """{feature: what shows it}, for the Desktop features a Brain, shared or Local version can be seen to use."""
    if tier == "lite":
        return {}
    group = "brain" if tier == "brain" else "desktop"
    out = {}
    for f, e in reg["features"].items():
        for shape in e["detect"][group]:
            if any(all(has(o, p) for p in shape) for o in objects(doc)):
                out[f] = " and ".join(shape)
                break
    if tier == "brain" and "subflow-call" in reg["features"]:
        named = (doc.get("requires") or {}).get("flows") or {}
        if isinstance(named, dict) and set(named) & set(shared_ids):
            out["subflow-call"] = "requires.flows names a shared flow"
    return out


def declared(tier: str, flow: str, version: str, doc: dict, needs: dict) -> list[str]:
    if tier == "brain":
        got = (doc.get("customProperties") or {}).get(BRAIN_KEY) or []
    elif tier in DESKTOP:
        got = needs.get(f"{tier}/{flow}@{version}") or []
    else:
        got = []
    return sorted(got) if isinstance(got, list) and all(isinstance(f, str) for f in got) else []


def held(target: str, tier: str, flow: str, version: str, doc: dict, reg: dict, needs: dict) -> dict | None:
    """Why a version may not be active in `target` yet: {"waiting_for": the Desktop features the pinned Desktop
    lacks, "requires": what the pinned tamma or tamma-brain does not meet}. None when nothing holds it back."""
    waiting = sorted(set(declared(tier, flow, version, doc, needs)) - supported(reg, target))
    pin = reg["targets"].get(target)
    offer = pin and ({"engine": pin["engine"]} if target == "desktop" else pin)
    unmet = {k: v for k, v in requires(tier, doc).items() if not meets(offer, {k: v})} if offer else {}
    return {"waiting_for": waiting, "requires": unmet} if waiting or unmet else None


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


def reads_stages_problems(spec: dict) -> list[str]:
    """Stages are named by their place (1 = first): a message never holds a value from the file."""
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
        if s.get("kind") not in AI_KINDS:
            out.append(f"{at}: reads_stages is only allowed on work and review_vote stages")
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
            elif stages[j].get("kind") == "gate":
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
        if registry_problems(before_reg) and REGISTRY in base:
            before_reg = EMPTY
        before_sup = supported(before_reg, "desktop")
    except ValueError:
        before_reg, before_sup = EMPTY, set()
    if desktop_released(base) == desktop_released(head):
        # A feature new to the registry may come in supported: the change adds what a released Desktop already has,
        # and the check at the released commit reads its fields from the schema. One already listed waits for a release.
        out += [f"{REGISTRY}: {f} becomes supported only with a Desktop release: move Desktop's released in flows.json "
                "in the same change, where the check reads the pins and the schema"
                for f in sorted((supported(reg, "desktop") - before_sup) & set(before_reg["features"]))]
        # Lists the registry had move only with a release. The first ones come in checked at the released commit.
        lists = {k: v for k, v in (reg["targets"].get("desktop") or {}).items() if k in DESKTOP_LISTS}
        before_lists = {k: v for k, v in (before_reg["targets"].get("desktop") or {}).items() if k in DESKTOP_LISTS}
        if before_lists and lists != before_lists:
            out.append(f"{REGISTRY}: targets.desktop {', '.join(sorted(DESKTOP_LISTS))} change only with a Desktop release: move "
                       "Desktop's released in flows.json in the same change, where the check reads them")

    def ids_problem(got) -> str | None:
        if not isinstance(got, list) or not got or not all(isinstance(f, str) for f in got) or len(set(got)) != len(got):
            return "a non-empty list of feature ids, each once"
        unknown = sorted(f for f in got if f not in known)
        return f"unknown feature ids {unknown}; {REGISTRY} lists them" if unknown else None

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
        # A coded Full flow's needs come from the cell's code, not from its file: they may change with that code.
        coded = bool(m) and m[1] == "brain"
        if key not in needs:
            if path in base and not coded:
                out.append(f"{NEEDS}: {key} was published with these needs; they never change")
            continue
        if not m:
            out.append(f"{NEEDS}: {key}: a key is <shared|local|brain>/<id>@<major.minor.patch>")
            continue
        if path not in head:
            out.append(f"{NEEDS}: {key}: no such flow version")
        elif coded and catalog_specs(json.loads(head[path])):
            out.append(f"{NEEDS}: {key}: a Full flow with a catalog spec says its needs in customProperties.{BRAIN_KEY}")
        elif path in base and needs[key] != before.get(key) and not coded:
            out.append(f"{NEEDS}: {key} was published; its needs never change")
        why = ids_problem(needs[key])
        if why:
            out.append(f"{NEEDS}: {key}: {why}")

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
            for f, shown in sorted(used(tier, doc, reg, shared_ids).items()):
                if f not in have:
                    out.append(f"{path}: uses {f} ({shown}) but does not declare it in {where}")
        except (AttributeError, TypeError, ValueError):
            out.append(f"{path}: its shape is not one the engine-feature check can read")
    return out


# --- with the product clones: the engine each field needs, and the pins -------------------------------

def brain_spec_fields(catalog: dict) -> dict[str, int]:
    """{"stages.reads_stages": 3}: from tamma's activity catalog, the engine that added each catalog spec field."""
    return catalog_table("brain", catalog) or {}


def spec_uses(node, path: list[str]) -> bool:
    if isinstance(node, list):
        return any(spec_uses(v, path) for v in node)
    if not path:
        return True
    return isinstance(node, dict) and path[0] in node and spec_uses(node[path[0]], path[1:])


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
    tamma's engines table (spec_fields_added) for Brain, tamma-brain's engine.features for Lite."""
    out = []
    for path, data in sorted(versions.items()):
        try:
            doc = json.loads(data)
            if tier == "brain":
                says = minimum((doc.get("requires") or {}).get("engine") or ">=1")
                for field, since in sorted(brain_spec_fields(catalog).items()):
                    if says < (since,) and any(spec_uses(spec, field.split(".")) for spec in catalog_specs(doc)):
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


def _body(source: str, start: str) -> str:
    """The text of the Rust item that starts at `start`, to its closing brace at the same indent."""
    i = source.find(start)
    if i < 0:
        return ""
    indent = source[source.rfind("\n", 0, i) + 1:i]
    end = source.find(f"\n{indent}}}", i)
    return source[i:end if end > 0 else len(source)]


def executor_tools(brain_exec_rs: str) -> set[str]:
    """The allowed_tools names the Desktop's Brain executor maps to a harness tool (TurnPermissions::for_call); any
    other name blocks the step."""
    body = _body(brain_exec_rs, "fn for_call(")
    arms = re.findall(r'^\s*("[\w]+"(?:\s*\|\s*"[\w]+")*)\s*=>', body[body.find("match name"):], re.M)
    return {n for arm in arms for n in re.findall(r'"([\w]+)"', arm)}


def executor_git_keys(brain_exec_rs: str) -> set[str]:
    """The git_action keys the Desktop's Brain executor runs (fn git_action); any other key is blocked."""
    body = _body(brain_exec_rs, "fn git_action(")
    keys = set(re.findall(r'\bkey == "([\w.-]+)"', body))
    for group in re.findall(r"matches!\(\s*key,\s*([^)]*)\)", body):
        keys |= set(re.findall(r'"([\w.-]+)"', group))
    keys |= set(re.findall(r'^\s*"([\w.-]+)" => &\[', body, re.M))
    return keys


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
    if any(k in pins["desktop"] for k in DESKTOP_LISTS):
        if "brain_exec.rs" not in files:
            out.append(f"{REGISTRY}: the released Desktop has no brain_exec.rs to read its tools and git action keys from")
        else:
            for name, got in (("tools", executor_tools(files["brain_exec.rs"])), ("git_action_keys", executor_git_keys(files["brain_exec.rs"]))):
                if name in pins["desktop"] and set(pins["desktop"][name]) != got:
                    out.append(f"{REGISTRY}: targets.desktop.{name} is {sorted(pins['desktop'][name])}, the released Desktop's "
                               f"Brain executor takes {sorted(got)}")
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
