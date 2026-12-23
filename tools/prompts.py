"""Prompts: the texts Tamma's agents are given, published to every store beside the flows (docs/STORE.md, "Prompts").

  prompts/<role>/_system.md    the role's system text
  prompts/<role>/<action>.md   one action of that role

A role is lowercase words joined by `_`, an action lowercase words joined by `-`. Each file starts with front
matter between two `---` lines: `version` (a whole number from 1), and optionally `variables` (comma separated),
`required` (comma separated, some of `variables`, never empty), `enableTools` (true or false) and `maxTokens` (a whole
number from 1). Those are the only keys.

A file may hold the line `## Standalone input and reply` once. Above it is the method part, the only part the
engines send; from it on is the standalone part, for callers that are not flows. A file without it is all method.

  prompts/_shared/system-rules.md   the rules every role's system text holds

A source file, never published: it has no front matter, and every _system.md holds its method part byte for byte in
its own method part, so that one edit here and a copy into each changes them all alike. Nothing else goes in _shared/.

Messages name paths, keys and variable names, never the text of a prompt.
"""
from __future__ import annotations

import json
import re

import features
import subflows
from layout import FLOW_PATH, VERSION, Tree, sha256

ROLE = r"[a-z]+(?:_[a-z]+)*"
ACTION = r"[a-z]+(?:-[a-z]+)*"
SYSTEM = "_system"
PROMPT_PATH = re.compile(rf"prompts/({ROLE})/({SYSTEM}|{ACTION})\.md")
MAX_PROMPT = 64 << 10
STANDALONE = "## Standalone input and reply"
SHARED = "prompts/_shared/"
SHARED_RULES = SHARED + "system-rules.md"
METHOD_VARIABLES = ("role", "conventions")  # filled by the engine itself, the same for every step
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
NUMBER = re.compile(r"[1-9][0-9]*")
PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}")
KEYS = ("version", "variables", "required", "enableTools", "maxTokens")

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
                raise Invalid(f"{key} is a comma-separated list of different names")
            if key == "required" and not names:
                # tamma's PublishedPrompt.Read drops a prompt with an empty `required` (PublishedPrompt.cs:56).
                raise Invalid("required names no variable: leave the line out instead")
            front[key] = names
    if "version" not in front:
        raise Invalid("the front matter needs a version")
    # A required name is one of the variables (PublishedPrompt.cs:61), or tamma drops the prompt.
    for name in front.get("required", []):
        if name not in front.get("variables", []):
            raise Invalid(f"required lists {name}, which variables does not list")
    return front, "\n".join(lines[end + 1:])


def placeholders(text: str) -> list[str]:
    return PLACEHOLDER.findall(text)


def method_part(body: str) -> str:
    lines = body.split("\n")
    return "\n".join(lines[:lines.index(STANDALONE)]) + "\n" if STANDALONE in lines else body


