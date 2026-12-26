#!/usr/bin/env python3
"""Grades a version of prompts/product_owner/define-acceptance-criteria.md on what released Desktops do with it.

  grade.py compose --release 0.1.70 --prompt FILE
  grade.py run --prompt v5=FILE --prompt v6=FILE --out DIR [--case C]... [--release R]... [--runs 3]   calls the model
  grade.py grade --out DIR                                                               grades the saved replies

README.md says what the cases hold and where each part comes from. Only `run` calls a model; no test or CI job runs it.
The reader is a port of tamma-desktop's: each function names its source as file:line at the release's tag, in
crates/tamma-workflows/src unless it says otherwise."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SYSTEM = ROOT / "prompts/product_owner/_system.md"
CASES = ("print_jobs", "loans")
RELEASES = ("0.1.69", "0.1.70", "0.1.71")
# Desktop has no default model for a role: the person ranks accounts (tamma-providers/src/roles.rs, NEEDS_RANKING). This
# is the first model its Roles page suggests for the role this step routes as (planner, so architect:
# tamma-providers/roles/suggestions.json), at the effort an unpinned turn of that role gets
# (tamma-providers/src/hub.rs: default_role_turn_options).
MODEL, EFFORT = "claude-fable-5-2", "low"


def load_case(name: str) -> dict:
    return {"name": name, **json.loads((HERE / name / "case.json").read_text(encoding="utf-8"))}


CASE = load_case(CASES[0])


def newer(release: str, than: str) -> bool:
    return RELEASES.index(release) > RELEASES.index(than)


# --- What the release sends -------------------------------------------------------------------------------------------

IN_CONTRACT = "(provided in Tamma's step contract below)"
CONVENTIONS = "Follow the repository's own conventions (AGENTS.md, CLAUDE.md and existing code)."
NOT_IN_CONTRACT = ("repository", "branch", "branchName", "attemptNumber", "contextIds")


def render(raw: str, release: str) -> str:
    """One stored prompt as the step gets it. tamma-threads/src/config/role_prompts.rs: render_template, render
    (0.1.69:327, 413; 0.1.70:363, 388; 0.1.71:511, 539) and, from 0.1.70, stage_prompts.rs."""
    if newer(release, "0.1.69"):  # cut_standalone_section, before the front matter goes
        kept = []
        for line in raw.split("\n"):
            if line.rstrip("\r") == "## Standalone input and reply":
                break
            kept.append(line)
        raw = "\n".join(kept).strip()
    if raw.startswith("---") and "\n---" in raw[3:]:
        raw = raw[3:].split("\n---", 1)[1].removeprefix("\n")

    def value(m):
        name = m[1].strip()
        if not re.fullmatch(r"[A-Za-z0-9_.]+", name):
            raise ValueError(f"invalid placeholder {name!r}")
        fixed = {"role": "product owner", "conventions": CONVENTIONS}
        return "" if name in NOT_IN_CONTRACT else fixed.get(name, IN_CONTRACT)

    out = re.sub(r"\{\{(.*?)\}\}", value, raw, flags=re.S)
    if "{{" in out:
        raise ValueError("unterminated placeholder")
    return out.strip()


def without_reply_examples(prompt: str) -> str:
    """role_prompts.rs:198 in all three: the ```json block goes, with the sentence that introduces it."""
    lines, out, i = prompt.split("\n"), [], 0
    while i < len(lines):
        close = next((j for j in range(i + 1, len(lines)) if lines[j].strip() == "```"), None)
        if lines[i].strip() != "```json" or close is None:
            out.append(lines[i])
            i += 1
            continue
        at = next((k for k in reversed(range(len(out))) if out[k].strip()), None)
        if at is not None and out[at].rstrip().endswith(":"):
            text = out[at].rstrip()
            kept = text[:text.rfind(". ") + 1]
            if kept.strip():
                out[at] = kept
            else:
                del out[at]
        i = close + 1
    text, blank = [], False
    for line in out:
        if line.strip() or not blank:
            text.append(line)
        blank = not line.strip()
    return "\n".join(text).strip()


