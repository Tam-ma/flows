"""Prompts: the texts Tamma's agents are given, published to every store beside the flows (docs/STORE.md, "Prompts").

  prompts/<role>/_system.md    the role's system text
  prompts/<role>/<action>.md   one action of that role

A role is lowercase words joined by `_`, an action lowercase words joined by `-`. Each file starts with front
matter between two `---` lines: `version` (a whole number from 1), and optionally `variables` (comma separated),
`enableTools` (true or false) and `maxTokens` (a whole number from 1). Those are the only keys.

A file may hold the line `## Standalone input and reply` once. Above it is the method part, the only part the
engines send; from it on is the standalone part, for callers that are not flows. A file without it is all method.

Messages name paths, keys and variable names, never the text of a prompt.
"""
from __future__ import annotations

import json
import re

import features
from layout import FLOW_PATH, Tree, sha256

ROLE = r"[a-z]+(?:_[a-z]+)*"
ACTION = r"[a-z]+(?:-[a-z]+)*"
SYSTEM = "_system"
PROMPT_PATH = re.compile(rf"prompts/({ROLE})/({SYSTEM}|{ACTION})\.md")
MAX_PROMPT = 64 << 10
STANDALONE = "## Standalone input and reply"
METHOD_VARIABLES = ("role", "conventions")  # filled by the engine itself, the same for every step
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
NUMBER = re.compile(r"[1-9][0-9]*")
PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}")
KEYS = ("version", "variables", "enableTools", "maxTokens")

# An input block: a line [name], later a line [/name]. A block named inside a sentence is not one.
BLOCK = re.compile(r"^\[([A-Za-z][A-Za-z0-9_-]*)\][ \t]*$.*?^\[/\1\][ \t]*$", re.M | re.S)
# What says how to reply. A reply's shape (a line, indented or not, that starts Reply with / in, Respond with or
# Output), "return only JSON", "in this format / of this shape", its field rules, a JSON sample, a heading about the
# reply, or what "your final" summary or reply is to be.
REPLY = re.compile(r"^[ \t]*(?:(?:Reply|Respond) (?:with|in)\b|Output\b|Field rules\b|```json\b)"
                   r"|\b[Rr]eturn (?:only )?(?:the |a |one )?JSON\b"
                   r"|\b(?:in|of) (?:this|the following) (?:format|shape|structure)\b"
                   r"|^#+ .*\b(?:[Rr]eply|[Oo]utput|[Rr]esponse) (?:format|shape)\b"
                   r"|\b[Yy]our final\b[^.\n]*\b(?:summary|reply|answer|output|report|message)\b", re.M)
# The one exception, in a system text only: this sentence, which defers to the task's own format.
DEFERS = re.compile(r"^Reply with exactly the output the task specifies\.(?= |$)", re.M)

# The secret scan. This repository is public: a prompt holds no credential and no path of anyone's machine.
SECRETS = {
    "an AWS access key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "a GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})",
    "a Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "an API key": r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}",
    "a Google API key": r"\bAIza[0-9A-Za-z_-]{35}",
    "a JSON web token": r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.",
    "an absolute machine path": r"(?<![\w.~/])/(?:private/tmp|private/var|var/folders|tmp)/\S",
}
SECRET_RES = {what: re.compile(p) for what, p in SECRETS.items()}
# Checked one by one against the allowlists below.
CREDENTIAL = re.compile(r"(?i)\b[\w-]*(?:password|passwd|secret|api[_-]?key|token|access[_-]?key)[ \t]*[:=][ \t]*[\"']?"
                        r"([^\s\"'`,;]{12,})")
HOME = re.compile(r"(?:(?<![\w.~/])/(?:Users|home)/|(?<![\w])[A-Za-z]:[\\/]Users[\\/])([A-Za-z0-9._-]+)")
DRIVE = re.compile(r"(?<![\w])[A-Za-z]:[\\/](?!Users[\\/])")
# Documentation placeholders, not anyone's: a home folder of these names, and a credential value that is a
# placeholder (<…>, ${…}, {{…}}, $NAME, one character repeated), names an example domain, or has no digit.
PLACEHOLDER_USERS = {"user", "username", "you", "yourname", "your-name", "name", "me", "example"}


def placeholder_value(value: str) -> bool:
    return (value.startswith(("<", "${", "{{", "$", "%")) or "example" in value.lower()
            or re.fullmatch(r"(.)\1+", value) is not None or not re.search(r"[0-9]", value)
            or not re.search(r"[A-Za-z]", value))


