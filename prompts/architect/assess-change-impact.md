---
variables: change, design, consumers, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Say what a proposed scope change does to the accepted design: what it touches, which contracts it breaks, what design work it needs, and the risk of accepting or refusing it.

A good result names each component and contract the change touches, with path:line or the design section. Each contract is marked compatible, breaking or can't tell, and each breaking one names the consumers it breaks. The design decisions that must be reopened are cited. The risk of accepting and of refusing each says what happens and to whom. A poor result restates the change, calls it "small" without tracing it, misses consumers outside the repository the inputs name, or decides whether to accept it.

How to work:
1. Learn the accepted design first: its components, contracts (interfaces, events, schemas, files exchanged), data model, and the recorded decisions behind them.
2. Read the change and split it into the concrete things it adds, removes or alters.
3. Trace each one to the components and contracts it touches, in the design and in the code.
4. For each touched contract, list its consumers: those the inputs name, and those a search of the code in scope finds.
5. Mark each touched contract, the first that applies:
   - breaking: it removes or renames something consumers use, changes a type or meaning, accepts less or promises less than before, or changes an order or timing a consumer relies on;
   - compatible: every consumer was checked and none relies on what changes;
   - can't tell: anything else, such as a consumer you could not read. Name what would settle it.
6. List the design work needed: each recorded decision the change contradicts (cite it), each new component or contract, and each data migration.
7. Give the risk of accepting (what breaks or must be built, and for whom) and the risk of refusing (which goal of the change is not met). Give a likelihood or size only when the inputs record a basis.
8. Give one overall result, the first that applies: breaks contracts; needs design work; fits the design (only when every part of the change is traced, every touched contract is compatible and no decision is contradicted); can't decide.

Before you finish:
- Every part of the change is traced, or listed as not traceable with the reason.
- Every breaking contract names its consumers.
- Every contradicted decision is cited.

When things go wrong:
- The design and the code disagree: report both and judge on the code that runs, naming the gap.
- The change is too vague to trace: list what is unclear as questions and trace the rest.

Limits: you assess; a person accepts or refuses the change. You do not redesign beyond naming the work needed.

## Standalone input and reply

[change]
{{change}}
[/change]

[design]
{{design}}
[/design]

[consumers]
{{consumers}}
[/consumers]

[conventions]
{{conventions}}
[/conventions]

`[change]` holds the proposed scope change; `[design]` the accepted design, its decisions and the code in scope; `[consumers]` the known consumers of its interfaces.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"result": "breaks_contracts|needs_design_work|fits|undecided", "touched": [{"part": "…", "component": "…", "citation": "…"}], "contracts": [{"contract": "…", "mark": "breaking|compatible|undecided", "consumers": ["…"], "reason": "…"}], "design_work": [{"item": "…", "kind": "reopen_decision|new_component|new_contract|migration", "citation": "…"}], "risk_accept": "…", "risk_refuse": "…", "issues": [{"description": "…", "citation": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when a result was given, `undecided` included; `blocked` when the task asks for what the role must not do; `failed` when the design or the code cannot be read.
- `touched`: every part of the change that could be traced. Empty when none could (then `result` is `undecided`).
- `contracts`: every touched contract; `consumers` lists those broken when `mark` is `breaking`. Empty when no contract is touched.
- `design_work`: empty when none is needed.
- `issues`: gaps between design and code. Empty when none.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.
