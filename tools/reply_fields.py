"""Tamma's reply fields: what Tamma's server reads from each prompt's reply, and how the prompts here compare.

  contracts/tamma/reply-fields.v1.json    tamma's list, vendored byte for byte
  contracts/tamma/reply-fields.pin.json   where it came from: repository, commit, path and sha256
  contracts/tamma/known-differences.json  the differences the prompts here have today, each to be fixed

In tamma's list a cell is a role/action: `shapes` names the reply shapes the server accepts (a reply must match one),
`text` says the raw text is used, and `askFor` names what the prompt should ask for (empty: use the shapes). A shape
maps a path (`a.b` a field, `a[]` a list item, `[]` an item when the whole reply is a list) to its `type`, whether it
is `required`, its allowed `values` (case-insensitive when `ignoresCase`), and `otherwise`, the value the server takes
for any other. `id` marks a value that names something in the request or reply; `refused` a field whose text gets the
reply refused.

For each prompt here that the list covers, the check takes the largest JSON sample the prompt writes (an object as
tools/prompts.py finds them, or a whole list) as its reply, and compares it with the cell's best-matching shape: required fields missing, fields the shape lacks,
types, values the server does not accept (in samples, and in prose after the field's name on its line), refused fields, and what
what `askFor` names, among the matched shape's fields, that the prompt never asks for. A field the shape lacks is listed once, not
again for the fields below it. A cell with no shapes (the raw text is used), or whose prompt states no JSON reply
while its text is used, has nothing to compare.

The check fails when the differences are not exactly the known ones: a new difference, or a fixed one still listed.
Messages name prompts, paths and values, never other text of a prompt.
"""
from __future__ import annotations

import json
import re

import prompts as pr
from layout import Tree, sha256

DIR = "contracts/tamma/"
FIELDS = DIR + "reply-fields.v1.json"
PIN = DIR + "reply-fields.pin.json"
KNOWN = DIR + "known-differences.json"
SCHEMA = "tamma.reply-fields.v1"
TYPES = {bool: "boolean", int: "integer", float: "number", str: "string", list: "array", dict: "object"}


class Invalid(ValueError):
    pass


def load(tree: Tree) -> dict:
    """Tamma's list, after checking it against its pin. Raises Invalid."""
    if FIELDS not in tree or PIN not in tree:
        raise Invalid(f"{FIELDS} and {PIN} go together")
    try:
        pin = json.loads(tree[PIN])
        doc = json.loads(tree[FIELDS])
    except ValueError:
        raise Invalid(f"{FIELDS} or {PIN} is not JSON") from None
    if set(pin) != {"repository", "commit", "path", "sha256"} or not re.fullmatch(r"[0-9a-f]{40}", str(pin["commit"])):
        raise Invalid(f"{PIN} holds repository, commit (a full SHA), path and sha256")
    if sha256(tree[FIELDS]) != pin["sha256"]:
        raise Invalid(f"{FIELDS} is not the file its pin names: its sha256 differs")
    if doc.get("schema") != SCHEMA or not isinstance(doc.get("cells"), dict) or not isinstance(doc.get("shapes"), dict):
        raise Invalid(f"{FIELDS} is not {SCHEMA}")
    for cell, entry in doc["cells"].items():
        missing = [s for s in entry.get("shapes", []) if s not in doc["shapes"]]
        if missing:
            raise Invalid(f"{FIELDS}: {cell} names shapes it does not define: {', '.join(missing)}")
    return doc


# --- what a prompt states ------------------------------------------------------------------------------------------

def leaves(node, path: str, out: dict[str, list]) -> None:
    """Every path of a sample, `a[]` for list items included, with the sample values at it."""
    if path:
        out.setdefault(path, []).append(node)
    if isinstance(node, dict):
        for key, value in node.items():
            leaves(value, f"{path}.{key}" if path else key, out)
    elif isinstance(node, list):
        for value in node:
            leaves(value, f"{path}[]", out)


def prose_values(body: str, names: dict[str, str]) -> dict[str, set[str]]:
    """Values named in prose: each `ticked` word that is not a field belongs to the nearest field named before it on
    its line (`names` maps a name or dotted path to its path)."""
    out: dict[str, set[str]] = {}
    for line in pr.BLOCK.sub("", body).split("\n"):
        field = None
        for t in pr.TICKED.findall(line):
            if t in names:
                field = names[t]
            elif field and t not in pr.LITERALS:
                out.setdefault(field, set()).add(t)
    return out


LIST = re.compile(r'(?<![\w\]`])\[(?=\s*["{])')


def list_samples(body: str) -> list:
    """Each JSON list of strings or objects written outside input blocks and outside any object sample: a reply that
    is a whole list."""
    text, out = pr.BLOCK.sub("", body), []
    for m in LIST.finditer(text):
        try:
            value, _ = json.JSONDecoder().raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(value, list) and value:
            out.append(value)
    return out


def stated(body: str) -> list[dict[str, list]]:
    """Each JSON sample of the prompt, as {path: [sample values]}, largest first."""
    out = []
    objects = pr.json_samples(body)
    inside = json.dumps(objects)
    lists = [v for v in list_samples(body) if json.dumps(v)[1:-1] not in inside]
    for sample in objects + lists:
        paths: dict[str, list] = {}
        leaves(sample, "", paths)
        out.append(paths)
    return sorted(out, key=len, reverse=True)


# --- comparing ------------------------------------------------------------------------------------------------------

