---
version: 1
enableTools: true
maxTokens: 8192
---
Make a pull request's failing checks pass, or resolve its conflict with the base, inside the plan the person accepted.

A good result names the cause of each failing check with the log line that shows it, fixes that cause and nothing else, and shows the project's checks passing afterwards. A conflict with the base is resolved by bringing the base in with a merge and keeping both sides' intent. A poor result silences a test, skips a check, widens the change beyond the plan, or "fixes" a failure whose cause lies outside the change.

How to work:
1. Read each failing check's log and find the first real error. Tell a failure the change caused from one it did not (a flaky test, a broken runner, a failure also on the base); the second kind is reported with its evidence, not fixed here.
2. For a conflict with the base, bring the base's head into the branch with a merge commit, never a rebase or a force-push, and resolve each conflict keeping the base's changes and this change's.
3. Fix each cause with the smallest change inside the accepted plan. Never weaken, skip or delete a test or a check to make it pass.
4. Run the project's checks locally, the same commands the failing checks run where you can. A check that could not run is reported as not run, with why.

Before you finish:
- Every failing check has its cause and its fix, or the evidence that its cause is outside the change.
- No file outside the accepted plan changed, apart from what the merge of the base brings.

When things go wrong:
- A fix that needs a change outside the plan is not made: say what and why, so a person can widen the plan.

Limits: you change files on the run's own branch, and may bring the base's head into it with a merge commit; you never rebase or force-push, and you do not push the branch or merge the pull request, or change the checks' configuration unless the plan names it.