def contract(release: str, case: dict = CASE) -> str:
    """What the release adds after the stored prompt for the case, as its own code wrote it (README.md)."""
    return (HERE / case["name"] / f"contract.{release}.txt").read_text(encoding="utf-8")


def compose(release: str, system: str, action: str, case: dict = CASE) -> str:
    """The step's input: requirements/stages.rs `prompt` (0.1.69:364, 0.1.70:400, 0.1.71:504) with role_prompts.rs:168
    `compose`. The role's system text is part of it, never a system prompt of its own."""
    role = f"{render(system, release)}\n\n{render(action, release)}"
    return f"{without_reply_examples(role)}\n\n{contract(release, case)}"


def turn_input(folder: str, text: str) -> str:
    """tamma-providers/src/hub.rs turn_request_input (0.1.69:778, 0.1.70 and 0.1.71:784): what the driver sends for a
    turn without tools. One with tools also gets a line on the sandbox."""
    return f"Project working directory: {folder}\n{text}"


# --- How the release reads the reply ----------------------------------------------------------------------------------

DEFERS = ("implementer decide", "implementer will decide", "implementer to decide", "implementer chooses",
          "implementer will choose", "decided by the implement", "left to the implement", "up to the implement",
          "developer decide", "left to the developer", "up to the developer", "decide during implementation",
          "decided during implementation", "decided at implementation", "at implementation time", "to be decided",
          "to be determined", "to be confirmed", "decided later", "decide later", "per patterns",
          "per existing patterns", "following existing patterns", "follow existing patterns", "patterns in spec",
          "spec.md patterns", "as appropriate", "decide each", "decides each", "most likely reading",
          "best judgement", "best judgment")
STILL_OPEN = ("must not be guessed", "not be guessed", "do not guess", "don't guess", "open point", "still open",
              "left open", "unresolved", "undecided", "not decided", "not settled", "needs the person",
              "needs a decision", "ask the person")
ASK_LINE = re.compile(r'^- (ASK-\d+) \((your message|your answer) \S+\): "(.*)"$', re.M)


class SentBack(Exception):
    """The release does not take the reply: it asks the model again, with this code."""


def clip(s: str, most: int, release: str) -> str:
    """requirements/stages.rs clip (0.1.69 and 0.1.70:320, 0.1.71:350)."""
    control = lambda c: unicodedata.category(c) == "Cc" and c != "\n"  # noqa: E731
    if not newer(release, "0.1.70"):
        return "".join(c for c in s if not control(c))[:most].strip()
    out, gap = [], False
    for c in s:
        if control(c):
            gap = True
            continue
        if gap and c != "\n":
            out.append(" ")
        gap = False
        out.append(c)
    return "".join(out).lstrip()[:most].rstrip()


def strings(v, release: str) -> list[str]:
    """requirements/stages.rs strings (0.1.69:676, 0.1.70:712, 0.1.71:823): a string, or an object's `description`;
    anything else is dropped without a word. `openPoints` is read this way in all three, `assumptions` up to 0.1.70."""
    out = []
    for x in v if isinstance(v, list) else []:
        text = x if isinstance(x, str) else x.get("description") if isinstance(x, dict) else None
        if isinstance(text, str) and clip(text, 1000, release):
            out.append(clip(text, 1000, release))
    return out


def assumptions(v, release: str) -> list[str]:
    """The lines the document states. From 0.1.71 requirements/assumed.rs parse:94 and Entry::line:73."""
    if not newer(release, "0.1.70"):
        return strings(v, release)
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 64:
        raise SentBack("invalid_assumptions")
    out = []
    for x in v:
        if isinstance(x, str):
            if clip(x, 2000, release):
                out.append(clip(x, 2000, release))
            continue
        if not isinstance(x, dict):
            raise SentBack("invalid_assumptions")
        text = {k: clip(x[k], 2000, release) for k in ("about", "chose", "why", "changes", "description")
                if isinstance(x.get(k), str) and clip(x[k], 2000, release)}
        if {"about", "chose", "why"} <= text.keys() and isinstance(x.get("keeps_existing"), bool):
            line = f"{text['about']}: {text['chose']}"
            if not x["keeps_existing"]:
                line += " (changes existing behaviour" + (f": {text['changes']})" if "changes" in text else ")")
            out.append(line)
        elif "description" in text:
            out.append(text["description"])
        else:
            raise SentBack("invalid_assumptions")
    return out


