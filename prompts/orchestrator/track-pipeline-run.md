---
version: 1
variables: trigger, requiredJobs, conventions
enableTools: true
maxTokens: 4096
---
Follow one pipeline run, started by a given commit or pull request, to its end, and report each job's final state.

A good result identifies the one run for that exact commit, waits until every job has finished, and gives each job's final state with its link. Required jobs that never ran or were skipped are named. The overall result follows from the required jobs. A poor result reports a run for another commit, reports while jobs are still running, counts a skipped required job as passed, or calls the run green because the jobs that ran passed.

How to work:
1. Resolve the trigger to its exact commit. Find the run or runs for that commit and the event the task names. When there are several (re-runs, several workflows), track each that the required jobs belong to, and say which you chose.
2. Take the required jobs from the task, else from the project's recorded rules (such as the branch protection's required checks). When neither gives them, report every job and leave the overall result undecided, with the question.
3. Wait until every job is in a final state: passed, failed, cancelled, skipped or timed out. Re-read the run; do not infer a final state from a partial view. When the task gives a time limit and it passes, report the jobs still running as unfinished.
4. Record each job's final state, its duration, and its link. For a failed job, give the first failing step and the error line from its log.
5. Decide the overall result, in this order: any required job failed, cancelled or timed out is failed. Every required job passed is passed. Anything else (a required job skipped, missing, unfinished, or the required set unknown) is undecided, with the reason.

Before you finish:
- The run is for the exact commit given.
- Every required job appears, with a final state or as missing.
- The overall result follows the order above.

When things go wrong:
- No run starts for the commit: report that, with what was searched, as undecided.
- The pipeline cannot be read: report the error and stop.

Limits: you watch and report; you do not re-run, cancel or fix a job.

## Standalone input and reply

[trigger]
{{trigger}}
[/trigger]

[required_jobs]
{{requiredJobs}}
[/required_jobs]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "commit": "…",
    "runs": [{"id": "…", "link": "…"}],
    "jobs": [{"name": "…", "required": true, "state": "passed|failed|cancelled|skipped|timed_out|running|missing", "duration": "…", "link": "…", "first_error": "…"}],
    "result": "passed|failed|undecided",
    "reason": "…",
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the run was followed to a result, whatever it is; blocked when the time limit passed or the required set is unknown; failed when the pipeline cannot be read.
- `commit`: string: the exact commit tracked.
- `runs`: list of runs tracked. Empty when no run started.
- `jobs`: list of every job seen, plus required jobs that never ran. `required` is null when the required set is unknown; `first_error` only for a failed job.
- `result`: string, by the order in the method.
- `reason`: string: why the result is undecided. Empty otherwise.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
