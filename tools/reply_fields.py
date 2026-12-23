"""Tamma's reply fields: what Tamma's server reads from each prompt's reply, and how the prompts here compare.

  contracts/tamma/reply-fields.v1.json    tamma's list, vendored byte for byte
  contracts/tamma/reply-fields.pin.json   where it came from: repository, commit, path and sha256

In tamma's list a cell is a role/action: `shapes` names the reply shapes the server accepts (a reply must match one),
`text` says the raw text is used, and `askFor` names what the prompt should ask for (empty: use the shapes). A shape
maps a path (`a.b` a field, `a[]` a list item, `[]` an item when the whole reply is a list) to its `type`, whether it
is `required` (only `when` other fields have given values, and not when a field in `orElse` is there instead), its
allowed `values` (case-insensitive when `ignoresCase`), and `otherwise`, the value the server takes for any other.
`id` marks a value that names something in the request or reply; `refused` a field whose text gets the reply refused.

For each prompt here that the list covers, the check takes the largest JSON sample the prompt writes (an object as
tools/prompts.py finds them, or a whole list; a sample inside another is a part of it) as its reply, and compares it
with each of the cell's shapes, reporting the closest: a reply of the wrong kind (an object where tamma reads a list,
or the other way), required fields missing, types (null only where a field is optional), values the server does not
accept (in samples, and in prose after the field's name, up to the end of its sentence or clause), refused fields, and
what `askFor` names that the prompt states at none of the shape's paths for it. A prompt covers every reply it allows,
so a `when` holds when the prompt lets the named field take one of its values: a sample's alternatives (`"a|b"`),
either boolean, or a value its prose names; `"*"` needs content that is not empty. Two paths through the same list
mean the same item: where the sample's item states the field, its own value decides, and an `orElse` field has to be
in that item. Blocker types ignore `_`, `-` and spaces. Tamma's readers ignore fields a shape lacks (the list's
`extraFields`), so a prompt may state more, except where a shape gives its own `extraFields` as `refused`: there a
field the shape lacks gets the reply refused. A cell with no shapes reads no fields; one with shapes needs a JSON reply even when its text is also used.

The check fails on any difference. Prompts the list does not name are not checked here.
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
    if doc.get("extraFields") != "ignored":
        raise Invalid(f"{FIELDS}: the check takes extraFields to be ignored, and the list does not say so")
    for name, shape in doc["shapes"].items():
        if shape.get("extraFields", "ignored") not in ("ignored", "refused"):
            raise Invalid(f"{FIELDS}: {name}: extraFields is ignored or refused")
        for path, field in shape["fields"].items():
            named = list(field.get("when", {})) + list(field.get("orElse", []))
            if any(n not in shape["fields"] for n in named) or not all(
                    isinstance(v, list) and v for v in field.get("when", {}).values()):
                raise Invalid(f"{FIELDS}: {name} {path}: when or orElse names a field the shape does not define")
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


CLAUSE = re.compile(r"`([A-Za-z][A-Za-z0-9_.-]*)`|\b(when|whenever|if|unless|where|while|because|except)\b|[.;!?](?:\s|$)",
                    re.I)


def prose_values(body: str, names: dict[str, str], literals: bool = False) -> dict[str, set[str]]:
    """Values named in prose: each `ticked` word that is not a field belongs to the nearest field named before it on
    its line, up to the end of the sentence or a word that starts another clause ("`decision` is `approve` when no issue is `major`": `major` is
    not about `decision`). `names` maps a name or dotted path to its path. `true`, `false` and `null` count only with
    `literals`."""
    out: dict[str, set[str]] = {}
    for line in pr.BLOCK.sub("", body).split("\n"):
        field = None
        for m in CLAUSE.finditer(line):
            t = m.group(1)
            if t is None:  # a new sentence or clause
                field = None
            elif t in names:
                field = names[t]
            elif field and (literals or t not in pr.LITERALS):
                out.setdefault(field, set()).add(t)
    return out


LIST = re.compile(r'(?<![\w\]`])\[(?=\s*["{])')


def list_samples(body: str) -> list:
    """Each JSON list of strings or objects written outside input blocks: a reply that is a whole list."""
    text, out = pr.BLOCK.sub("", body), []
    for m in LIST.finditer(text):
        try:
            value, _ = json.JSONDecoder().raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(value, list) and value:
            out.append(value)
    return out


def flat(sample) -> dict[str, list]:
    paths: dict[str, list] = {}
    leaves(sample, "", paths)
    return paths


def stated(body: str) -> list:
    """Each JSON sample of the prompt (an object, or a whole list), largest first. A sample written inside another is a
    part of it, not a reply."""
    objects, lists = pr.json_samples(body), list_samples(body)

    def within(part, wholes) -> bool:
        return any(json.dumps(part) in json.dumps(w) and part != w for w in wholes)
    out = [o for o in objects if not within(o, lists)] + [v for v in lists if not within(v, objects)]
    return sorted(out, key=lambda v: len(flat(v)), reverse=True)


# --- comparing ------------------------------------------------------------------------------------------------------

def parent(path: str) -> str:
    if path.endswith("[]"):
        return path[:-2]
    return path.rsplit(".", 1)[0] if "." in path else ""


def leaf(path: str) -> str:
    return path.replace("[]", "").rsplit(".", 1)[-1]


BLOCKER_TYPES = {"blocker_type"}  # tamma's README: the blocker types also ignore `_`, `-` and spaces


def accepts(field: dict, value: str, path: str = "") -> bool:
    values = field.get("values")
    if not values:
        return True
    if leaf(path) in BLOCKER_TYPES:
        squash = lambda v: re.sub(r"[_\- ]", "", v).lower()  # noqa: E731
        return squash(value) in {squash(v) for v in values}
    if field.get("ignoresCase"):
        return value.lower() in {v.lower() for v in values}
    return value in values


def type_of(value) -> str:
    return "null" if value is None else TYPES.get(type(value), "unknown")


def walk(node, path: str, anchors: dict | None = None):
    """(node, anchors) for each node at `path` under `node`, every list item taken in turn. `anchors` maps each list
    item path passed (`a[]`) to the item, so that another path through the same list can mean the same item."""
    segs = [s for s in path.split(".") if s] if path else []

    def go(node, i, prefix, anchors):
        if i == len(segs):
            yield node, anchors
            return
        seg = segs[i]
        name = seg.replace("[]", "")
        if name:
            if not isinstance(node, dict) or name not in node:
                return
            node, prefix = node[name], f"{prefix}.{name}" if prefix else name
        yield from items(node, i, prefix, anchors, seg.count("[]"))

    def items(node, i, prefix, anchors, depth):
        if not depth:
            yield from go(node, i + 1, prefix, anchors)
            return
        if isinstance(node, list):
            for item in node:
                yield from items(item, i, prefix + "[]", {**anchors, prefix + "[]": item}, depth - 1)

    yield from go(node, 0, "", dict(anchors or {}))


def shares(path: str, anchors: dict) -> str | None:
    """The deepest list item in `anchors` that `path` goes through, if any."""
    shared = [k for k in anchors if path == k or path.startswith(k + ".") or path.startswith(k + "[")]
    return max(shared, key=len) if shared else None


def resolve(path: str, anchors: dict, root) -> list:
    """The nodes at `path`, through the same list items as `anchors` where the paths share a list, else any."""
    key = shares(path, anchors)
    if key:
        rest = path[len(key):].lstrip(".")
        return [anchors[key]] if not rest else [n for n, _ in walk(anchors[key], rest)]
    return [n for n, _ in walk(root, path)]


def possible(nodes: list, said: set[str]) -> set[str]:
    """The values, lower case, that the prompt lets a reply give: the nodes' alternatives (`"a|b"`), either boolean
    when one shows a boolean, and what its prose says (`said`)."""
    out: set[str] = set(said)
    for v in nodes:
        if isinstance(v, bool):
            out |= {"true", "false"}
        elif isinstance(v, str):
            out.update(pr.allowed(v) if "|" in v else [v])
        elif isinstance(v, (int, float)):
            out.add(str(v))
    return {v.lower() for v in out}


def filled(value) -> bool:
    return value not in (None, "", [], {})


def holds(when: dict[str, list], anchors: dict, root, triggers: dict[str, set[str]]) -> bool:
    """Whether a reply the prompt allows can meet `when`, for the item `anchors` names: each field is stated in the
    sample or named in prose, and has content when `"*"` is allowed, or can take one of the values. A prompt covers
    every reply it allows, so one that can is enough. Where the field is in the same list item as the one required,
    and the sample's item states it, the item's own value decides: prose speaks of the field in general."""
    for path, values in when.items():
        nodes = resolve(path, anchors, root)
        said = None if nodes and shares(path, anchors) else triggers.get(path)
        if "*" in values:
            if not any(map(filled, nodes)) and not said:
                return False
        elif not possible(nodes, said or set()) & {str(v).lower() for v in values}:
            return False
    return True


def needed(field: dict) -> str:
    out = f"required {field['type']}"
    if field.get("when"):
        out += " when " + " and ".join(f"{p} is {'|'.join(v)}" for p, v in field["when"].items())
    if field.get("orElse"):
        out += ", unless " + " or ".join(field["orElse"]) + " is there"
    return out


def keys(node, path: str = "") -> set[str]:
    """The path of every object key in a sample, an empty key included. List items are passed through, never named
    as fields themselves."""
    out: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else key
            out.add(here)
            out |= keys(value, here)
    elif isinstance(node, list):
        for value in node:
            out |= keys(value, path + "[]")
    return out


def is_list(shape: dict) -> bool:
    return any(p == "[]" or p.startswith("[]") for p in shape["fields"])


def compare(sample, prose: dict[str, set[str]], shape: dict,
            triggers: dict[str, set[str]] | None = None) -> list[tuple[str, str, str, str]]:
    """(path, kind, what the prompt says, what tamma expects) for one sample against one shape. `prose` holds the
    values prose names per field; `triggers` the same with `true`, `false` and `null`, for `when`."""
    fields, triggers = shape["fields"], triggers if triggers is not None else prose
    if is_list(shape) != isinstance(sample, list):
        says, wants = ("a list", "an object") if isinstance(sample, list) else ("an object", "a whole list")
        return [("(reply)", "type", says, wants)]
    out = []
    for path, field in sorted(fields.items()):
        if not field.get("required") or path == "[]":
            continue
        up = parent(path)
        for node, anchors in ([(sample, {})] if up == "" else walk(sample, up)):
            there = (isinstance(node, list) and bool(node)) if path.endswith("[]") else (
                isinstance(node, dict) and leaf(path) in node)
            if (not there and holds(field.get("when", {}), anchors, sample, triggers)
                    and not any(resolve(o, anchors, sample) for o in field.get("orElse", []))):
                out.append((path, "missing", "absent", needed(field)))
                break
    paths = flat(sample)
    for path, field in sorted(fields.items()):
        if field.get("refused") and path in paths:
            out.append((path, "refused", "asks for it", "the reply is refused when it has any text"))
    if shape.get("extraFields") == "refused":
        for path in sorted(keys(sample)):
            if path not in fields and not any(f.startswith((path + ".", path + "[")) for f in fields):
                out.append((path or '""', "extra", "states it", "the shape refuses a reply with a field it lacks"))
    for path, values in sorted(paths.items()):
        field = fields.get(path)
        if field is None:
            continue  # tamma's readers ignore fields the shape lacks
        kinds = {type_of(v) for v in values}
        if not field.get("required"):
            kinds.discard("null")
        want = field["type"]
        ok = {"integer": {"integer"}, "number": {"integer", "number"}, "uuid": {"string"}}.get(want, {want})
        if kinds and not kinds <= ok:
            out.append((path, "type", "/".join(sorted(kinds)), want))
        if not field.get("values"):
            continue
        offered: set[str] = set()
        for v in values:
            if isinstance(v, str):
                offered.update(pr.allowed(v) if "|" in v else [v])
        offered |= prose.get(path, set())
        default = str(field["otherwise"]).lower() if "otherwise" in field else None
        bad = sorted(v for v in offered if not accepts(field, v, path) and v.lower() != default)
        if bad:
            expects = "|".join(field["values"])
            if "otherwise" in field:
                expects += f" (any other is read as {field['otherwise']})"
            out.append((path, "values", "|".join(v or '""' for v in bad), expects))
    return out


def asked_for(sample, shape: dict, ask: list[str]) -> list[str]:
    """What `askFor` names, among the shape's fields, that the sample states at none of the shape's paths for it."""
    paths = flat(sample) if not isinstance(sample, list) or not is_list(shape) else flat(sample) | {"[]": [1]}
    out = []
    for a in ask:
        where = [p for p in shape["fields"] if leaf(p) == a]
        if where and not any(p in paths for p in where):
            out.append(a)
    return out


def prose_for(body: str, sample, shapes: list[dict]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The values the prompt's prose names per field: without, and with, `true`, `false` and `null`. A field is named
    by its path or its last name, from the sample or from the shapes."""
    names: dict[str, str] = {}
    for p in [*flat(sample), *(q for shape in shapes for q in shape["fields"])]:
        names.setdefault(p.replace("[]", ""), p)
        names.setdefault(leaf(p), p)
    return prose_values(body, names), prose_values(body, names, literals=True)