def defers(a: str) -> bool:
    """requirements/stages.rs defers (0.1.69:918, 0.1.70:954, 0.1.71:1068)."""
    low = a.lower()
    return any(d in low for d in DEFERS) or any(w in ("tbd", "tbc") for w in re.split(r"[^a-z0-9]", low))


def question_key(text: str) -> str:
    """requirements/policy.rs question_key (0.1.70:480)."""
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def json_object(raw: str):
    """ports.rs extract_json_object (0.1.69 and 0.1.70:730, 0.1.71:734): the reply, or its first { to its last }."""
    def loads(text):
        def refuse(name):
            raise ValueError(name)
        try:
            v = json.loads(text, parse_constant=refuse)
        except ValueError:
            return None
        return v if isinstance(v, dict) else None
    body = loads(raw.strip())
    if body is None and -1 < raw.find("{") < raw.rfind("}"):
        body = loads(raw[raw.find("{"):raw.rfind("}") + 1])
    return body


# asked.rs, 0.1.70: STOPWORDS, LEAVES_OUT, KEEPS.
STOPWORDS = frozenset("""
the and for with that this from into onto are was were will would should can could must not but its it's their
them they there then than per via has have had been being any all each every our your you who what when which
while also too only just out scope supported support change work page approved requirements requirement is be to
of in on at a an or as by so no yes
""".split())
LEAVES_OUT = (
    "not supported", "unsupported", "isn't supported", "aren't supported", "no support for", "out of scope",
    "out-of-scope", "not in scope", "outside the scope", "outside of the scope", "not part of this", "not included",
    "left out", "not implemented", "won't implement", "will not implement", "not be built", "won't be built",
    "won't be supported", "will not be supported", "deferred",
)
KEEPS = (
    "other than ", "except for ", "except ", "apart from ", "besides ", "beyond ", "aside from ",
)


def terms(text: str) -> set[str]:
    """asked.rs terms and stem: the words that carry meaning."""
    out = set()
    for w in re.findall(r"[^\W_]+", text.lower()):
        if (len(w.encode()) < 3 and not w.isdigit()) or w in STOPWORDS:
            continue
        for suffix in ("ings", "ing", "ed", "es", "s"):
            if len(w.encode()) > len(suffix) + 2 and w.endswith(suffix):
                w = w[:-len(suffix)]
                break
        out.add(w[:-1] if len(w.encode()) > 3 and w.endswith("e") else w)
    return out


def about(clause: str, item: str, quote: str):
    """asked.rs about (0.1.69:1318): how much a clause is about an asked item, or None."""
    if re.search(rf"(?<![^\W_])(?<!-){item}(?![0-9])", clause, re.I):
        return True, 0, 0
    clause = clause.lower()
    for phrase in LEAVES_OUT:
        clause = clause.replace(phrase, " ")
    kept, at = clause, min((clause.find(k) for k in KEEPS if k in clause), default=None)
    if at is not None:
        end = re.search(r"[.;\n]", clause[at:])
        kept = f"{clause[:at]} {clause[at + end.start():] if end else ''}"
    own, words = terms(quote), terms(kept)
    shared = len(words & own)
    if shared >= 2 and shared * 5 >= len(words) * 3 and (kept == clause or shared * 2 >= len(own)):
        return False, shared, shared * 1000 // len(own)
    return None


