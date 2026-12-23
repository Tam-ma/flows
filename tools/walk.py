"""Where the routes of a catalog spec can take a run: one walker for every check that asks which ways a run goes.

A stage's outcome takes the run to another stage, or ends it in one of two ways:
  - OK: it ends well. That is a route past the last stage that does work (only undo and finally stages after it),
    or an end that names a complete outcome (`completed`, or one the spec's `outcomes` declares complete), as
    tamma's IsCompleteOutcome reads it (tools/routes.py _complete_outcome).
  - STOP: it does not end well. That is a halt or an escalation (a person takes it over), an end with any other
    outcome, or a goto to an undo stage (only_on_fail), which undoes the run.
Every else and every choice of an ask counts, whoever picks it. A retry, and an ask with no choices (the
engine's default choices offer retry), runs the stage again.

Two ways to read a stage's outcomes:
  - "success": the ways on after the stage succeeds. That is each route key that is no failure (FAILURES), each
    declared result (a result with no route goes on to the next stage), and pass (by default the next stage).
  - "all": every way on. That is every route key the stage has, its results, pass, and an old-style on_fail or
    on_revise_stage. A failure the stage does not route retries and escalates (the engine's default), which adds
    no way on.
"""
from __future__ import annotations

import routes

OK, STOP = "ok", "stop"
# The route keys a step takes when it did not succeed: it failed or was stopped, its approval no longer matches
# (hash_changed), it waits for one (needs_approval), or a child ran too deep; a sub-flow's escalated and halted.
FAILURES = frozenset({"failed", "blocked", "denied", "timed_out", routes.HASH_CHANGED, routes.DEPTH_LIMIT,
                      routes.NEEDS_APPROVAL, "escalated", "halted"})
MAX_ROUTES = 1000  # route nodes read for one route; routes.py allows far fewer


class Walk:
    def __init__(self, stages: list[dict], outcomes=None, not_well=frozenset()):
        """not_well: outcomes that end the run but not well, though the spec declares them complete (a declined
        approval ends a run as complete, and nothing was done)."""
        self.stages = [s for s in stages if isinstance(s, dict)]
        self.not_well = frozenset(not_well)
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

    def targets(self, k: int, raw) -> set:
        """Where stage k's route `raw` can take the run: stage indices, OK or STOP."""
        try:
            todo = [routes.parse(raw)]
        except (ValueError, TypeError, RecursionError):
            return set()
        out, seen = set(), 0
        while todo and seen < MAX_ROUTES:
            r, seen = todo.pop(), seen + 1
            if r.kind == "next":
                out.add(self._next(k))
            elif r.kind == "goto":
                if r.target in self.ids:
                    n = self.ids.index(r.target)
                    out.add(STOP if self.undo(n) else n)
                if r.other is not None:
                    todo.append(r.other)
            elif r.kind == "end":
                out.add(OK if routes._complete_outcome(self.spec, r.target) and r.target not in self.not_well else STOP)
            elif r.kind in ("halt", "escalate"):
                out.add(STOP)
            elif r.kind == "retry":
                out.add(k)
            elif r.kind == "ask":
                if r.choices:
                    todo += list(r.choices.values())
                else:
                    out.add(k)
        return out

    def raws(self, k: int, mode: str = "success") -> list[tuple[str, object]]:
        """Stage k's (route key, route) pairs in `mode` ("success" or "all")."""
        st = self.stages[k]
        rs = st.get("routes") if isinstance(st.get("routes"), dict) else {}
        results = [x for x in st.get("result") or [] if isinstance(x, str)] if isinstance(st.get("result"), list) else []
        keys = set(results) | ({"pass"} if not results else set())
        keys |= {key for key in rs if mode == "all" or key not in FAILURES}
        out = [(key, rs.get(key, "next")) for key in sorted(keys)]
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
                out |= self.targets(k, raw)
        return out

    def reaches(self, starts, goal, mode: str = "success", covered: dict | None = None) -> bool:
        """A way from `starts` (stage indices, OK or STOP) to `goal` (a stage index, OK or STOP) that passes no
        covered stage. covered maps a stage index to the route keys that leave it uncovered (None: none do): a
        gate's way on when it is not approved, such as revise or denied, has not passed the gate."""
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
            if not isinstance(n, int) or (n in covered and not covered[n]):
                continue
            for key, raw in self.raws(n, "all" if n in covered else mode):
                if n in covered and key not in covered[n]:
                    continue
                for t in self.targets(n, raw):
                    if t not in prev:
                        prev[t] = (n, key)
                        todo.append(t)
        return None
