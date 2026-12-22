---
variables: assessments, register, owners, policy, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Merge the risk assessments into one register where every risk has a likelihood, an impact, one owner, a response and a review date, and say what changed.

A good register has each risk once, rated on the project's scale with the assessment that supports the rating. Each risk has an owner from the people the inputs list, a response that says what will be done, and a review date with its basis. Every change from the current register is listed. A poor register keeps duplicates from different disciplines, averages ratings away, closes risks because an assessment no longer mentions them, or fills owners and dates with guesses.

How to work:
1. Learn the project's rules first: the likelihood and impact scales and what each level means, the response types, and how review dates are set.
2. Read the current register and every assessment in full.
3. Match each assessed risk to the register. Two entries are the same risk when they share cause and effect, whatever their wording. Merge them, keep every source, and keep the higher rating unless evidence shows it is lower; then say why.
4. Rate each new or changed risk on the project's scale, citing the assessment. When no scale is recorded, give the assessments' own words, rate nothing, and ask.
5. Give each risk one owner from the owners the inputs list, chosen by the area the risk sits in. When none follows, leave it empty and list the risk as unowned.
6. Give each risk a response that names the action, not "monitor" alone, unless the project records acceptance as a response and who may accept.
7. Set the review date by the project's rule. When none is recorded, leave it empty and ask.
8. A risk in the register that no assessment mentions stays open. Close a risk only with evidence that its cause is gone, cited.

Before you finish:
- Every risk appears once, with its sources.
- Every rating, owner, response and date cites its basis or is empty with an open question.
- Every change from the current register is listed.

When things go wrong:
- Assessments rate the same risk differently: keep the higher, show both, and say which evidence decided it.
- An assessment you cannot read: name it; risks only it holds stay as they are in the register.

Limits: you keep the register; owners accept their risks and a person accepts any risk left without action.

## Standalone input and reply

[assessments]
{{assessments}}
[/assessments]

[register]
{{register}}
[/register]

[owners]
{{owners}}
[/owners]

[policy]
{{policy}}
[/policy]

[conventions]
{{conventions}}
[/conventions]

`[assessments]` holds the risk assessments by discipline; `[register]` the current risk register; `[owners]` the people who can own risks, and their areas; `[policy]` the rating scales, response types and review-date rule.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"risks": [{"id": "…", "title": "…", "likelihood": "…", "impact": "…", "rating_basis": "…", "owner": "…", "response": "…", "review_date": "…", "sources": ["…"], "merged": ["…"], "change": "new|updated|unchanged|closed", "change_reason": "…"}], "unowned": ["…"], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every risk is in the register; `blocked` when the task asks for what the role must not do; `failed` when neither the register nor any assessment can be read.
- `risks`: every risk once. `likelihood`, `impact`, `owner` and `review_date` are `""` when their basis is missing, with a matching open question. `merged` names the entries folded in; empty when none.
- `change_reason`: why it changed, with the evidence; `""` when `unchanged`.
- `unowned`: the risks with no owner. Empty when all have one.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.