def shared_method(data: bytes) -> str:
    """The method part of the shared rules. Raises Invalid when the file is not UTF-8 text with LF line endings."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid("not UTF-8") from None
    if "\r" in text:
        raise Invalid("line endings must be LF")
    return method_part(text)


def shared_problems(base: Tree, head: Tree) -> list[str]:
    """prompts/_shared/ holds the shared rules and nothing else, and every _system.md's method part holds theirs. Once
    the rules are here they cannot be removed: without them nothing would compare the copies."""
    out = [f"{path}: only {SHARED_RULES} belongs in {SHARED}" for path in sorted(head)
           if path.startswith(SHARED) and path != SHARED_RULES]
    if SHARED_RULES not in head:
        return out + ([f"{SHARED_RULES}: cannot be removed: every _system.md holds its rules"] if SHARED_RULES in base else [])
    data = head[SHARED_RULES]
    if len(data) > MAX_PROMPT:
        return out + [f"{SHARED_RULES}: over {MAX_PROMPT} bytes"]
    try:
        rules = shared_method(data)
    except Invalid as e:
        return out + [f"{SHARED_RULES}: {e}"]
    out += [f"{SHARED_RULES}: holds what looks like {what}" for what in scan(data.decode("utf-8"))]
    if not rules.strip():
        return out + [f"{SHARED_RULES}: its method part is empty"]
    for path in sorted(p for p in head if p.endswith(f"/{SYSTEM}.md") and PROMPT_PATH.fullmatch(p)):
        try:
            body = parse(head[path])[1]
        except Invalid:
            continue  # file_problems says what is wrong with it
        if rules not in method_part(body):
            out.append(f"{path}: does not hold the method part of {SHARED_RULES} byte for byte")
    return out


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
    out += [f"{path}: required lists {v}, which it never uses" for v in front.get("required", []) if v not in names]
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
    for path in sorted(p for p in head if p.startswith("prompts/") and not p.startswith(SHARED)):
        m = PROMPT_PATH.fullmatch(path)
        if not m:
            out.append(f"{path}: only prompts/<role>/_system.md and prompts/<role>/<action>.md belong in prompts/ "
                       "(a role is lowercase words joined by _, an action lowercase words joined by -)")
            continue
        roles.add(m[1])
        out += file_problems(path, head[path])
    out += [f"prompts/{r} has no _system.md" for r in sorted(roles) if prompt_file(r, SYSTEM) not in head]
    out += shared_problems(base, head)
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


# --- reply contracts --------------------------------------------------------------------------------------------
# Tamma's server parses many prompts' replies, so a prompt that already exists keeps its reply: every field, by its
# full path, and every allowed value. tests/fixtures/prompt-replies.json records them, from the prompts as they were
# before any rewrite. A contract holds:
#   fields  every JSON path in the prompt's reply samples ("issues[].severity", "summary.decision"), fenced or inline,
#           outside input blocks;
#   enums   each path whose sample value lists its allowed values ("major|minor"), with those values;
#   values  the `values` that prose names on a line about a reply field ("`labels` holds one of `flaky`, …"), which
#           no sample lists.

REPLY_BASELINE = "tests/fixtures/prompt-replies.json"
TICKED = re.compile(r"`([A-Za-z][A-Za-z0-9_.-]*)`")
LITERALS = {"true", "false", "null"}


def json_samples(body: str) -> list:
    """Every JSON object written in `body` outside input blocks, outermost only, that parses."""
    text, out, i = BLOCK.sub("", body), [], 0
    while (i := text.find("{", i)) >= 0:
        j = i + 1
        while j < len(text) and text[j] in " \t\n":
            j += 1
        if j == len(text) or text[j] not in '"}':
            i += 1
            continue
        depth, k, in_string, escaped = 0, i, False, False
        while k < len(text):
            c = text[k]
            if in_string:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    in_string = False
                elif c == "\n":
                    break
            elif c == '"':
                in_string = True
            elif c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        try:
            out.append(json.loads(text[i:k + 1]))
            i = k + 1
        except ValueError:
            i += 1
    return out


def allowed(value: str) -> list[str]:
    """"a|b (only when x)|c or null" -> a, b, c, null."""
    out = []
    for part in value.split("|"):
        part = re.sub(r"\s*\([^)]*\)\s*$", "", part.strip())
        out += [v.strip() for v in re.split(r"\s+or\s+", part) if v.strip()]
    return out


def walk(node, path: str, fields: set[str], enums: dict[str, set[str]]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            sub = f"{path}.{key}" if path else key
            fields.add(sub)
            walk(value, sub, fields, enums)
    elif isinstance(node, list):
        for value in node:
            walk(value, f"{path}[]", fields, enums)
    elif isinstance(node, str) and "|" in node and path:
        enums.setdefault(path, set()).update(allowed(node))


def reply_contract(body: str) -> dict:
    fields: set[str] = set()
    enums: dict[str, set[str]] = {}
    for sample in json_samples(body):
        walk(sample, "", fields, enums)
    names = {f.replace("[]", "") for f in fields} | {f.replace("[]", "").rsplit(".", 1)[-1] for f in fields}
    values = set()
    for line in BLOCK.sub("", body).split("\n"):
        ticked = TICKED.findall(line)
        if any(t in names for t in ticked):
            values.update(t for t in ticked if t not in names and t not in LITERALS)
    return {"fields": sorted(fields), "enums": {k: sorted(v) for k, v in sorted(enums.items())}, "values": sorted(values)}


def reply_changes(baseline: dict, tree: Tree) -> list[str]:
    """What a prompt in `baseline` ({path: contract}) changed of its reply. A new field beside the old ones, with its
    own allowed values, is allowed; a field gone, a field's allowed values changed, or a value its prose names gone or
    added, is not."""
    out = []
    for path, was in sorted(baseline.items()):
        if path not in tree:
            out.append(f"{path}: is gone, and tamma parses its reply")
            continue
        try:
            now = reply_contract(parse(tree[path])[1])
        except Invalid as e:
            out.append(f"{path}: {e}")
            continue
        out += [f"{path}: reply field {f} is gone" for f in was["fields"] if f not in now["fields"]]
        out += [f"{path}: the allowed values of {k} changed" for k, v in was["enums"].items()
                if k in now["enums"] and now["enums"][k] != v or k not in now["enums"] and k in now["fields"]]
        out += [f"{path}: reply value {v} is no longer named" for v in was["values"] if v not in now["values"]]
        known = set(was["values"]).union(*now["enums"].values())
        out += [f"{path}: names a new reply value {v}" for v in now["values"] if v not in known]
    return out


def reply_baseline(tree: Tree) -> dict:
    """Every action prompt's reply contract, for REPLY_BASELINE."""
    return {p: reply_contract(parse(d)[1]) for p, d in sorted(tree.items())
            if PROMPT_PATH.fullmatch(p) and not p.endswith(f"/{SYSTEM}.md")}


