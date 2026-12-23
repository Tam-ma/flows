"""Where the routes of a catalog spec can take a run: one walker for every check that asks which ways a run goes.

A stage's outcome takes the run to another stage, or ends it in one of two ways:
  - OK: it ends well. That is a route past the last stage that does work (only undo and finally stages after it),
    or an end that names a complete outcome (`completed`, or one the spec's `outcomes` declares complete), as
    tamma's IsCompleteOutcome reads it (tools/routes.py _complete_outcome).
  - STOP: it does not end well. That is a halt or an escalation (a person takes it over), an end with any other
    outcome, or a goto to an undo stage (only_on_fail), which undoes the run.
Every else and every choice of an ask counts, whoever picks it. A retry, and an ask with no choices (the
engine's default choices offer retry), runs the stage again. A goto by a loop with no else, once the loop has run
out, takes the stage's failed route (on failed itself, or with no failed route, the run stops), as tamma's EdgesOf.

Two ways to read a stage's outcomes:
  - "success": the ways on after the stage succeeds. That is each route key that is no failure (FAILURES) and the
    stage's own success keys: a plain stage's pass (by default the next stage), or its declared results (a result
    with no route goes on to the next stage); a gate's choices, or a plain gate's pass; a sub-flow's completed
    (unrouted, the run escalates: tamma's AfterChildren) and the child outcomes it routes.
  - "all": every way on. That is every route key the stage has, its success keys, and an old-style on_fail or
    on_revise_stage. A failure the stage does not route retries and escalates (the engine's default), which adds
    no way on.
A stage with `when` may be skipped: both modes add a way on to the next stage (WHEN), as tamma's StageGraph._skips.
"""
from __future__ import annotations

import routes

OK, STOP = "ok", "stop"
# The route keys a step takes when it did not succeed: it failed or was stopped, its approval no longer matches
# (hash_changed), it waits for one (needs_approval), or a child ran too deep; a sub-flow's escalated and halted.
FAILURES = frozenset({"failed", "blocked", "denied", "timed_out", routes.HASH_CHANGED, routes.DEPTH_LIMIT,
                      routes.NEEDS_APPROVAL, "escalated", "halted"})
MAX_ROUTES = 1000  # route nodes read for one route; routes.py allows far fewer
WHEN = "when"  # the way on of a stage whose `when` does not hold: the next stage
COMPLETED = routes.COMPLETED  # a sub-flow's way on when its child finished