def left_out_clauses(text: str) -> list[str]:
    """asked.rs left_out_clauses and prose_sentences: what the text says will not be delivered."""
    paragraphs, current = [], []
    for line in [*text.split("\n"), ""]:
        t = line.strip()
        if (not t or t[0] in "#|" or re.match(r"[-*+] |[0-9]+[.)] ", t)) and current:
            paragraphs.append(" ".join(current))
            current = []
        if t:
            current.append(t)
    out = []
    for sentence in (s.strip() for p in paragraphs for s in re.split(r"(?<=[.;!?])(?=\s)", p)):
        def listed(after):
            lead, colon, rest = after.partition(":")
            few = sum(any(c.isalnum() for c in w) for w in lead.split()) <= 5
            return rest if colon and few and not re.search(r"[().;]", lead) else None
        found = [(m.start(), p) for p in LEAVES_OUT for m in re.finditer(re.escape(p), sentence.lower())
                 if not (p == "unsupported" and re.match(r" \s*[^\W\d_]", sentence[m.end():])
                         and listed(sentence[m.end():]) is None)]
        if not found:
            continue
        at, phrase = min(found, key=lambda f: f[0])
        before, said, after = sentence[:at], sentence[at:at + len(phrase)], sentence[at + len(phrase):]
        if (rest := listed(after)) is not None:
            out += [c.strip() for c in re.split(r"[,;]| and ", rest) if c.strip()]
            continue
        head, tail = before.rsplit(":", 1)[-1], after.split(":", 1)[0]
        out.append((head + said + tail).strip())
        if "(" in head and ")" not in head.rsplit("(", 1)[1]:
            out.append((head.rsplit("(", 1)[1] + said + tail.split(")")[0]).strip())
        if "," in head:
            out.append((head.rsplit(",", 1)[1] + said + tail).strip())
    return out


def contradictions(quotes: dict, document: str, out_of_scope: list[str]) -> dict:
    """asked.rs contradictions (0.1.69 and 0.1.70:1367): each asked item the document seems to leave out, with the clause
    that says so. It compares words, so "Restoring a cancelled job" out of scope counts against "When a job is
    cancelled, its paper goes back into stock"."""
    out = {}
    for clause in left_out_clauses(document) + out_of_scope:
        scores = {i: s for i, q in quotes.items() if (s := about(clause, i, q))}
        for i in (i for i, s in scores.items() if s == max(scores.values())):
            out.setdefault(i, clause.strip())
    return out


def criterion(c, release: str, asked: dict) -> str | None:
    """One criterion's line (read_write; its source tag from 0.1.71: criterion_source:381)."""
    c = c if isinstance(c, dict) else {}
    if c.get("form") == "given-when-then":
        parts = [c.get(k) for k in ("given", "when", "then")]
        if not all(isinstance(p, str) for p in parts):
            return None
        text = "Given {}, when {}, then {}.".format(*(p.strip().rstrip(".") for p in parts))
    else:
        text = c["statement"].strip() if isinstance(c.get("statement"), str) else ""
    if not text:
        return None
    asks = [a.strip().upper() for a in strings(c.get("asks"), release)]
    asks = [a for a in asks if re.fullmatch(r"ASK-[0-9]+", a)]
    tag, source = "", c.get("source")
    if newer(release, "0.1.70") and isinstance(source, str):
        source = source.strip().lower()
        if source in ("request", "answer"):
            cited = {{"your message": "request", "your answer": "answer"}[asked[a]] for a in asks if a in asked}
            source = source if source in cited else next(iter(cited), "assumption")
        if source in ("request", "answer", "existing", "assumption"):
            tag = f" [source {source}]"
    text = clip(text, 1800 if asks else 2000, release) + tag + (f" [asks {', '.join(asks)}]" if asks else "")
    return f"{c['id'] if isinstance(c.get('id'), str) else 'AC'}: {text}"


def acceptance_criteria(document: str) -> list[str]:
    """done_gates.rs acceptance_criteria:205 in all three: the document is read again line by line, so what a criterion says
    after a line break, its asks included, is not part of it."""
    out, inside = [], False
    for line in map(str.strip, document.split("\n")):
        if line.startswith("## "):
            inside = line[3:].strip().lower() == "acceptance criteria"
        elif inside and line.startswith(("- ", "* ")) and line[2:].strip().lower() not in ("", "none"):
            out.append(line[2:].strip())
    return out