def scan(text: str) -> list[str]:
    """What kinds of secret or machine path `text` seems to hold. Never the text itself."""
    found = [what for what, r in SECRET_RES.items() if r.search(text)]
    if any(not placeholder_value(m[1]) for m in CREDENTIAL.finditer(text)):
        found.append("a credential")
    if "an absolute machine path" not in found and (
            any(m[1].lower() not in PLACEHOLDER_USERS for m in HOME.finditer(text)) or DRIVE.search(text)):
        found.append("an absolute machine path")
    return found


class Invalid(ValueError):
    pass


def parse(data: bytes) -> tuple[dict, str]:
    """(front matter, body). Raises Invalid, whose text names no value of the file."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid("not UTF-8") from None
    if "\r" in text:
        raise Invalid("line endings must be LF")
    lines = text.split("\n")
    if lines[0] != "---":
        raise Invalid("no front matter: the first line is ---")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise Invalid("the front matter has no closing --- line") from None
    front: dict = {}
    for line in lines[1:end]:
        m = re.fullmatch(r"([A-Za-z]+):(?: (.*))?", line)
        if not m:
            raise Invalid("a front matter line is not `key: value`")
        key, value = m[1], (m[2] or "").strip()
        if key not in KEYS:
            raise Invalid(f"unknown front matter key {key}: the keys are {', '.join(KEYS)}")
        if key in front:
            raise Invalid(f"front matter has {key} twice")
        if key in ("version", "maxTokens"):
            if not NUMBER.fullmatch(value):
                raise Invalid(f"{key} is a whole number from 1")
            front[key] = int(value)
        elif key == "enableTools":
            if value not in ("true", "false"):
                raise Invalid("enableTools is true or false")
            front[key] = value == "true"
        else:
            names = [v.strip() for v in value.split(",")] if value else []
            if not all(NAME.fullmatch(n) for n in names) or len(set(names)) != len(names):
                raise Invalid("variables is a comma-separated list of different names")
            front[key] = names
    if "version" not in front:
        raise Invalid("the front matter needs a version")
    return front, "\n".join(lines[end + 1:])


def placeholders(text: str) -> list[str]:
    return PLACEHOLDER.findall(text)


def method_part(body: str) -> str:
    lines = body.split("\n")
    return "\n".join(lines[:lines.index(STANDALONE)]) + "\n" if STANDALONE in lines else body


def method_problems(body: str, system: bool = False) -> list[str]:
    """What keeps a prompt's method part from being sent as a step's method. Empty when it passes. `system`: it is a
    role's _system text, which the engines send before every action's."""
    method = method_part(body)
    out = [f"its method part uses {{{{{v}}}}}; only {', '.join('{{%s}}' % m for m in METHOD_VARIABLES)} may be there"
           for v in sorted(set(placeholders(method)) - set(METHOD_VARIABLES))]
    if BLOCK.search(method):
        out.append("its method part has an input block [name]…[/name]")
    if REPLY.search(DEFERS.sub("", method) if system else method):
        out.append("its method part has a reply format")
    return out


def method_passes(path: str, data: bytes) -> bool:
    try:
        return not method_problems(parse(data)[1], system=path.endswith(f"/{SYSTEM}.md"))
    except Invalid:
        return False


def file_problems(path: str, data: bytes) -> list[str]:
    if len(data) > MAX_PROMPT:
        return [f"{path}: over {MAX_PROMPT} bytes"]
    try:
        front, body = parse(data)
    except Invalid as e:
        return [f"{path}: {e}"]
    out = []
    used = placeholders(body)
    if any(not NAME.fullmatch(p) for p in used):
        out.append(f"{path}: a placeholder is not {{{{name}}}}")
    names = {p for p in used if NAME.fullmatch(p)}
    listed = front.get("variables", [])
    out += [f"{path}: uses {{{{{v}}}}}, which variables does not list" for v in sorted(names - set(listed))]
    out += [f"{path}: variables lists {v}, which it never uses" for v in listed if v not in names]
    if body.split("\n").count(STANDALONE) > 1:
        out.append(f"{path}: the line {STANDALONE} comes more than once")
    text = data.decode("utf-8")
    out += [f"{path}: holds what looks like {what}" for what in scan(text)]
    return out


def stage_prompts(tier: str, doc: dict) -> list[tuple[str, str] | None]:
    """The (role, action) each stage's `prompt` names, None for one that is not {"role", "action"} of valid names.
    Brain: the stages of every catalog spec (as tools/features.py finds them); shared and Local: the flow's stages;
    Lite: the stages of every workflow of the pack."""
    if tier == "brain":
        stages = [s for spec in features.catalog_specs(doc) if isinstance(spec.get("stages"), list) for s in spec["stages"]]
    elif tier == "lite":
        stages = [s for w in features.lite_workflows(doc) if isinstance(w.get("stages"), list) for s in w["stages"]]
    else:
        stages = doc.get("stages") if isinstance(doc.get("stages"), list) else []
    out = []
    for s in stages:
        if not isinstance(s, dict) or "prompt" not in s:
            continue
        ref = s["prompt"]
        ok = (isinstance(ref, dict) and set(ref) == {"role", "action"} and isinstance(ref["role"], str)
              and isinstance(ref["action"], str) and re.fullmatch(ROLE, ref["role"]) and re.fullmatch(ACTION, ref["action"]))
        out.append((ref["role"], ref["action"]) if ok else None)
    return out


def prompt_file(role: str, action: str) -> str:
    return f"prompts/{role}/{action}.md"


def problems(base: Tree, head: Tree) -> list[str]:
    """Every prompt file is valid and every role has its system text. Every prompt a flow version's stage names is here,
    with its role's _system, and both method parts pass. A prompt that a published flow version names cannot be removed
    or renamed, whether that version is active or not: a product may fall back to any listed version (deploy.choose)."""
    out = []
    roles: set[str] = set()
    for path in sorted(p for p in head if p.startswith("prompts/")):
        m = PROMPT_PATH.fullmatch(path)
        if not m:
            out.append(f"{path}: only prompts/<role>/_system.md and prompts/<role>/<action>.md belong in prompts/ "
                       "(a role is lowercase words joined by _, an action lowercase words joined by -)")
            continue
        roles.add(m[1])
        out += file_problems(path, head[path])
    out += [f"prompts/{r} has no _system.md" for r in sorted(roles) if prompt_file(r, SYSTEM) not in head]
    for path in sorted(p for p in head if FLOW_PATH.fullmatch(p)):
        new = path not in base
        try:
            doc = json.loads(head[path])
            refs = stage_prompts(FLOW_PATH.fullmatch(path)[1], doc) if isinstance(doc, dict) else []
        except (ValueError, AttributeError, TypeError):
            continue  # check.py says what is wrong with the file
        found = []
        for ref in dict.fromkeys(refs):
            if ref is None:
                if new:
                    found.append(f'{path}: a stage\'s prompt is {{"role", "action"}}: a role and an action as prompts/ names them')
                continue
            for role, action in ((ref[0], SYSTEM), ref):  # the engines send both
                f = prompt_file(role, action)
                if f not in head:
                    found.append(f"{path}: {role}/{action} " + ("cannot be removed or renamed: this published version names it"
                                                                if f in base and not new else "is no such prompt"))
                elif not method_passes(f, head[f]):
                    found.append(f"{path}: names {role}/{action}, whose method part does not pass (tools/prompts.py)")
        out += dict.fromkeys(found)
    try:
        index, objects = build(head)
    except Invalid:
        return out  # file_problems says what
    return out + cell_problems(head, index, objects)


def build(tree: Tree) -> tuple[dict, dict[str, bytes]]:
    """The index's `prompts`, and each object to store by its path. Raises Invalid for a file that is not valid."""
    index, objects = {}, {}
    for path in sorted(tree):
        m = PROMPT_PATH.fullmatch(path)
        if not m:
            continue
        data = tree[path]
        if len(data) > MAX_PROMPT:
            raise Invalid(f"{path} is over {MAX_PROMPT} bytes")
        try:
            front, _ = parse(data)
        except Invalid as e:
            raise Invalid(f"{path}: {e}") from None
        digest = sha256(data)
        obj = f"prompts/{m[1]}/{m[2]}/{digest}.md"
        index[f"{m[1]}/{m[2]}"] = {"path": obj, "sha256": digest, "size": len(data), "version": front["version"],
                                   **({"variables": front["variables"]} if front.get("variables") else {})}
        objects[obj] = data
    return index, objects