def differences(tree: Tree, doc: dict) -> list[str]:
    """Every difference between the prompts here and tamma's list, one line each, sorted."""
    out = []
    for cell, entry in sorted(doc["cells"].items()):
        path = pr.prompt_file(*cell.split("/", 1))
        if path not in tree:
            out.append(f"{cell}: tamma reads it; there is no {path}")
            continue
        shapes = entry.get("shapes", [])
        if not shapes:
            continue  # no fields are read
        body = pr.parse(tree[path])[1]
        samples = stated(body)
        if not samples:  # with `text` the reply is also used as text: it still has to match a shape
            out.append(f"{cell}: states no JSON reply; tamma expects one of {', '.join(shapes)}")
            continue
        sample = samples[0]  # the reply is the largest sample; the others are parts or fragments of it
        prose, triggers = prose_for(body, sample, [doc["shapes"][n] for n in shapes])
        best = None
        for name in shapes:
            shape = doc["shapes"][name]
            found = compare(sample, prose, shape, triggers)
            found += [("askFor " + a, "missing", "nothing", "asks for it")
                      for a in asked_for(sample, shape, entry.get("askFor", []))]
            if best is None or len(found) < len(best[1]):
                best = (name, found)
        name, found = best
        out += [f"{cell}: [{name}] {p}: {kind}: says {says}; tamma: {expects}" for p, kind, says, expects in found]
    return sorted(dict.fromkeys(out))


def uncovered(tree: Tree, doc: dict) -> list[str]:
    """The action prompts here that tamma's list does not name."""
    return sorted(p for p in tree if pr.PROMPT_PATH.fullmatch(p) and not p.endswith(f"/{pr.SYSTEM}.md")
                  and "/".join(pr.PROMPT_PATH.fullmatch(p).groups()) not in doc["cells"])


def covered(doc: dict) -> set[str]:
    return {pr.prompt_file(*c.split("/", 1)) for c in doc["cells"]}


def problems(tree: Tree) -> list[str]:
    """The vendored list matches its pin, and no prompt it names differs from it."""
    if not any(p.startswith(DIR) for p in tree):
        return []
    try:
        doc = load(tree)
    except Invalid as e:
        return [str(e)]
    return [f"reply fields: {d}" for d in differences(tree, doc)]