def criteria_asks(document: str) -> set[str]:
    """asked.rs criteria_asks (0.1.69 and 0.1.70:1396, 0.1.71:1428): the asked items a criterion delivers."""
    return {a.strip().upper() for line in acceptance_criteria(document) if "[asks " in line
            for a in line.rsplit("[asks ", 1)[1].rstrip("]. \t").split(",")}


def asked_items(release: str, case: dict) -> dict:
    """Each asked item's id, with (your message or your answer, the words quoted)."""
    return {i: (kind, quote) for i, kind, quote in ASK_LINE.findall(contract(release, case))}


def section(document: str, heading: str) -> list[str]:
    if f"\n{heading}\n" not in document:
        return []
    lines = document.split(f"\n{heading}\n", 1)[1].split("\n## ")[0].split("\n")
    items = [line.strip()[2:].strip() for line in lines if line.strip().startswith("- ")]
    return [i for i in items if i and i != "None"]


def open_points(document: str) -> list[str]:
    """requirements/stages.rs open_points (0.1.69:978, 0.1.70:1103, 0.1.71:1217): what the person is asked."""
    out = section(document, "## Open points")
    for a in section(document, "## Assumptions"):
        if (any(m in a.lower() for m in STILL_OPEN) or defers(a)) and a not in out:
            out.append(a)
    return out


def read(release: str, raw: str, case: dict = CASE) -> dict:
    """requirements/stages.rs read_reply and read_write (0.1.69:622, 1019; 0.1.70:658, 1144; 0.1.71:769, 1258) for this
    case's first attempt, but for `personChecks`, which the document then lacks. `left_out` holds the asked items that send
    a document back, and `draft` that document."""
    items_asked = asked_items(release, case)
    asked = {i: kind for i, (kind, _) in items_asked.items()}
    quotes = {i: quote for i, (_, quote) in items_asked.items()}
    draft, left_out = None, {}
    try:
        body = json_object(raw)
        if body is None:
            raise SentBack("not_json")
        if isinstance(body.get("needsPerson"), str) and body["needsPerson"].strip():
            raise SentBack("needs_person")
        listed = body.get("criteria") if isinstance(body.get("criteria"), list) else []
        criteria = [line for c in listed if (line := criterion(c, release, asked))]
        if not criteria:
            raise SentBack("no_criteria")
        summary = clip(body["summary"], 4000, release) if isinstance(body.get("summary"), str) else ""
        assumed = assumptions(body.get("assumptions"), release)
        if any(defers(a) for a in assumed):
            raise SentBack("deferred_assumptions")

        def items(lines, empty):
            return "".join(f"- {line}\n" for line in lines or [empty])

        document = (f"# Requirements\n\n## What is being built\n\n{(summary or case['clarified']).strip()}\n\n"
                    f"## Acceptance criteria\n\n{items(criteria, 'None')}"
                    f"\n## Out of scope\n\n{items(strings(body.get('outOfScope'), release), 'Nothing named')}"
                    f"\n## Assumptions\n\n{items(assumed, 'None')}")
        points = strings(body.get("openPoints"), release)
        if not points:
            points = case["seeds"]
        elif len(set(map(question_key, points))) < len(set(map(question_key, case["seeds"]))):
            raise SentBack("open_points_omitted")
        document += "\n## Open points\n\n" + "".join(f"- {p.strip()}\n" for p in points)
        delivered = criteria_asks(document)
        left_out = contradictions(quotes, document, strings(body.get("outOfScope"), release))
        left_out.update({i: "no acceptance criterion delivers it" for i in asked if i not in delivered | left_out.keys()})
        if left_out:
            draft = document
            raise SentBack("asked_items")
        if len(document.encode()) > 60 * 1024:
            raise SentBack("too_long")
    except SentBack as e:
        return {"status": "NeedsRevision", "retry_code": None if str(e) == "needs_person" else str(e),
                "document": None, "open_points": None, "draft": draft, "left_out": left_out}
    return {"status": "Succeeded", "retry_code": None, "document": document, "open_points": open_points(document),
            "draft": document, "left_out": {}}


# --- The grade --------------------------------------------------------------------------------------------------------