def missing(tree: Tree, flows: dict, index: dict) -> list[str]:
    """`<id>@<version> names prompt <role>/<action>` for each prompt the active version of a flow in `flows` (an
    index's flows) names that `index` (an index's prompts) lacks."""
    out = []
    for flow, entry in sorted(flows.items()):
        try:
            doc = json.loads(tree[f"{entry['source']}/{flow}/{entry['active']}.json"])
        except (KeyError, ValueError):
            continue
        for ref in dict.fromkeys(stage_prompts(entry["source"], doc) if isinstance(doc, dict) else []):
            if ref is None:
                out.append(f"{flow}@{entry['active']} names prompt that is not {{role, action}}")
                continue
            for key in (f"{ref[0]}/{SYSTEM}", "/".join(ref)):  # the engines send both
                if key not in index:
                    out.append(f"{flow}@{entry['active']} names prompt {key}")
    return list(dict.fromkeys(out))


# --- what a Brain cell would refuse (tamma 84addf9, engine 13) -------------------------------------------------
# A cell reads the index's prompts and leaves out every version that names one it cannot use, and every version
# that calls one of those (BrainFlowStoreReader.cs resolves the prompts before BrainFlowSubflows.Check). The check
# and the deploy refuse the same here, so that no published flow quietly drops out of a cell. Paths are tamma's,
# under apps/tamma-elsa/src/Tamma.ElsaServer/ at Tam-ma/tamma 84addf99973a2c7fe46f1025b526e0e78c14de46.
# BrainFlows/Store/BrainPrompts.cs:33, MaxStepBytes: the role's text, the action's and the brief, together.
MAX_STEP = 128 << 10
# BrainCell/CatalogFlowPolicy.Prompts.cs:81 appends f" (Revision round {n}.)" to an AI stage's brief after a revise
# round, n at most MaxReviseRounds, 10 (BrainCell/CatalogFlowPolicy.cs:462): 21 bytes at most.
DEFAULT_REVISE_ROUNDS, MAX_REVISE_ROUNDS = 3, 10  # BrainCell/CatalogFlowPolicy.cs:461-462
MAX_SUFFIX = len(f" (Revision round {MAX_REVISE_ROUNDS}.)")
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
INDEX_KEY = re.compile(rf"({ROLE})/({SYSTEM}|{ACTION})")