class Walk:
    def __init__(self, stages: list[dict], outcomes=None, not_well=frozenset(), marks=None):
        """not_well: outcomes that end the run but not well, though the spec declares them complete (a declined
        approval ends a run as complete, and nothing was done). marks: {outcome: a label}: an end with that outcome
        is the label instead of OK or STOP, so a walk can ask for it as a goal."""
        self.stages = [s for s in stages if isinstance(s, dict)]
        self.not_well = frozenset(not_well)
        self.marks = dict(marks or {})
        self.ids = [s.get("stage_id") if isinstance(s.get("stage_id"), str) else None for s in self.stages]
        self.spec = {"outcomes": outcomes if isinstance(outcomes, dict) else {}}

    def undo(self, n: int) -> bool:
        return self.stages[n].get("only_on_fail") is True

    def first(self) -> int | None:
        """The stage a run starts at: the first that is no undo stage."""
        return next((n for n in range(len(self.stages)) if not self.undo(n)), None)

    def _next(self, k: int):
        n = next((n for n in range(k + 1, len(self.stages)) if not self.undo(n)
                  and self.stages[n].get("finally") is not True), None)
        return OK if n is None else n

    def when(self, n: int) -> bool:
        return self.stages[n].get("when") is not None

    def failed_raw(self, k: int):
        """Stage k's failed route as written (routes.failed, or an old-style on_fail), or None."""
        st = self.stages[k]
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        if "failed" in rs:
            return rs["failed"]
        v = st.get("on_fail")
        return ({"goto": v.get("goto")} if isinstance(v, dict) else {"goto": v}) if v is not None else None

    def targets(self, k: int, raw, key=None, choices: bool = True) -> set:
        """Where stage k's route `raw`, taken by route key `key`, can take the run: stage indices, OK, STOP or a
        mark. Without `choices`, an ask's choices are left out: only the ways the run takes by itself."""
        try:
            todo = [(routes.parse(raw), key)]
        except (ValueError, TypeError, RecursionError):
            return set()
        out, seen = set(), 0
        while todo and seen < MAX_ROUTES:
            (r, key), seen = todo.pop(), seen + 1
            if r.kind == "next":
                out.add(self._next(k))
            elif r.kind == "goto":
                if r.target in self.ids:
                    n = self.ids.index(r.target)
                    out.add(STOP if self.undo(n) else n)
                if r.other is not None:
                    todo.append((r.other, key))
                elif r.loop is not None:
                    # The loop ran out with no else: the stage's failed route, or on failed itself the run stops.
                    failed = self.failed_raw(k) if key not in ("failed", None) else None
                    try:
                        todo.append((routes.parse(failed), "failed") if failed is not None else (routes.Route("halt"), key))
                    except (ValueError, TypeError, RecursionError):
                        out.add(STOP)
            elif r.kind == "end":
                if r.target in self.marks:
                    out.add(self.marks[r.target])
                else:
                    out.add(OK if routes._complete_outcome(self.spec, r.target) and r.target not in self.not_well else STOP)
            elif r.kind in ("halt", "escalate"):
                out.add(STOP)
            elif r.kind == "retry":
                out.add(k)
            elif r.kind == "ask":
                if r.choices and choices:
                    todo += [(c, key) for c in r.choices.values()]
                elif not r.choices:
                    out.add(k)
        return out

    def success_keys(self, k: int) -> list[str]:
        """The keys stage k takes when it succeeds, before its routes: see the module's notes."""
        st = self.stages[k]
        if st.get("sub_flow") is not None:
            return [COMPLETED]
        if st.get("kind") == "gate" and isinstance(st.get("choices"), dict):
            return [c for c in st["choices"] if isinstance(c, str)]
        results = [x for x in st.get("result") or [] if isinstance(x, str)] if isinstance(st.get("result"), list) else []
        return results or ["pass"]

    def raws(self, k: int, mode: str = "success") -> list[tuple[str, object]]:
        """Stage k's (route key, route) pairs in `mode` ("success" or "all")."""
        st = self.stages[k]
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        keys = set(self.success_keys(k))
        keys |= {key for key in rs if isinstance(key, str) and (mode == "all" or key not in FAILURES)}
        # An unrouted child that finished escalates (tamma's AfterChildren); any other unrouted key goes on.
        unrouted = "escalate" if st.get("sub_flow") is not None else "next"
        out = [(key, rs.get(key, unrouted if key == COMPLETED else "next")) for key in sorted(keys)]
        if self.when(k):
            out.append((WHEN, "next"))
        if mode == "all":
            for old, key in (("on_fail", "failed"), ("on_revise_stage", "revise")):
                v = st.get(old)
                if key not in rs and v is not None:
                    out.append((key, {"goto": v.get("goto")} if isinstance(v, dict) else {"goto": v}))
        return out

    def after(self, k: int, mode: str = "success", only=None) -> set:
        """Where stage k's routes in `mode` can take the run; with `only`, just the route keys in it."""
        out = set()
        for key, raw in self.raws(k, mode):
            if only is None or key in only:
                out |= self.targets(k, raw, key)
        return out

    def main(self) -> set:
        """The stages a run reaches by success ways alone and no ask's choice: the run's own way."""
        start = self.first()
        seen, todo = ({start}, [start]) if start is not None else (set(), [])
        while todo:
            n = todo.pop()
            for key, raw in self.raws(n):
                for t in self.targets(n, raw, key, choices=False):
                    if isinstance(t, int) and t not in seen:
                        seen.add(t)
                        todo.append(t)
        return seen

    def reaches(self, starts, goal, mode: str = "success", covered: dict | None = None) -> bool:
        """A way from `starts` (stage indices, OK or STOP) to `goal` (a stage index, OK or STOP) that passes no
        covered stage. covered maps a stage index to the route keys that leave it uncovered (None: none do): a
        gate's way on when it is not approved, such as revise or denied, has not passed the gate. A stage with
        `when` never covers: the run may skip it (WHEN)."""
        return self.way(starts, goal, mode, covered) is not None

    def way(self, starts, goal, mode: str = "success", covered: dict | None = None) -> list[tuple[int, str]] | None:
        """The shortest such way, as (stage index, the route key it leaves by) steps; None when there is none."""
        covered = covered or {}
        prev, todo = {n: None for n in starts}, list(starts)
        while todo:
            n = todo.pop(0)
            if n == goal:
                steps = []
                while prev[n] is not None:
                    n, key = prev[n]
                    steps.append((n, key))
                return steps[::-1]
            if not isinstance(n, int):
                continue
            leaves = None if n not in covered else set(covered[n] or ()) | ({WHEN} if self.when(n) else set())
            for key, raw in self.raws(n, "all" if n in covered else mode):
                if leaves is not None and key not in leaves:
                    continue
                for t in self.targets(n, raw, key):
                    if t not in prev:
                        prev[t] = (n, key)
                        todo.append(t)
        return None
