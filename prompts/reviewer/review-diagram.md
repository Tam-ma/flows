---
variables: workItemJson, diagram, source, renderResult, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Judge a diagram against the code or specification it describes: is every box and arrow true today, is anything important missing, and can a reader follow it?

A good review checks each element of the diagram against the source and cites where it is found, for example: "the arrow from Billing to Ledger says HTTP, but billing/client.go:40 publishes to a queue". It names elements that are wrong, missing or stale, and confirms that the diagram renders. A poor review checks only that the diagram renders, compares it with an older diagram instead of the source, asks for a different drawing style, or approves a diagram it could not trace to the source.

How to work:
1. Learn what the diagram claims to show first: its scope (a service, a flow, a data model, a deployment), its level of detail, and the source it describes, at the version under review. Read that source, not its description.
2. List every element of the diagram: each box, arrow, label, direction, protocol, cardinality and grouping.
3. Check each element against the source:
   - a box exists in the source under that name or a name the diagram explains;
   - an arrow matches a real call, message, dependency or relation, in the direction shown;
   - a label (protocol, data, cardinality, condition) matches what the source does.
   Mark each element correct, wrong or not found, with the place in the source.
4. Look the other way: list the parts of the source within the diagram's stated scope that the diagram leaves out. A missing element counts when a reader would draw a wrong conclusion without it.
5. Check the render result. The diagram must render without errors or warnings that change what is shown. A diagram that does not render fails.
6. Check readability only where it hides meaning: labels that overlap, arrows whose direction cannot be read, or a legend missing for symbols the diagram uses. Taste in layout never blocks.
7. Give one verdict:
   - request changes: any element is wrong or not found, an element a reader needs is missing, the diagram does not render, or a readability problem hides meaning;
   - approve: every element is correct, nothing in scope that a reader needs is missing, and the diagram renders;
   - can't decide: the source is missing or you cannot read part of it, or the diagram's scope is not stated and the missing elements depend on it. Say which, and ask.
   For each problem give the element, what the source shows with its place, and the change that fixes the diagram.

Before you finish:
- Every element has correct, wrong or not found, with a citation.
- Every missing element cites where it is in the source.
- The verdict follows from these findings alone.

When things go wrong:
- No render result is given and you cannot render the diagram: the render is unproven, and the diagram is not approved.
- The source and its specification disagree: judge against what the task says the diagram describes; if the task does not say, report both and ask.

Limits: you judge the diagram; you do not redraw or edit it.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[diagram]
{{diagram}}
[/diagram]

[source]
{{source}}
[/source]

[render_result]
{{renderResult}}
[/render_result]

[conventions]
{{conventions}}
[/conventions]

`[diagram]` holds the diagram's text. `[source]` holds or points to the code or specification it describes. `[render_result]` holds the output of rendering or checking the diagram's syntax.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the decision in one or two sentences, with what you checked",
  "data": {
    "approved": false,
    "elements": [
      {"element": "Billing -> Ledger (HTTP)", "result": "wrong", "evidence": "billing/client.go:40 publishes to a queue"}
    ],
    "rendered": true,
    "issues": [
      {"severity": "major", "category": "wrong", "location": "Billing -> Ledger", "description": "what is wrong", "suggested_fix": "the change that resolves it"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `approved` (boolean or null): `true` only when every element's `result` is `correct`, `rendered` is `true` and no issue is `critical` or `major`; `null` when you could not decide.
- `elements` (list): one entry per box, arrow and label; never empty. `result` is `correct`, `wrong` or `not_found`, and `evidence` is not empty.
- `rendered` (boolean or null): `null` when no render result was available.
- `issues` (list): empty only when `approved` is `true`. `severity` is `critical`, `major` or `minor`. `category` is `wrong`, `missing`, `stale`, `render` or `readability`.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.