def suffix(rounds: int) -> str:
    return f" (Revision round {rounds}.)" if rounds > 0 else ""


def body_of(data: bytes) -> str | None:
    """What a step sends of a prompt file, as BrainPrompts.BodyOf (BrainPrompts.cs:52-61): CRLF read as LF, no front
    matter, nothing from the standalone line on, no space around it. None when nothing is left or it is not text."""
    try:
        text = data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end < 0:
        return None
    body = text[end + 5:]
    standalone = re.search(rf"^{re.escape(STANDALONE)}$", body, re.M)
    if standalone:
        body = body[:standalone.start()]
    return body.strip() or None


def longest_brief(spec: dict, stage: dict) -> int:
    """The bytes of the longest brief `stage` can be sent with, as CatalogFlowPolicy.LongestBriefOf
    (CatalogFlowPolicy.Prompts.cs:77-93): its brief, or its title when the brief is blank or a fill; with the suffix
    of the most revise rounds when one can come back to it (from the first stage a non-gate's on_revise_stage names,
    or an undo stage), and the stage is a work or review_vote stage."""
    stages = [s if isinstance(s, dict) else {} for s in (spec.get("stages") if isinstance(spec.get("stages"), list) else [])]
    ids = [s.get("stage_id") for s in stages]
    back = [ids.index(s["on_revise_stage"]) for s in stages
            if s.get("kind") != "gate" and isinstance(s.get("on_revise_stage"), str) and s["on_revise_stage"].strip()
            and s["on_revise_stage"] in ids]
    at = next((i for i, s in enumerate(stages) if s is stage), -1)
    again = bool(back) and (stage.get("only_on_fail") is True or at >= min(back))
    rounds = spec.get("max_revise_rounds")
    rounds = rounds if type(rounds) is int else DEFAULT_REVISE_ROUNDS
    rounds = min(max(rounds, 0), MAX_REVISE_ROUNDS) if again else 0
    brief = stage.get("brief")
    text = brief if isinstance(brief, str) and brief.strip() else stage.get("title") if isinstance(stage.get("title"), str) else ""
    return len((text + (suffix(rounds) if stage.get("kind") in features.AI_KINDS else "")).encode())