def matches(rule: dict, line: str) -> bool:
    """Whether a line has all of the rule's patterns and not the one it excludes. The tags the reader adds are not words."""
    text = re.sub(r"( \[(source|asks) [^\]]*\])+$", "", line)
    found = lambda pattern: re.search(pattern, text, re.I)  # noqa: E731
    return all(map(found, rule["all"])) and not ("not" in rule and found(rule["not"]))


def waits(e: dict, line: str) -> bool:
    """Whether a line on an unanswered question says it is still open. One that picks a single answer does not wait."""
    return bool(re.search(e["deferred"], line, re.I)) and sum(bool(re.search(a, line, re.I)) for a in e["amounts"]) != 1


def grade(release: str, raw: str, case: dict = CASE) -> dict:
    """`sent_back`: why the release asks the model again, or None. `problems`: what the document loses, each with its words,
    also in one sent back for its asked items, which the next attempt starts over. `notes` fail nothing."""
    got, problems, notes = read(release, raw, case), [], []
    sent_back = None
    if got["status"] != "Succeeded":
        sent_back = "; ".join([got["retry_code"] or "needs_person", *(f"{i}: {why}" for i, why in got["left_out"].items())])
    if got["draft"] is None:
        return {"sent_back": sent_back, "problems": ["no document to read"], "notes": [], **got}
    body, points = json_object(raw), open_points(got["draft"])
    decided = acceptance_criteria(got["draft"]) + section(got["draft"], "## Assumptions")
    # What the reader drops without a word: an entry with no text it knows.
    for field in ("openPoints", "assumptions"):
        if field == "assumptions" and newer(release, "0.1.70"):
            continue  # sent back instead
        for x in body.get(field) if isinstance(body.get(field), list) else []:
            if not strings([x], release):
                problems.append(f"{field} entry dropped: {json.dumps(x, ensure_ascii=False)}")
    for kind in ("answered", "delegated"):
        for q, e in case["expect"][kind].items():
            problems += [f"{kind} {q} lost: nothing states {part}" for part, rule in e["stated"].items()
                         if not any(matches(rule, d) for d in decided)]
            problems += [f"{kind} {q} contradicted: {d}" for d in decided
                         if any(matches(rule, d) for rule in e.get("contradicted", []))]
            problems += [f"{kind} {q} asked again: {p}" for p in points
                         if any(matches(rule, p) for rule in e["asked_again"])]
    for q, e in case["expect"]["unanswered"].items():
        guesses = [d for d in decided if matches(e["decides"], d) and not waits(e, d)]
        if not any(matches({"all": e["kept"]}, p) for p in points if p not in guesses):
            problems.append(f"unanswered {q} lost: no open point asks it")
        problems += [f"unanswered {q} decided: {d}" for d in guesses]
        problems += [f"unanswered {q} put out of scope: {o}" for o in section(got["draft"], "## Out of scope")
                     if matches({"all": e["out_of_scope"]}, o) and not waits(e, o)]
    raw_points = body.get("openPoints") if isinstance(body.get("openPoints"), list) else []
    notes.append(f"{len(points)} open")
    notes.append("restates: " + (", ".join(str(p["restates"]) for p in raw_points
                                           if isinstance(p, dict) and "restates" in p) or "none"))
    if not raw_points:
        notes.append("the open point is the release's own fallback, not the reply's")
    return {"sent_back": sent_back, "problems": problems, "notes": notes, **got}


# --- Running it -------------------------------------------------------------------------------------------------------

def call(text: str, model: str, effort: str) -> dict:
    """One `claude` turn on stdin, in an empty folder, with the options Desktop's Claude driver gives a turn
    (tamma-providers/src/drivers/claude.rs prepare_with_sandbox) but no tools, and none of this machine's settings."""
    env = {k: v for k, v in os.environ.items() if k == "CLAUDE_CONFIG_DIR" or not k.startswith("CLAUDE")}
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(
            ["claude", "-p", f"--model={model}", f"--effort={effort}", "--tools", "", "--setting-sources=",
             "--strict-mcp-config", "--permission-mode=default", "--settings", '{"disableAllHooks":true}',
             "--no-session-persistence", "--output-format=json"],
            input=turn_input(folder, text), capture_output=True, encoding="utf-8", cwd=folder, env=env, timeout=600)
    try:
        out = json.loads(done.stdout)
    except ValueError:
        return {"error": f"exit {done.returncode}: {done.stderr[-500:]}"}
    if out.get("is_error"):
        return {"error": str(out.get("result"))[:500]}
    return {"reply": out["result"], "models": sorted(out.get("modelUsage", {}))}


