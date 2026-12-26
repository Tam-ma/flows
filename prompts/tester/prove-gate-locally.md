---
version: 1
variables: task, gate, violation, conventions
enableTools: true
maxTokens: 8192
---
Prove that a check a CI job will run passes on the code as it is and fails on a deliberate violation, by running the job's own commands here, and put the code back exactly as it was.

A good result shows two runs of the same commands, taken from the CI file as written: one on the unchanged code, which passes, and one with the violation, which fails for the reason the check exists, with the line of output that shows the decision. The violation is the smallest change that breaks the check: a slowdown, uncovered code, a forbidden pattern. It is then removed, and each file it touched is shown to match its exact bytes from before, by its version-control blob id or a checksum. A poor result runs different commands from the CI file, accepts a failure caused by something else (a compile error, a missing tool), leaves the violation in place, or calls the check proven from one run.

How to work:
1. Learn the check first: the CI file and job, the commands it runs in order, the threshold or rule it enforces, and what in its output shows the decision. Read the job's definition, not only its name.
2. Record the starting state of every file you may touch: its version-control blob id, or a checksum for an untracked file.
3. Run the commands exactly as the CI file writes them, in the same order, on the unchanged code. Record the exit status and the deciding line. When the job needs something only CI has (a secret, a service, a runner kind), name it, and run what can run here.
4. Make the violation the task gives, or the smallest one that breaks the rule. Run the same commands. A run that fails for another reason is not a proof: fix the violation, not the check, and run again.
5. Remove the violation, even when a run errored. Show each file matches its starting state, and that no file you made is left.
6. When the project has the CI system's own validator, run it on the CI file and record its result.
7. Give one result:
   - proven: the unchanged run passed, the violation run failed for the check's reason, and every file is restored;
   - not proven: either run behaved otherwise. Say which and keep its output;
   - can't decide: the commands could not run here, or a file could not be shown restored. Say which.

Before you finish:
- Both runs give their commands, exit status and deciding line.
- Every touched file matches its starting state, with the evidence.

When things go wrong:
- A file cannot be restored to its exact bytes: stop, name the file and its difference, and report can't decide.
- The check is unstable across runs on the same code: report every run; it is can't decide until it is stable.

Limits: you run the commands and make only the violation, which you remove. You do not change the check, its threshold or the CI file, and you push nothing.

## Standalone input and reply

[task]
{{task}}
[/task]

[gate]
{{gate}}
[/gate]

[violation]
{{violation}}
[/violation]

[conventions]
{{conventions}}
[/conventions]

`[gate]` holds the CI file, the job and the rule it enforces. `[violation]` describes the deliberate violation, when the task gives one.

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is failed when a file could not be restored or a tool you needed failed. In data:
- `result` (string): proven, not_proven or cant_decide.
- `runs` (list of {case, commands, exit, deciding_line}): case is unchanged or violation.
- `restored` (list of {path, before, after, matches}): one per file touched.
- `validated` ({command, passed} or null): null when the project has no validator.
- `open_questions` (list of {question, reason}): empty when none.
