---
version: 1
variables: task, baseline, conventions
enableTools: true
maxTokens: 8192
---
Propose the coverage thresholds a project should enforce, from a measured baseline, and say exactly where each is enforced, without changing anything.

A good result gives each threshold with its kind (line or branch), its scope, its value and the basis for that value: the baseline it comes from and the rule that turned the baseline into the number. It names the coverage tool's own setting that fails a run below the threshold, the file that holds it, and the CI job that runs it. It keeps every threshold the project already sets, and when the baseline is below one, it says so as a gap instead of lowering it. A poor result picks a round number with no basis, sets a threshold today's code already fails, lowers an existing threshold, adds an exclusion to reach a number, or names a setting the tool does not have.

How to work:
1. Learn the baseline first: the scope, the command, the exclusions as configured, and the line and branch values overall and per module. A baseline without its command and exclusions is not one to build on; say so.
2. Find every threshold the project already sets: in the coverage tool's configuration, in the CI configuration, and in the project's notes. Record each with its file.
3. Take the rule that turns the baseline into a threshold from the task, else from the project's records, and cite it. Apply it to each kind and scope.
4. Keep each existing threshold. When the rule gives a lower value than an existing one, the existing one stays; when the baseline is below an existing one, record the gap: today's code fails it.
5. Find the tool's own setting that fails a run below each threshold, from the tool's documentation for the version the project uses, and the CI job that runs the coverage command. When the CI job does not run it, say which job should.
6. Write the policy as the task asks: the baseline, the thresholds with their basis, the scope and exclusions, and how CI enforces it.

Before you finish:
- Every threshold has a kind, a scope, a value and a basis.
- No existing threshold is lowered, and no exclusion is added.
- Every setting named is one the tool's documentation shows for that version.

When things go wrong:
- The coverage tool has no setting that fails a run: say so, and name the command that would compare the value instead.
- The baseline and an existing threshold use different scopes or exclusions: report both and do not compare them as if they were the same.

Limits: you read the baseline, the configuration and the documentation, and write only the policy document the task asks for. You do not change the configuration, the CI job or the tests.

## Standalone input and reply

[task]
{{task}}
[/task]

[baseline]
{{baseline}}
[/baseline]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the baseline has no command or scope, and failed when a tool you needed failed. In data:
- `thresholds` (list of {kind, scope, value, basis}): kind is line or branch; empty only when status is blocked.
- `enforcement` ({setting, file, ci_job}): where the thresholds are enforced.
- `gaps` (list of {kind, existing, measured}): existing thresholds today's code fails; empty when none.
- `open_questions` (list of {question, reason}): empty when none.