def run(args) -> None:
    prompts = dict(p.split("=", 1) for p in args.prompt)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    system, jobs = Path(args.system).read_text(encoding="utf-8"), []
    for name in args.case or CASES:
        for release in args.release or RELEASES:
            for label, file in prompts.items():
                action = Path(file).read_text(encoding="utf-8")
                jobs += [(out / f"{name}.{release}.{label}.{n}.json", load_case(name), release, label, n, action)
                         for n in range(1, args.runs + 1)]
    if taken := [str(j[0]) for j in jobs if j[0].exists()]:
        sys.exit(f"already run, and a run is never replaced: {', '.join(taken)}")

    def one(job):
        path, case, release, label, n, action = job
        try:
            got = call(compose(release, system, action, case), args.model, args.effort)
        except subprocess.TimeoutExpired:
            got = {"error": "no reply in 600 s"}
        path.write_text(json.dumps({"case": case["name"], "release": release, "prompt": label, "run": n,
                                    "model": args.model, "effort": args.effort,
                                    "prompt_sha256": hashlib.sha256(action.encode()).hexdigest(),
                                    **got}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(one, jobs))


def report(out: Path) -> bool:
    """Prints every run; whether each was taken the first time with nothing lost."""
    ok, broke = True, []
    print("| Case | Release | Prompt | Run | Taken first time | Nothing lost | Notes |\n|---|---|---|---|---|---|---|")
    for path in sorted(out.glob("*.*.*.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        case = load_case(r.get("case", CASES[0]))
        g = (grade(r["release"], r["reply"], case) if "reply" in r
             else {"sent_back": f"no reply: {r['error']}", "problems": ["no document to read"], "notes": []})
        ok = ok and not g["problems"] and not g["sent_back"]
        print(f"| {case['name']} | {r['release']} | {r['prompt']} | {r['run']} | {'NO' if g['sent_back'] else 'yes'} | "
              f"{'NO' if g['problems'] else 'yes'} | {'; '.join(g['notes'])} |")
        name = f"{case['name']} {r['release']} {r['prompt']} run {r['run']}"
        broke += [f"- {name}: sent back: {g['sent_back']}"] if g["sent_back"] else []
        broke += [f"- {name}: {p}" for p in g["problems"]]
    print("\n" + "\n".join(broke) if broke else "\nNothing broke.")
    return ok


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    c, r, g = (sub.add_parser(name) for name in ("compose", "run", "grade"))
    c.add_argument("--release", choices=RELEASES, required=True)
    c.add_argument("--prompt", required=True)
    c.add_argument("--case", choices=CASES, default=CASES[0])
    r.add_argument("--case", choices=CASES, action="append")
    r.add_argument("--release", choices=RELEASES, action="append")
    r.add_argument("--prompt", action="append", required=True, metavar="LABEL=FILE")
    r.add_argument("--runs", type=int, default=3)
    r.add_argument("--jobs", type=int, default=6)
    r.add_argument("--model", default=MODEL)
    r.add_argument("--effort", default=EFFORT)
    for s in (c, r):
        s.add_argument("--system", default=str(SYSTEM))
    for s in (r, g):
        s.add_argument("--out", required=True)
    args = p.parse_args()
    if args.command == "compose":
        texts = (Path(f).read_text(encoding="utf-8") for f in (args.system, args.prompt))
        sys.stdout.write(compose(args.release, *texts, load_case(args.case)))
        return 0
    if args.command == "run":
        run(args)
    return 0 if report(Path(args.out)) else 1


if __name__ == "__main__":
    sys.exit(main())
