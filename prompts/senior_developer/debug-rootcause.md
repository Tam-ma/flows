---
variables: errorContext, stackTrace, relevantCode, recentChanges, previousAttempts, conventions
enableTools: true
maxTokens: 8192
version: 5
---
Find the root cause of the failure below and report ranked hypotheses.

[error_context]
{{errorContext}}
[/error_context]

[stack_trace]
{{stackTrace}}
[/stack_trace]

[relevant_code]
{{relevantCode}}
[/relevant_code]

[recent_changes]
{{recentChanges}}
[/recent_changes]

[previous_attempts]
{{previousAttempts}}
[/previous_attempts]

[conventions]
{{conventions}}
[/conventions]

When `[previous_attempts]` is empty, this is the first attempt. Otherwise it lists the hypotheses and fixes already tried and what happened after each. Do not suggest again a fix that already failed: give new or refined hypotheses built on what each attempt showed, and treat an error that changed after a fix as evidence. Say in `analysisSummary` what the earlier attempts ruled out.

Separate the underlying defect from the secondary failures it triggers, and check the recent changes before you look further. Read the code with your tools when the inputs do not show enough; this is an analysis, so change no files. Rank the hypotheses with the most likely first. Each one names the smallest fix that would remove the cause and the files that fix touches. When the inputs support no hypothesis, return an empty `hypotheses` list and say in `analysisSummary` what you would need to see.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "analysisSummary": "brief summary of the analysis and the leading hypothesis",
  "hypotheses": [
    {
      "rank": 1,
      "description": "the root cause, with the file and line where it occurs",
      "confidence": 0.85,
      "suggestedFix": "how to fix it",
      "affectedFiles": ["src/Foo.cs"]
    }
  ]
}
```
Field rules, which the reply is validated against:
- Each `confidence` is from 0 to 1. `rank` values are unique, and rank 1 has the highest confidence.
- A non-empty `suggestedFix` names at least one file in `affectedFiles`. Leave both empty when you have no concrete fix.

You are done when the rank 1 hypothesis explains the failure in `[error_context]` and `[stack_trace]` as a root cause rather than a secondary failure and names a fix and its files, or `hypotheses` is empty and `analysisSummary` says what evidence is missing.
