"""Prompts: the texts Tamma's agents are given, published to every store beside the flows (docs/STORE.md, "Prompts").

  prompts/<role>/_system.md    the role's system text
  prompts/<role>/<action>.md   one action of that role

A role is lowercase words joined by `_`, an action lowercase words joined by `-`. Each file starts with front
matter between two `---` lines: `version` (a whole number from 1), and optionally `variables` (comma separated),
`enableTools` (true or false) and `maxTokens` (a whole number from 1). Those are the only keys.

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
from layout import FLOW_PATH, Tree, sha256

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
    return out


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
