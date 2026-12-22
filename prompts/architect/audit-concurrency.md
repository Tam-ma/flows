---
variables: scope, symptoms, runtime, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Map the shared state and the waiting in the code, find the races and stalls they allow, and choose how each one is made safe.

A good result lists each piece of shared state with who reads and writes it and under what guard, each lock with its acquisition order, each queue with its bound, each wait with its timeout, and each cancellation path with what it releases, all at path:line. Each hazard shows the interleaving that causes it, step by step. Each remedy names the primitive and the rule that keeps it safe. A poor result says "add a lock" everywhere, reasons from function names, calls code safe without reading every access, or picks timeouts and bounds from thin air.

How to work:
1. Learn the runtime first: the language and its concurrency model (threads, an event loop, processes, several instances of the service), what its memory model guarantees, and which primitives the project already uses.
2. Find every way code in scope runs at the same time as other code: threads and tasks started, handlers served in parallel, timers, background jobs, other instances writing the same store.
3. Find the shared state: mutable globals and singletons, caches, fields reachable from more than one of those, files, and rows or keys in a shared store. For each, list every read and write and the guard it holds.
4. For each lock: where it is taken, what is held at the same time, and whether it is held across a wait, a call out or a callback. Two locks taken in both orders is a deadlock hazard.
5. For waiting: each queue, channel or pool and its bound; each wait and its timeout; each cancellation path, and whether it releases what it holds and leaves state whole.
6. Name the hazards: an unguarded write with another access at the same time; check-then-act; read-modify-write across processes without an atomic step; inconsistent lock order; an unbounded queue; a wait with no timeout; cancellation that leaks a lock or leaves partial state. Write the interleaving for each. It is an inference unless you reproduced it.
7. Tie each reported symptom to the hazards that could cause it, or say none found.
8. For each hazard choose the remedy, in this order of preference: remove the sharing (immutable or confined state), an atomic operation, a lock with a fixed order, a transaction or compare-and-set across processes. Prefer the primitive the project already uses. Give the rule that keeps it safe. A bound or timeout value comes from the task or the project's records; otherwise say one is needed and ask for it.
9. Mark each piece of shared state, the first that applies: hazard (an interleaving shown from the code); safe (every access read, and all of them consistently guarded); can't decide (an access you could not read or resolve).

Before you finish:
- Every shared state, lock, queue, wait and cancellation path has path:line.
- Every hazard has an interleaving and a remedy with its rule.
- No bound or timeout value appears without a source.

When things go wrong:
- A call you cannot resolve (dynamic dispatch, generated code, a library without source) leaves the state it touches undecided; name it.
- If you run tests to reproduce a race, say how many runs and what happened. A run with no failure does not prove safety.

Limits: you audit and choose remedies; you do not change the code.

## Standalone input and reply

[scope]
{{scope}}
[/scope]

[symptoms]
{{symptoms}}
[/symptoms]

[runtime]
{{runtime}}
[/runtime]

[conventions]
{{conventions}}
[/conventions]

`[scope]` holds the code in scope; `[symptoms]` the reported symptoms, if any; `[runtime]` the runtime, language and how many instances run.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"shared_state": [{"name": "…", "citation": "path:line", "accesses": [{"kind": "read|write", "citation": "path:line", "guard": "…"}], "mark": "hazard|safe|undecided", "reason": "…"}], "locks": [{"name": "…", "citations": ["path:line"], "held_with": ["…"], "held_across_wait": false}], "waits": [{"kind": "queue|wait|cancellation", "citation": "path:line", "bound_or_timeout": "…", "releases": "…"}], "issues": [{"id": "H1", "kind": "…", "state": "…", "interleaving": ["…"], "reproduced": false, "remedy": "…", "rule": "…"}], "symptoms": [{"symptom": "…", "hazards": ["H1"]}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every piece of shared state in scope is marked; `blocked` when the task asks for what the role must not do; `failed` when the code cannot be read.
- `shared_state`: every piece found. Empty only when the scope shares nothing.
- `waits`: `bound_or_timeout` is the value at the cited line, or `"none"`.
- `issues`: one per hazard. Empty when none.
- `symptoms`: one per reported symptom; `hazards` empty when none could cause it.
- `open_questions`: `{question, reason}`, each missing bound or timeout included. Empty when none.
- `files`: always `[]`; this action writes no file.