def build(tree: Tree) -> tuple[dict, dict[str, bytes]]:
    """The index's `prompts`, and each object to store by its path. Raises Invalid for a file that is not valid."""
    index, objects = {}, {}
    for path in sorted(tree):
        m = PROMPT_PATH.fullmatch(path)
        if not m or path.startswith(SHARED):  # a source folder, never published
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


# --- what a Brain cell would refuse (tamma 69db5bf, engine 14) -------------------------------------------------
# A cell reads the index's prompts and leaves out every version that names one it cannot use, and every version
# that calls one of those (BrainFlowStoreReader.cs resolves the prompts before BrainFlowSubflows.Check). The check
# and the deploy refuse the same here, so that no published flow quietly drops out of a cell. Paths are tamma's,
# under apps/tamma-elsa/src/Tamma.ElsaServer/ at Tam-ma/tamma 69db5bf9a3cf0404ba009fbbc83a052d38668da4.
# BrainFlows/Store/BrainPrompts.cs:33, MaxStepBytes: the role's text, the action's and the brief, together; Lite's is
# the same (tamma-brain-protocol v1.rs:185, MAX_PROMPT_TEXT_BYTES).
PRODUCT_MAX_STEP = 128 << 10
# What this repository allows a stage: 1 KiB less. The gateway adds a watermark of a few hundred bytes to the step
# text, which neither count here sees, so a stage at the products' own limit could still be refused at run time.
MAX_STEP = PRODUCT_MAX_STEP - (1 << 10)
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


# --- what Lite's gateway would refuse (tamma-brain e4a2f4a, engine 6) -----------------------------------------
# Paths are tamma-brain's at Tam-ma/tamma-brain e4a2f4a51d04c65a8d073d4f460b71a2c82be836. A Lite stage's step carries
# the role's text, the action's and the stage's compiled brief as three parts; a workflow is offered only when every
# stage it can reach, its spawned children's included, fits with the least brief it can have
# (crates/tamma-brain-core/src/engine.rs:548, stage_prompt.rs:132-146). The bounds are the protocol's
# (crates/tamma-brain-protocol/src/v1.rs:182, 185, 1192-1211): each part 1 byte to 64 KiB, all of them at most 128 KiB.
# The total is held to MAX_STEP, 127 KiB, here as for Brain.
# Lite reads a file otherwise than a cell (stage_prompt.rs:45-71): front matter is optional, a byte order mark goes,
# leading space and \r stay, and only the end is trimmed.
LITE_NAME = re.compile(r"[a-z0-9_-]{1,64}")  # tamma-brain-protocol v1.rs prompt_name_ok
# crates/tamma-brain-core/src/watermark.rs:281-291, shortest_block_len: the shortest "Working agreements" block of its
# LINES (watermark.rs:47-120) and HEADING (watermark.rs:122). Every brief carries one, after a line end.
LITE_SHORTEST_BLOCK = 461
# crates/tamma-brain-core/src/compiler.rs:268-289, role_label, by the protocol's snake_case role names.
LITE_ROLES = {"orchestrator": "Orchestrator", "product_owner": "Product Owner", "developer": "Developer",
              "devops": "DevOps", "sre": "SRE", "tester": "Tester", "architect": "Architect", "reviewer": "Reviewer",
              "pentester": "Pentester", "tech_writer": "Tech Writer", "ux_designer": "UX Designer",
              "researcher": "Researcher", "dba": "DBA", "scrum_master": "Scrum Master", "support": "Support",
              "planner": "Planner", "implementer": "Implementer", "repairer": "Repairer"}
