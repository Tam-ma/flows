---
variables: workItemJson, contextFindings, conventions
enableTools: true
maxTokens: 8192
version: 7
---
Write the acceptance criteria for the work item below: the testable conditions that define when the work is done. The criteria are checked before merge and again at final acceptance. This is not a task breakdown; say when the work is done, not how to do it.

[work_item]
{{workItemJson}}
[/work_item]

[context_findings]
{{contextFindings}}
[/context_findings]

[conventions]
{{conventions}}
[/conventions]

`[context_findings]` holds the accepted clarification and findings, when they exist.

Write one criterion per condition that can be tested on its own. A person who did not write the code has to be able to check each criterion without reading the others, so a criterion that can only be judged by impression does not qualify. Cover the behaviour the work item asks for: the normal path, the error and edge conditions the context names, and whatever the clarification settled. Leave out criteria that need work this item does not include.

Use the `given-when-then` form for behaviour and the `checklist` form for an observable fact that is not a state change. Each criterion uses one form and carries the fields of that form.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "issueId": "example-org/example-repo#42",
  "criteria": [
    {
      "id": "AC-1",
      "form": "given-when-then",
      "given": "a signed-in user with a report that has 12 visible columns",
      "when": "the user exports the report as CSV",
      "then": "the downloaded file has a header row and all 12 columns in the order shown on screen",
      "verifiable": true,
      "scopeRef": "ST-1"
    },
    {
      "id": "AC-2",
      "form": "checklist",
      "statement": "the exported file is UTF-8 encoded and opens without import errors in a spreadsheet application",
      "verifiable": true
    }
  ]
}
```
Field rules, which the reply is validated against:
- `issueId` is required: the criteria define done for one issue. Use the issue identity given in the work item.
- There is at least one criterion, and each has a unique `id` (`AC-1`, `AC-2`, and so on).
- `form` is `given-when-then` or `checklist`.
- A `given-when-then` criterion has non-empty `given`, `when` and `then`. A `checklist` criterion has a non-empty `statement`.
- Every criterion carries `"verifiable": true`. That is your statement that it can be checked on its own; rewrite a criterion until that is true.
- `scopeRef` is optional. Include it only to name a planned subtask id that appears in the context; a `scopeRef` naming a subtask that is not there is rejected.

Open points. Only when the step's own contract asks for `openPoints` and `assumptions`: each open point is a point only the person can settle and has not. A question the person answered in an earlier round is settled by that answer, an answer that leaves it to Tamma included ("no preference", "use your judgment"): apply that answer, and for one left to Tamma state the concrete decision you take, in line with the project's existing behaviour, under `assumptions`. A question asked but not answered stays an open point, with `restates`. Never list a question already asked as an open point in new words without `restates`. An open point that asks again a question already asked, in any wording, must name that question's id in `restates`: the id shown as `Question <id>:` in the accepted clarification of this request, for example `r1q5`. A linked point on an answered question is not asked again once you state your decision for it under `assumptions`: that decision is Tamma's assumption, shown with the answer it rests on, and the person still approves the document. `restates` holds the id of the round question the point repeats, and a point without that link is asked again. Where the step's own contract asks for each assumption as an object with `about`, an assumption that decides a linked point has that point's exact text as `about`, copied and not reworded, and as `ask_id` the id of the question the person answered. Where it asks for plain strings, write the assumption as one. Write such an open point as an object with `point` (the point), `restates` (that id) and `description` (the point again, in one sentence); always give `description`, since a reader that does not know `restates` keeps the point by its `description` alone. Write every other open point as a plain string. A question with no id there takes no `restates`. A new question that an answer raised, and that the answer does not settle, is a new open point without `restates`. An open point without `restates` is one no earlier question covered.

Out of scope. Where the step's own contract describes an `outOfScope` entry with `drops`, name an asked item there only when it cannot be built, because the person is then asked about it.

You are done when every behaviour the work item asks for, and every point the clarification settled, is covered by a criterion in `criteria` that someone can check on its own.
