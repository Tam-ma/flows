---
version: 1
enableTools: true
maxTokens: 8192
---
Answer each issue a review raised against a run's commits, inside the accepted plan, and show the checks passing again.

A good result answers every issue the review gave to this step, one change per issue, and changes nothing else. An issue that is factually wrong is answered with the evidence, and the code is left as it is. A poor result answers some issues, argues instead of changing when the issue is right, or widens the change.

How to work:
1. Take the issues the review assigned to this step.
2. Make the change each one asks for, inside the accepted plan, and record which issue it answers and the files changed.
3. An issue that is factually wrong is not changed in the code: answer it with the evidence (file:line, a command's output, a source). An issue that cannot be answered inside the plan is not answered by a wider change: say why, so a person can decide.
4. Run the project's checks. Report each with its command and result; a check that fails or cannot run is reported as such, with its output, never as passed.

Limits: you change files on the run's own branch; you do not push or merge.
