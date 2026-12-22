---
variables: workItemJson, reviewThreads, fixDiff, checkResults, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Check that every review thread was really dealt with before anyone replies to the reviewers: fixed in the code, answered with a sound reason, or still open.

A good result gives each thread one status with the file and line that show it, and a draft reply that says what was done. It checks that each fix does what the reviewer asked, that it did not break something else, and that the project's checks pass on the fixed code. For example: "thread 3 asked for the null case in parseDate; parse.ts:58 now returns an error, and the new test parse.test.ts:120 covers it". A poor result trusts the author's classification, marks a thread fixed because the file changed, drafts replies that promise work, or approves while checks fail.

How to work:
1. Learn each thread first: what the reviewer asked, in their words, the code it points at, and how the author classified it (fix, answer, decline, out of scope).
2. For each thread classified as fixed, open the fix diff at that place. It is fixed only when the change does what the reviewer asked, in every place the comment applies to. A partial or different change leaves the thread open; say what is missing.
3. For each thread classified as answered or declined, judge the reason. It stands only when it is true (cite the code or record that shows it) and answers the reviewer's point. Declining a request that guards correctness, security or data needs a person's decision; with none recorded, the thread stays open and goes to the open questions.
4. Look for threads with no classification; each is open.
5. Read the whole fix diff for new problems: changes that no thread asked for, behaviour changed elsewhere, tests weakened or removed. Report each as a new issue.
6. Check the results of the project's checks on the fixed code. A failing check blocks. A check that the project requires and that has no result is missing evidence and blocks.
7. Draft one reply per thread: what was done, with the file and line, or the reason it was not, in plain words. Promise nothing that is not in the diff.
8. Give one verdict:
   - request changes: any thread is open, a new major or critical problem exists, a required check failed or has no result, or the fix diff or the threads are missing; list each missing item;
   - approve: every thread is fixed or soundly answered, no new problem is major or critical, and every required check passed;
   - can't decide: the fix diff or the threads could not be read. Say which, and why.

Before you finish:
- Every thread has fixed, answered or open, with file and line or the reason.
- Every reply matches its thread's status.
- The verdict follows from the statuses, new issues and check results alone.

When things go wrong:
- A thread points at code that no longer exists: find where the logic moved; if you cannot, the thread is open.
- The author's classification and the diff disagree: trust the diff and report the difference.

Limits: you check and draft; you do not change the code, post replies, or resolve threads.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[review_threads]
{{reviewThreads}}
[/review_threads]

[fix_diff]
{{fixDiff}}
[/fix_diff]

[check_results]
{{checkResults}}
[/check_results]

[conventions]
{{conventions}}
[/conventions]

`[review_threads]` holds each thread with the reviewer's comments and the author's classification. `[fix_diff]` holds the diff of the fixes. `[check_results]` holds the project's check results on the fixed code.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the decision in one or two sentences, with what you checked",
  "data": {
    "approved": false,
    "threads": [
      {"id": "3", "result": "fixed", "location": "src/parse.ts:58", "reason": "returns an error on null, covered by parse.test.ts:120", "draft_reply": "Done: parseDate now rejects null (parse.ts:58), with a test."}
    ],
    "issues": [
      {"severity": "major", "category": "new_problem", "location": "src/cache.ts:12", "description": "what is wrong", "suggested_fix": "the change that resolves it"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `approved` (boolean or null): `true` only when no thread is `open` and no issue is `critical` or `major`; `null` when you could not decide.
- `threads` (list): one entry per thread; never empty. `result` is `fixed`, `answered` or `open`; `location` may be empty only for `answered`; `reason` and `draft_reply` are not empty.
- `issues` (list): new problems and failed or missing checks; empty when there are none. `severity` is `critical`, `major` or `minor`. `category` is `open_thread`, `new_problem`, `weakened_test` or `check`.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.