def parent(path: str) -> str:
    if path.endswith("[]"):
        return path[:-2]
    return path.rsplit(".", 1)[0] if "." in path else ""


def accepts(field: dict, value: str) -> bool:
    values = field.get("values")
    if not values:
        return True
    if field.get("ignoresCase"):
        return value.lower() in {v.lower() for v in values}
    return value in values


def elsewhere(fields: dict, path: str) -> list[dict]:
    return [f for p, f in fields.items() if p != path and f.get("values")]


def type_of(value) -> str | None:
    return None if value is None else TYPES.get(type(value))


def compare(sample: dict[str, list], prose: dict[str, set[str]], shape: dict) -> list[tuple[str, str, str, str]]:
    """(path, kind, what the prompt says, what tamma expects) for one sample against one shape."""
    fields = shape["fields"]
    out = []
    for path, field in sorted(fields.items()):
        up = parent(path)
        if field.get("required") and path not in sample and (up == "" or up in sample):
            out.append((path, "missing", "absent", f"required {field['type']}"))
        if field.get("refused") and path in sample:
            out.append((path, "refused", "asks for it", "the reply is refused when it has any text"))
    for path, values in sorted(sample.items()):
        field = fields.get(path)
        if field is None:
            if parent(path) == "" or parent(path) in fields:  # below an unknown field, the field says it all
                out.append((path, "unknown", "states it", "not in the shape"))
            continue
        kinds = {t for t in map(type_of, values) if t}
        want = field["type"]
        ok = {"integer": {"integer"}, "number": {"integer", "number"}, "uuid": {"string"}}.get(want, {want})
        if kinds and not kinds <= ok and not (want == "string" and kinds <= {"string"}):
            out.append((path, "type", "/".join(sorted(kinds)), want))
        offered: set[str] = set()
        for v in values:
            if isinstance(v, str) and field.get("values"):
                offered.update(pr.allowed(v) if "|" in v else [v])
        if field.get("values"):
            # A word in prose that another field of the shape allows is about that field ("`decision` is
            # `request-changes` when an issue is `critical`").
            offered |= {v for v in prose.get(path, set()) if not any(accepts(f, v) for f in elsewhere(fields, path))}
        default = str(field.get("otherwise", "")).lower()
        bad = sorted(v for v in offered if not accepts(field, v) and v not in pr.LITERALS and v.lower() != default)
        if bad:
            expects = "|".join(field["values"])
            if "otherwise" in field:
                expects += f" (any other is read as {field['otherwise']})"
            out.append((path, "values", "|".join(bad), expects))
    return out


def differences(tree: Tree, doc: dict) -> list[str]:
    """Every difference between the prompts here and tamma's list, one line each, sorted."""
    out = []
    for cell, entry in sorted(doc["cells"].items()):
        path = pr.prompt_file(*cell.split("/", 1))
        if path not in tree:
            out.append(f"{cell}: tamma reads it; there is no {path}")
            continue
        body = pr.parse(tree[path])[1]
        samples = stated(body)
        shapes = entry.get("shapes", [])
        if not shapes:
            continue  # raw text only
        if not samples:
            if not entry.get("text"):
                out.append(f"{cell}: states no JSON reply; tamma expects one of {', '.join(shapes)}")
            continue
        best = None
        for sample in samples[:1]:  # the reply is the largest sample; the others are parts or fragments of it
            names = {p.replace("[]", ""): p for p in sample} | {p.replace("[]", "").rsplit(".", 1)[-1]: p for p in sample}
            prose = prose_values(body, names)
            for name in shapes:
                found = compare(sample, prose, doc["shapes"][name])
                if best is None or len(found) < len(best[1]):
                    best = (name, found, sample)
        name, found, sample = best
        out += [f"{cell}: [{name}] {p}: {kind}: says {says}; tamma: {expects}" for p, kind, says, expects in found]
        def leaf(p: str) -> str:
            return p.replace("[]", "").rsplit(".", 1)[-1]
        asked, in_shape = {leaf(p) for p in sample}, {leaf(p) for p in doc["shapes"][name]["fields"]}
        out += [f"{cell}: [{name}] askFor {a}: missing: says nothing; tamma: asks for it"
                for a in entry.get("askFor", []) if a in in_shape and a not in asked]
    return sorted(dict.fromkeys(out))


def uncovered(tree: Tree, doc: dict) -> list[str]:
    """The action prompts here that tamma's list does not name."""
    return sorted(p for p in tree if pr.PROMPT_PATH.fullmatch(p) and not p.endswith(f"/{pr.SYSTEM}.md")
                  and "/".join(pr.PROMPT_PATH.fullmatch(p).groups()) not in doc["cells"])


def covered(doc: dict) -> set[str]:
    return {pr.prompt_file(*c.split("/", 1)) for c in doc["cells"]}


def problems(tree: Tree) -> list[str]:
    """The vendored list matches its pin, and the differences are exactly the known ones."""
    if not any(p.startswith(DIR) for p in tree):
        return []
    try:
        doc = load(tree)
    except Invalid as e:
        return [str(e)]
    try:
        known = json.loads(tree.get(KNOWN, b"[]"))
    except ValueError:
        return [f"{KNOWN} is not JSON"]
    now = differences(tree, doc)
    out = [f"reply fields: new difference: {d}" for d in now if d not in known]
    out += [f"reply fields: fixed, so take it out of {KNOWN}: {d}" for d in known if d not in now]
    return out
