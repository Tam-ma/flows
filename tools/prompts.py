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
# What says how to reply: the reply's shape (Reply with / in, Respond with), its field rules, a JSON sample, or a
# heading about the reply. A system text's "Reply with exactly the output the task specifies" defers to the task.
REPLY = re.compile(r"^(?:(?:Reply|Respond) (?:with|in) (?!exactly the output the task specifies)|Field rules\b|```json\b"
                   r"|#+ .*\b(?:[Rr]eply|[Oo]utput|[Rr]esponse) (?:format|shape)\b)", re.M)

# The secret scan. This repository is public: a prompt holds no credential and no path of anyone's machine.
SECRETS = {
    "an AWS access key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "a GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})",
    "a Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "an API key": r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}",
    "a Google API key": r"\bAIza[0-9A-Za-z_-]{35}",
    "a JSON web token": r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.",
    "an absolute machine path": r"(?:(?<![\w.~])/(?:Users|home)/[A-Za-z0-9._-]+/|\b[A-Za-z]:\\Users\\|(?<![\w.])/private/(?:tmp|var)/"
                                r"|(?<![\w.])/var/folders/)",
}
SECRET_RES = {what: re.compile(p) for what, p in SECRETS.items()}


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


def method_problems(body: str) -> list[str]:
    """What keeps a prompt's method part from being sent as a step's method. Empty when it passes."""
    method = method_part(body)
    out = [f"its method part uses {{{{{v}}}}}; only {', '.join('{{%s}}' % m for m in METHOD_VARIABLES)} may be there"
           for v in sorted(set(placeholders(method)) - set(METHOD_VARIABLES))]
    if BLOCK.search(method):
        out.append("its method part has an input block [name]…[/name]")
    if REPLY.search(method):
        out.append("its method part has a reply format")
    return out


def method_passes(data: bytes) -> bool:
    try:
        return not method_problems(parse(data)[1])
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
    out += [f"{path}: holds what looks like {what}" for what, r in SECRET_RES.items() if r.search(text)]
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


def problems(base: Tree, head: Tree, active=frozenset()) -> list[str]:
    """Every prompt file is valid, every role has its system text, and every prompt a new or `active` flow version
    (paths like shared/<id>/<version>.json) names is here and its method part passes. A prompt that was on the base
    and that an active version names cannot be removed or renamed."""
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
    for path in sorted(p for p in head if FLOW_PATH.fullmatch(p) and (p not in base or p in active)):
        try:
            doc = json.loads(head[path])
            refs = stage_prompts(FLOW_PATH.fullmatch(path)[1], doc) if isinstance(doc, dict) else []
        except (ValueError, AttributeError, TypeError):
            continue  # check.py says what is wrong with the file
        for ref in dict.fromkeys(refs):
            if ref is None:
                if path not in base:
                    out.append(f'{path}: a stage\'s prompt is {{"role", "action"}}: a role and an action as prompts/ names them')
                continue
            f = prompt_file(*ref)
            if f not in head:
                gone = f in base and path in active
                out.append(f"{path}: {'/'.join(ref)} " + ("cannot be removed or renamed: this active version names it"
                                                          if gone else "is no such prompt"))
            elif not method_passes(head[f]):
                out.append(f"{path}: names {'/'.join(ref)}, whose method part does not pass (tools/prompts.py)")
    return out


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
            if ref is None or "/".join(ref) not in index:
                out.append(f"{flow}@{entry['active']} names prompt " + ("/".join(ref) if ref else "that is not {role, action}"))
    return out