def entry_problems(key: str, entry, objects: dict[str, bytes]) -> list[str]:
    """Why a cell would not use the index's entry `key`, as BrainPromptIndexEntry.IsFor (BrainPrompts.cs:21) and
    BrainPrompts.ResolveAsync (BrainPrompts.cs:103-122) read it. Names no text of the prompt."""
    if not INDEX_KEY.fullmatch(key):
        return ["its name is not <role>/<action> or <role>/_system"]
    if not isinstance(entry, dict):
        return ["its entry is not an object"]
    out = []
    sha, size, path = entry.get("sha256"), entry.get("size"), entry.get("path")
    if not (isinstance(sha, str) and SHA256_HEX.fullmatch(sha)):
        out.append("its sha256 is not 64 lowercase hex digits")
    if not isinstance(path, str) or path != f"prompts/{key}/{sha}.md":
        out.append("its path is not prompts/<role>/<action>/<sha256>.md (prompts/<role>/_system/<sha256>.md for a "
                   "system text) of its own name and sha256")
    if type(size) is not int:
        out.append("its size is not a whole number")
    data = objects.get(path) if isinstance(path, str) else None
    if data is None:
        return out + ["it has no object at its path"]
    if sha256(data) != sha:
        out.append("its sha256 is not the digest of its object")
    if not 1 <= len(data) <= MAX_PROMPT:
        out.append(f"its object is not 1 byte to {MAX_PROMPT} bytes")
    if type(size) is int and size != len(data):
        out.append("its size is not its object's size")
    if not data.replace(b"\r\n", b"\n").startswith(b"---\n"):
        out.append("its object does not start with front matter: its first line is ---")
    elif body_of(data) is None:
        out.append("the cell would have nothing to send of it (no closing ---, not UTF-8, or no text above the standalone part)")
    return out


def _calls(doc: dict) -> set[str]:
    """The flows a Brain version starts: requires.flows, and each catalog spec stage's sub_flow."""
    named = (doc.get("requires") or {}).get("flows") if isinstance(doc.get("requires"), dict) else None
    out = set(named) if isinstance(named, dict) else set()
    for spec in features.catalog_specs(doc):
        for s in spec.get("stages") if isinstance(spec.get("stages"), list) else []:
            sub = s.get("sub_flow") if isinstance(s, dict) else None
            if isinstance(sub, dict) and isinstance(sub.get("workflow_id"), str):
                out.add(sub["workflow_id"])
    return out


def cell_problems(tree: Tree, index: dict, objects: dict[str, bytes]) -> list[str]:
    """What a Brain cell would refuse of the index `index` (an index's prompts, whose objects are `objects`) and the
    Brain versions in `tree`: each prompt it would not read, and each stage over the limits of BrainPrompts.TooLarge
    (BrainPrompts.cs:96-101). Each names the versions it would leave out, and those that call them."""
    bad = {k: entry_problems(k, e, objects) for k, e in index.items()}
    bad = {k: why for k, why in bad.items() if why}
    sizes = {k: len(body_of(objects[e["path"]]).encode()) for k, e in index.items() if k not in bad}
    versions: dict[str, dict] = {}
    for path in sorted(tree):
        m = FLOW_PATH.fullmatch(path)
        if not m or m[1] != "brain":
            continue
        try:
            doc = json.loads(tree[path])
        except ValueError:
            continue
        if isinstance(doc, dict):
            versions[f"{m[2]}@{m[3]}"] = doc

    def unavailable(direct: set[str]) -> str:
        if not direct:
            return "no flow names it"
        out, flows = set(direct), {v.split("@")[0] for v in direct}
        while True:
            more = {v for v, doc in versions.items() if v not in out and _calls(doc) & flows}
            if not more:
                break
            out |= more
            flows |= {v.split("@")[0] for v in more}
        callers = sorted(out - direct)
        return ("a cell would leave these unavailable: " + ", ".join(sorted(direct))
                + (", and through sub-flow calls " + ", ".join(callers) if callers else ""))

    naming: dict[str, set[str]] = {k: set() for k in bad}
    stage_found: list[tuple[str, str]] = []
    for v, doc in versions.items():
        for spec in features.catalog_specs(doc):
            stages = spec.get("stages") if isinstance(spec.get("stages"), list) else []
            for n, s in enumerate(stages, 1):
                ref = stage_prompts("shared", {"stages": [s]})
                if not ref or ref[0] is None:
                    continue  # no prompt, or one the product check refuses
                keys = (f"{ref[0][0]}/{SYSTEM}", "/".join(ref[0]))
                missing = [k for k in keys if k not in index or k in bad]
                for k in missing:
                    naming.setdefault(k, set()).add(v)
                    bad.setdefault(k, ["not in the index"])
                if missing:
                    continue
                brief = longest_brief(spec, s)
                total = brief + sizes[keys[0]] + sizes[keys[1]]
                if brief > MAX_PROMPT:
                    stage_found.append((v, f"{v} stage {n}: its longest brief is {brief} bytes, over {MAX_PROMPT}"))
                elif total > MAX_STEP:
                    stage_found.append((v, f"{v} stage {n}: {keys[0]}, {keys[1]} and its longest brief come to {total} "
                                           f"bytes, over {MAX_STEP}"))
    out = [f"prompt {k}: {'; '.join(why)}; {unavailable(naming.get(k, set()))}" for k, why in sorted(bad.items())]
    out += [f"{what}; {unavailable({v})}" for v, what in stage_found]
    return out
