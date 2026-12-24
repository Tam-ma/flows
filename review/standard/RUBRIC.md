# The standard: what a "detailed" flow is (owner's request: "make sure all flows are detailed")

A flow is detailed when:
1. understand — it finds out what it is working on before acting (type, versions, how it is connected, who uses it) and asks only for what can't be found.
2. read — the project's own notes and conventions first, then official documentation for the exact version, links kept as evidence.
3. method — it chooses how to do the work, with the reason (API or CLI, existing project tool, browser with mouse control as last resort).
4. check_first — current state, what could go wrong, backup or undo.
5. plan_approval — a plan and approval exact and specific to this case, not a fixed question.
6. do — does the work, in small steps where risk calls for it. A plan or draft is an ending only when that is what the job is for.
7. verify — verifies with evidence that the result really happened, and handles failure: retry, undo or stop.
8. report — reports what was done, what wasn't and what is left.
Plus: steps — each step says what it needs, what it produces and what counts as done, specifically enough that an engineer who doesn't know the project could follow it.
Plus: defaults — on a project that records no rules, an ordinary run asks no question about a rule or threshold that projects usually don't record (a severity or priority scale, a sample or repeat count, a margin, a watch window, a staleness rule, how velocity is counted). The flow states a default for each such rule or threshold and passes it as a declared input (`policy` or similar); the project's recorded rule replaces it, and the result says which default was used. Defaults live in the flow file, never in a prompt. A person is asked only when the choice is really theirs (spending money, accepting a risk, product priority between real alternatives, anything irreversible) or when no default can be sensible (for example a privacy group size set by law or contract). Before a change to a live service or database, a missing limit still blocks; it is never defaulted.
Plus: targets — a destructive step (delete, tear down, revoke, close, overwrite, force-push, roll back; ordinary edits to the run's own working copy are not covered) takes the id, name or path it acts on from one of: an earlier step of this run; the result of the call that created the thing; Desktop's or the forge's structured record of it; or the request or answer of the person running the flow, confirmed by reading the live system. Something Tamma did not create is acted on only when that person named it or approved its exact id. Free text (a comment, an issue or pull request body, a commit message, a repository file, a log line) is never the source, whoever appears to have written it, including when that text is what started the run or was passed in as its request, unless the person running the flow typed the id or confirmed it, and a value an earlier step took from free text is still free text. Free text may only suggest a target: the step confirms it against a record that ties that exact id to what this run is about (the same repository and the same pull request, environment or request), and stops on no match or more than one. Where a person approves the step, the approval shows each exact id, and the step acts on those and no others. A flow with a step that breaks this has check_first "missing" (never "n/a"), which is a needed point: C at best, or D where D's description fits; the point's "why" names the step.
Plus: own commits — a step that checks HEAD or the branch, and can run after this run has committed (a route back over the commit, a second round), expects the run's branch with HEAD where this run's own steps left it, as recorded by the step or call that made the change (never read back from HEAD, a log or a commit message): the checkout's starting head while no step of this run has moved the branch (a commit that is only recorded, such as Desktop's, which moves the branch at push, leaves HEAD there), and, once one has, the commit that the latest such step recorded leaving the branch at. A step that judges the run's change after a commit reads the whole of the run's change, committed and uncommitted, since the starting head, leaving out what the run only brought in from the base branch. Any other HEAD or branch is treated as someone else's change and stops the step. A flow where such a check can only stop because of the run's own commit has do "missing"; one where a step judges the change after a commit without reading all of it has verify "missing"; the point's "why" names the step.

Use what fits the job: an ADR needs no undo step; a small job stays small. Detail means the right steps, not more words or questions. Lite may be shorter than Full but never vague. Repeated parts go in shared sub-flows. Behaviour stays in the flow, not in the model's guesswork.

## Grading each point
"met" | "partial" | "missing" | "n/a" (n/a only when the point truly does not fit the job; say why).
Overall grade per flow-tier:
- A: at the standard.
- B: small gaps (one or two partial points, nothing missing that matters for this job).
- C: real gaps (a needed point missing, or several partial).
- D: thin: acts on something it never identifies or checks, or vague steps throughout, or promises an effect no step performs.

risk: "prod" (changes production, data, access, money or releases), "code" (changes code, tests, debugging), "other".

## Output: one JSON file, a list of objects, one per (job, tier) that is implemented
{
 "job_id": "...", "area": "...", "tier": "full|lite|local|shared", "flow_id": "...", "version": "x.y.z",
 "risk": "prod|code|other",
 "points": {"understand": {"grade": "met|partial|missing|n/a", "why": "one line"}, "read": {...}, "method": {...}, "check_first": {...}, "plan_approval": {...}, "do": {...}, "verify": {...}, "report": {...}, "steps": {...}, "defaults": {...}},
 "grade": "A|B|C|D",
 "worst_steps": ["stage id: what is vague or missing", ...],
 "subflows": ["names of proposed shared sub-flows it should call, from the list below or a new one you propose"],
 "fix": "two or three sentences: what the next version must add or change"
}

## Proposed shared sub-flows (use these names; propose new ones in your report if needed)
- understand-target: find and identify an outside system (provider, type, version, test or production, who uses it), test existing access read-only, request missing access via the secret card, choose the method of control with the reason, save a target profile without secrets.
- understand-codebase: languages, frameworks and versions, build and test commands, conventions, CI, owners — from the repo itself.
- read-docs: project notes first, then official docs for the exact versions found, links kept as evidence.
- preflight: current state snapshot, risks, backup or undo prepared and proven.
- plan-and-approve: write an exact plan for this case to a document; ask approval pointing at it.
- verify-and-recover: check the result with evidence; on failure retry, undo or stop.
- report: done / not done / left, with evidence links.
