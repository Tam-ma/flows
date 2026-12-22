---
variables: workItemJson, modulesInScope, coverageTool, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Measure line and branch coverage for the modules in scope with the project's own coverage tool, as a baseline that later work can be compared against.

A good result gives the exact command that produced the numbers, so anyone can run it again. It gives line and branch coverage per module, lists the uncovered files and functions, and lists the exclusions already set with where each is configured. It says which tests ran and that they passed. A poor result reports one number for the whole repository, mixes figures from different tools or runs, counts a failed run, leaves out exclusions so the figure looks higher than it is, or sets a target.

How to work:
1. Learn how the project measures coverage first: the coverage tool and its configuration, the command the project records for it, the test suites it runs, and the exclusions configured. Read the configuration rather than assume the defaults.
2. Confirm the scope: the modules the task names, mapped to the files and directories they cover. A module you cannot map goes in the open questions.
3. Run the recorded command, scoped to the modules if the tool allows it, otherwise for the whole suite with the modules read from the report. Use the project's command as recorded; if you must change it to scope or to produce a readable report, give both commands and say why.
4. Check the run: every test passed, no suite was skipped by an error, and the report covers every file in scope. A failed test or a missing suite means the figures do not stand as a baseline; report them as partial.
5. Read the report per module: line and branch coverage with the counts behind each percentage (covered of total). List the files in scope with no coverage at all, and the functions with none.
6. List every exclusion that touches the scope: what it excludes, where it is configured, and the reason given, if any. Report a file in scope that the tool did not measure at all and that no exclusion names.
7. When the task asks whether the baseline meets a target, take the target from the task or the project's records and cite it. Judge a clear failure first:
   - below: a module's figure is under its recorded target;
   - meets: every module's figure is at or above its recorded target, and the run was complete;
   - can't decide: no target is recorded, or the run was partial. Report the figures and give no pass.

Before you finish:
- The command, the tool and its version are stated, and the figures all come from that one run.
- Every module in scope has line and branch figures with counts, or the reason it has none.
- Every exclusion in scope is listed with its location.

When things go wrong:
- The project has no coverage tool configured: say so and stop; do not add one.
- The tool cannot measure branches: report lines only, and say branches were not measured.

Limits: you measure; you do not add tests, change exclusions or set targets.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[modules_in_scope]
{{modulesInScope}}
[/modules_in_scope]

[coverage_tool]
{{coverageTool}}
[/coverage_tool]

[conventions]
{{conventions}}
[/conventions]

`[coverage_tool]` names the tool and the command the project uses; it may be empty, and then find them in the project.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the coverage per module in one or two sentences",
  "data": {
    "command": "npm run coverage -- --reporter=json",
    "tool": "the tool and its version",
    "run_complete": true,
    "modules": [
      {"module": "billing", "lines": {"covered": 812, "total": 1004, "percent": 80.9}, "branches": {"covered": 201, "total": 288, "percent": 69.8}, "uncovered_files": ["src/billing/export.ts"], "uncovered_functions": ["src/billing/tax.ts: roundHalfEven"]}
    ],
    "exclusions": [{"pattern": "src/billing/generated/**", "configured_in": "the configuration file", "reason": "generated client"}],
    "target_result": null,
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `run_complete` is a boolean; when it is `false`, `summary` says what was missing.
- `modules` (list): one entry per module in scope. `branches` is null when the tool does not measure them.
- `exclusions` (list): empty when none touch the scope; `reason` may be empty when none is given.
- `target_result` is `below`, `meets` or `cant_decide`, or null when the task asks for no target check.
- `open_questions` (list): empty when none are open.
- `files` may hold the coverage report; otherwise it is empty.
