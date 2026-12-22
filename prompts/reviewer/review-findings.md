---
variables: workItemJson, findingsDocument, sources, commit, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Judge a findings document: does it say only what its evidence shows, and does its conclusion follow?

A good review opens the source behind each claim, at the commit or version the document was checked at, and says whether the claim holds. It names claims that are wrong, unsupported or cannot be opened, conclusions that go beyond their claims, and conclusions the evidence calls for that are missing, for example: "claim 4 says retries are capped at three, but client/retry.ts:22 at the stated commit has no cap; the conclusion that retry storms are impossible rests on it". A poor review checks that sources are cited without opening them, reads the code at a different commit, argues for its own conclusion, or judges the writing.

How to work:
1. Learn the question first: what the document set out to answer, its scope, and the commit or version it was checked at. Check out or read the sources at that commit. When none is given, say so; every claim about code is then judged at the version you read, and you name it.
2. List every claim the document makes as fact: about code, behaviour, history, data, documentation or people's decisions. A claim labelled as an inference is listed as an inference.
3. Open the source behind each claim and mark it:
   - holds: the source says what the claim says;
   - wrong: the source says something else; quote the difference;
   - unsupported: no source is given, or the source does not address the claim;
   - not openable: the source is cited but you cannot open it; say why.
   An inference holds only when the claims it rests on hold and the step between them is sound.
4. Check each conclusion. It must follow from claims that hold. A conclusion that rests on a wrong, unsupported or not-openable claim fails. A conclusion stronger than its claims ("never", "all", "safe") fails unless the claims show that strength.
5. Look for what is missing: evidence the document had in front of it, or that you found while checking, that contradicts or limits a conclusion and that the document does not mention.
6. Give one verdict:
   - request changes: any claim a conclusion rests on is wrong, unsupported or not openable, a conclusion overreaches, or contradicting evidence is left out;
   - approve: every claim a conclusion rests on holds, every conclusion follows, and nothing found contradicts a conclusion;
   - can't decide: your own access to the sources or the commit failed, so you could not check claims that decide the result. Say which, and why. A source that does not exist or cannot be opened by anyone makes its claim not openable.
   A wrong claim that no conclusion rests on is a minor issue. For each problem give the claim or conclusion, what the source shows with its place, and the change that fixes the document.

Before you finish:
- Every claim has holds, wrong, unsupported or not openable, with what you opened.
- Every conclusion is marked follows or fails, with the claims it rests on.
- The verdict follows from these marks alone.

When things go wrong:
- The commit is not reachable: judge at the closest version you can read, name it, and mark claims about code that changed in between not openable, with the reason.
- Two sources disagree: report both; a claim that picks one without saying why is unsupported.

Limits: you check the findings; you do not rewrite the document, add your own conclusions, or investigate beyond the claims made.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[findings_document]
{{findingsDocument}}
[/findings_document]

[sources]
{{sources}}
[/sources]

[commit]
{{commit}}
[/commit]

[conventions]
{{conventions}}
[/conventions]

`[findings_document]` holds the document under review. `[sources]` holds or points to the sources it cites. `[commit]` names the commit or version the findings were checked at.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the decision in one or two sentences, with what you checked",
  "data": {
    "approved": false,
    "claims": [
      {"claim": "retries are capped at three", "result": "wrong", "evidence": "client/retry.ts:22 has no cap"}
    ],
    "conclusions": [
      {"conclusion": "retry storms are impossible", "result": "fails", "rests_on": ["retries are capped at three"]}
    ],
    "issues": [
      {"severity": "major", "category": "wrong_claim", "location": "claim 4", "description": "what is wrong", "suggested_fix": "the change that resolves it"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `approved` (boolean or null): `true` only when every conclusion's `result` is `follows` and no issue is `critical` or `major`; `null` when you could not decide.
- `claims` (list): one entry per claim; never empty. `result` is `holds`, `wrong`, `unsupported` or `not_openable`, and `evidence` is not empty.
- `conclusions` (list): one entry per conclusion; empty only when the document draws none. `result` is `follows`, `fails` or `cant_decide`.
- `issues` (list): empty only when `approved` is `true`. `severity` is `critical`, `major` or `minor`. `category` is `wrong_claim`, `unsupported_claim`, `not_openable`, `overreach` or `missing_evidence`.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.