# Each template variable as compiler.rs:141-192 renders it for least_step_bytes' context (stage_prompt.rs:152-178):
# an issue titled "x" with nothing else, attempt 1 of unlimited, no prior step, no decisions.
LITE_LEAST_VARS = {"issue.title": "x", "issue.summary": "(no description provided)", "issue.labels": "none",
                   "issue.language": "unspecified", "prior.status": "none (first step)",
                   "prior.summary": "No prior step output.", "attempt": "1", "max_attempts": "unlimited",
                   "user.decisions": "(none)"}


def lite_text(data: bytes) -> str | None:
    """What Lite sends of a prompt file, as stage_prompt::method_text (stage_prompt.rs:45-71). None when nothing is left."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    text = text.removeprefix("\ufeff")
    lines = [line + "\n" for line in text.split("\n")[:-1]] + ([text.split("\n")[-1]] if text.split("\n")[-1] else [])

    def bare(line: str) -> str:
        return line.rstrip("\n").rstrip("\r")
    at = 0
    if lines and bare(lines[0]) == "---":
        close = next((i for i in range(1, len(lines)) if bare(lines[i]) == "---"), None)
        if close is None:
            return None
        at = close + 1
    body = []
    for line in lines[at:]:
        if bare(line) == STANDALONE:
            break
        body.append(line)
    kept = "".join(body).rstrip()
    return kept if kept.strip() else None


def lite_least_step(stage: dict) -> int:
    """The fewest bytes a step of a Lite stage sends as its own part, as stage_prompt::least_step_bytes
    (stage_prompt.rs:152-178): compile_brief (compiler.rs:293-334) for the least context, a line end, and the shortest
    agreements block. A stage without a template sends 1. A template_file is counted as empty: this repository's
    packs have none, and the count stays a lower bound."""
    template = stage.get("template")
    if not isinstance(template, str):
        return 1 if "template_file" not in stage else len(LITE_ROLES.get(stage.get("role"), "")) + 1 + LITE_SHORTEST_BLOCK
    out = (f"# Work order: {stage.get('title') if isinstance(stage.get('title'), str) else ''}\n\n"
           f"Role: {LITE_ROLES.get(stage.get('role'), '')} · Attempt 1\nIssue: x\n\n")
    out += re.sub(r"\{\{(.*?)\}\}", lambda m: LITE_LEAST_VARS.get(m[1].strip(), ""), template, flags=re.S)
    if not out.endswith("\n"):
        out += "\n"
    checks = [c for c in stage.get("acceptance_checks") or [] if isinstance(c, str)]
    if checks:
        out += "\n## Acceptance checks\n\n" + "".join(f"- {c}\n" for c in checks)
    return len(out.encode()) + 1 + LITE_SHORTEST_BLOCK


def lite_entry_ok(key: str, entry: dict) -> bool:
    """Whether Lite's gateway may list the entry, as flow_store.rs:117-127 (prompt_entry_ok). One that may not refuses
    the whole index (flow_store.rs:349): every Lite workflow is unavailable."""
    role, _, action = key.partition("/")
    sha, size, path = entry.get("sha256"), entry.get("size"), entry.get("path")
    return (bool(LITE_NAME.fullmatch(role)) and bool(LITE_NAME.fullmatch(action)) and isinstance(sha, str)
            and bool(SHA256_HEX.fullmatch(sha)) and type(size) is int and 0 <= size <= MAX_PROMPT
            and path == f"prompts/{key}/{sha}.md")


BRAIN, LITE = "brain", "lite"


# tamma's reader of the store's prompts (Tamma.Api, which the SaaS server and the cells run). Before tamma #827 it drops a
# prompt whose front matter has a key it does not know, `required` among them (PublishedPrompt.cs:48-56 at 5444175).
PUBLISHED_PROMPT = "apps/tamma-elsa/src/Tamma.Api/Services/PromptStore/Published/PublishedPrompt.cs"


def reader_problems(tree: Tree, reader: str | None) -> list[str]:
    """The prompts in `tree` that list `required` when `reader`, the source of the tamma's PublishedPrompt.cs (None: it
    has none, so it reads no prompts from the store), does not read that key: that tamma would drop them."""
    if reader is None or re.search(r'"required"\s*=>', reader):
        return []
    out = []
    for path in sorted(tree):
        if PROMPT_PATH.fullmatch(path):
            try:
                front = parse(tree[path])[0]
            except Invalid:
                continue
            if "required" in front:
                out.append(f"{path}: lists required, which this tamma does not read: it would drop the prompt")
    return out


def entry_faults(key: str, entry, objects: dict[str, bytes]) -> list[tuple[str, set[str]]]:
    """Why a product would not use the index's entry `key`: (why, the products that would not). A Brain cell as
    BrainPromptIndexEntry.IsFor (tamma BrainPrompts.cs:21) and BrainPrompts.ResolveAsync (BrainPrompts.cs:103-122);
    Lite as check_prompt (tamma-brain flow_store.rs:100-106, which IndexedPrompt::check calls) and method_text. Names no text of the prompt."""
    both = {BRAIN, LITE}
    if not INDEX_KEY.fullmatch(key):
        return [("its name is not <role>/<action> or <role>/_system", both)]
    if not isinstance(entry, dict):
        return [("its entry is not an object", both)]
    out = []
    sha, size, path = entry.get("sha256"), entry.get("size"), entry.get("path")
    if not (isinstance(sha, str) and SHA256_HEX.fullmatch(sha)):
        out.append(("its sha256 is not 64 lowercase hex digits", both))
    if not isinstance(path, str) or path != f"prompts/{key}/{sha}.md":
        out.append(("its path is not prompts/<role>/<action>/<sha256>.md (prompts/<role>/_system/<sha256>.md for a "
                    "system text) of its own name and sha256", both))
    if type(size) is not int:
        out.append(("its size is not a whole number", both))
    data = objects.get(path) if isinstance(path, str) else None
    if data is None:
        return out + [("it has no object at its path", both)]
    if sha256(data) != sha:
        out.append(("its sha256 is not the digest of its object", both))
    if not 1 <= len(data) <= MAX_PROMPT:
        out.append((f"its object is not 1 byte to {MAX_PROMPT} bytes", both))
    if type(size) is int and size != len(data):
        out.append(("its size is not its object's size", both))
    opens = data.replace(b"\r\n", b"\n").startswith(b"---\n")
    if not opens:
        out.append(("its object does not start with front matter: its first line is ---", {BRAIN}))
    nothing = ({BRAIN} if opens and body_of(data) is None else set()) | ({LITE} if lite_text(data) is None else set())
    if nothing:
        out.append(("a product would have nothing to send of it (front matter that never closes, not UTF-8, or no "
                    "text above the standalone part)", nothing))
    return out


def _spawns(workflow: dict) -> set[str]:
    out = set()
    for s in workflow.get("stages") if isinstance(workflow.get("stages"), list) else []:
        spawn = s.get("spawn") if isinstance(s, dict) else None
        for sp in spawn if isinstance(spawn, list) else [spawn]:
            if isinstance(sp, dict) and isinstance(sp.get("workflow_id"), str):
                out.add(sp["workflow_id"])
    return out


def _calls(doc: dict, pins: dict[str, str] | None = None) -> set[str]:
    """The exact versions a Brain version starts, as <id>@<version>, as tamma's BrainFlowSubflows.Check reads them
    (BrainFlows/BrainFlowSubflows.cs:33-38, 102): each catalog spec stage's sub_flow, at the version it pins. A bare
    x.y.z pins it (FlowSemVer.cs:63-72); ^ and ~ pin one only through the index's calls, which the deploy writes
    from subflows/lock.json (`pins`, this version's entry there). A flow an end only offers (next_flow) is looked up
    when the run ends, so it never takes its caller with it."""
    out = set()
    for spec in features.catalog_specs(doc):
        for s in spec.get("stages") if isinstance(spec.get("stages"), list) else []:
            sub = s.get("sub_flow") if isinstance(s, dict) else None
            if not (isinstance(sub, dict) and isinstance(sub.get("workflow_id"), str) and isinstance(sub.get("version"), str)):
                continue
            if re.fullmatch(VERSION, sub["version"].strip()):
                out.add(f"{sub['workflow_id']}@{sub['version'].strip()}")
            elif sub["workflow_id"] in (pins or {}):
                out.add(f"{sub['workflow_id']}@{pins[sub['workflow_id']]}")
    return out


def _stage_ref(stage) -> tuple[str, str] | None:
    ref = stage_prompts("shared", {"stages": [stage]})
    return ref[0] if ref else None


def cell_problems(tree: Tree, index: dict, objects: dict[str, bytes]) -> list[str]:
    """What a Brain cell or Lite's gateway would refuse of the index `index` (an index's prompts, whose objects are
    `objects`) and the Brain and Lite versions in `tree`: each prompt one would not read, and each stage over its
    limits. Each names the versions (a Brain flow version, or a workflow of a Lite pack version) it would leave out, and
    those that call them. A Brain cell, as tamma's BrainPrompts.TooLarge (BrainPrompts.cs:96-101), counts the brief a
    step can be sent with; Lite counts the least brief (see lite_least_step)."""
    faults = {k: entry_faults(k, e, objects) for k, e in index.items()}
    faults = {k: f for k, f in faults.items() if f}
    whole_lite = sorted(k for k, e in index.items() if not (isinstance(e, dict) and lite_entry_ok(k, e)))
    for k in whole_lite:  # one only Lite refuses, such as a name over 64 characters, refuses its whole index too
        if not any(LITE in who for _, who in faults.get(k, [])):
            faults.setdefault(k, []).append(("the Lite gateway may not list it (each name 1 to 64 of a-z 0-9 - _, a "
                                              f"path of its name and sha256, at most {MAX_PROMPT} bytes)", {LITE}))
    refused = {p: {k for k, f in faults.items() if any(p in who for _, who in f)} for p in (BRAIN, LITE)}

    brain: dict[str, dict] = {}
    lock = subflows.read_lock(tree.get(subflows.LOCK))
    pins = {f"{p.split('/')[1]}@{p.split('/')[2].removesuffix('.json')}": c for p, c in lock.items() if p.startswith(f"{BRAIN}/")}
    lite: dict[str, tuple[str, dict]] = {}  # "<pack>@<version> workflow <id>": (its pack version, the workflow)
    for path in sorted(tree):
        m = FLOW_PATH.fullmatch(path)
        if not m or m[1] not in (BRAIN, LITE):
            continue
        try:
            doc = json.loads(tree[path])
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        if m[1] == BRAIN:
            brain[f"{m[2]}@{m[3]}"] = doc
        else:
            for w in features.lite_workflows(doc):
                if isinstance(w.get("workflow_id"), str):
                    lite[f"{m[2]}@{m[3]} workflow {w['workflow_id']}"] = (f"{m[2]}@{m[3]}", w)

    def callers(unit: str) -> set[str]:
        if unit in brain:
            return {v for v, doc in brain.items() if unit in _calls(doc, pins.get(v))}
        pack, w = lite[unit]
        return {u for u, (p, other) in lite.items() if p == pack and w["workflow_id"] in _spawns(other)}

    def unavailable(direct: set[str], every_lite: bool = False) -> str:
        if not direct and not every_lite:
            return "no flow names it"
        out, todo = set(direct), list(direct)
        while todo:
            for c in callers(todo.pop()) - out:
                out.add(c)
                todo.append(c)
        later = sorted(out - direct)
        text = ("a product would leave these unavailable: " + ", ".join(sorted(direct))
                + (", and through sub-flow calls " + ", ".join(later) if later else "")) if direct else ""
        if every_lite:
            text += ("; " if text else "") + "a Lite gateway would refuse the whole index: every Lite workflow"
        return text

    naming: dict[str, set[str]] = {}
    stage_found: list[tuple[str, str]] = []

    def stage_keys(unit: str, product: str, stage) -> tuple[str, str] | None:
        """The two keys a stage names, when the product can read both; else it records the unit against them."""
        ref = _stage_ref(stage)
        if ref is None:
            return None  # no prompt, or one the product check refuses
        keys = (f"{ref[0]}/{SYSTEM}", "/".join(ref))
        bad = [k for k in keys if k not in index or k in refused[product]]
        for k in bad:
            naming.setdefault(k, set()).add(unit)
            faults.setdefault(k, [("not in the index", {BRAIN, LITE})])
        return None if bad else keys

    for v, doc in brain.items():
        for spec in features.catalog_specs(doc):
            for n, s in enumerate(spec.get("stages") if isinstance(spec.get("stages"), list) else [], 1):
                keys = stage_keys(v, BRAIN, s)
                if not keys:
                    continue
                sizes = [len(body_of(objects[index[k]["path"]]).encode()) for k in keys]
                brief = longest_brief(spec, s)
                if brief > MAX_PROMPT:
                    stage_found.append((v, f"{v} stage {n}: its longest brief is {brief} bytes, over {MAX_PROMPT}"))
                elif brief + sum(sizes) > MAX_STEP:
                    stage_found.append((v, f"{v} stage {n}: {keys[0]}, {keys[1]} and its longest brief come to "
                                           f"{brief + sum(sizes)} bytes, over {MAX_STEP}"))
    for unit, (_, w) in lite.items():
        for n, s in enumerate(w.get("stages") if isinstance(w.get("stages"), list) else [], 1):
            keys = stage_keys(unit, LITE, s)
            if not keys:
                continue
            sizes = [len(lite_text(objects[index[k]["path"]]).encode()) for k in keys]
            step = lite_least_step(s)
            if step > MAX_PROMPT:
                stage_found.append((unit, f"{unit} stage {n}: its least step text is {step} bytes, over {MAX_PROMPT}"))
            elif step + sum(sizes) > MAX_STEP:
                stage_found.append((unit, f"{unit} stage {n}: {keys[0]}, {keys[1]} and its least step text come to "
                                          f"{step + sum(sizes)} bytes, over {MAX_STEP}"))

    out = []
    for k, f in sorted(faults.items()):
        who = set().union(*(w for _, w in f))
        direct = {u for u in naming.get(k, set()) if (BRAIN if u in brain else LITE) in who}
        out.append(f"prompt {k}: {'; '.join(why for why, _ in f)}; {unavailable(direct, k in whole_lite and bool(lite))}")
    out += [f"{what}; {unavailable({u})}" for u, what in stage_found]
    # A cell sets aside the versions that are not for its pool before it checks sub-flow calls (BrainFlowStoreReader.cs:153-157),
    # so a caller whose pinned child is not for one of its pools is left out there.
    # Only that pool's cell leaves them out: a caller goes with them there when it runs in that pool too.
    for v, doc in sorted(brain.items()):
        for call in sorted(_calls(doc, pins.get(v))):
            for pool in sorted(_pools(doc) - _pools(brain[call])) if call in brain else []:
                gone, todo = {v}, [v]
                while todo:
                    for c in callers(todo.pop()) - gone:
                        if pool in _pools(brain[c]):
                            gone.add(c)
                            todo.append(c)
                later = sorted(gone - {v})
                out.append(f"{v} calls {call}, which is not for the {pool} pool; a {pool} cell would leave out {v}"
                           + (", and through sub-flow calls " + ", ".join(later) if later else ""))
    return out


def _pools(doc: dict) -> set[str]:
    """The pools a Brain version may run in: its customProperties["tamma:pools"] (BrainFlowFile.RunsIn)."""
    got = (doc.get("customProperties") or {}).get("tamma:pools")
    return {x for x in got if isinstance(x, str)} if isinstance(got, list) else set()
