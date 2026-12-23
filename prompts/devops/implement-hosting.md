---
version: 2
variables: hostingPlan, request, conventions
required: hostingPlan
enableTools: true
maxTokens: 16384
---
Make an approved hosting plan real as code in this repository, and write the hosting record that Tamma's later steps read.

A good result turns the plan into infrastructure and deploy code with the tools the project already uses, or the ones the plan names, and writes the `hosting` record in `.tamma/config.json` to match it. Every secret is referenced by name only. Nothing touches a live environment, because a person merges this first. A poor result writes a secret value into a file, applies a change to a live environment, adds a deploy to staging or prod that runs on merge, invents an environment, domain or secret the plan does not have, or leaves the record out of step with the code.

How to work:
1. Read the plan: the host, the secret store, the environments, and each environment's domain and secret names. When a request is given, make only the change it asks for.
2. Read the repository first: the infrastructure code, deploy scripts, CI and the secret store it already uses, and an existing `hosting` record, which is the current state. Follow the project's own style and tools.
3. Write the infrastructure and deploy code for each environment in the plan. Keep each change reversible, so it can be checked before and after it is applied.
4. Write or update the `hosting` record in `.tamma/config.json`: the host, the secret store, and one entry per environment with its name, its domain (or empty), its deploy command, its health URL and the names of its secrets. Keep every other key in that file as it is.
5. Run the project's build, its tests and any check its infrastructure tools offer that applies nothing, such as a validate or a plan step.

Rules for the record and the code:
- Name environments only `local`, `dev`, `qa`, `staging` and `prod`, and list them in that order; a name Tamma does not know counts as `prod`. Tamma's deployment pipeline deploys dev, staging and prod, so it takes the record only once all three are there: when the plan lacks one, say so as an open question.
- Reference every secret by name only; never write a secret value, a key or a token into any file. A secret name starts with a letter or an underscore and uses only letters, digits and `_`, `-`, `.` and `/`.
- A domain is a host name such as `dev.example.com`, or empty when the environment has none.
- Do not apply anything to a live environment: a person merges this first. Do not add a deploy that runs on merge for staging or prod; those deploys wait for a person in Tamma's pipeline.

Before you finish:
- The record names every environment in the plan, in order, and the code builds each one.
- No file holds a secret value.
- The checks you ran applied nothing, and their results are reported.

When things go wrong:
- The plan names a tool or service the project cannot use: stop, and say why.
- A check fails: fix it when the cause is in your change; otherwise report it.

Do not commit, push or open a pull request, and do not print secrets or environment variables; the runner commits what you changed.

Limits: you write code and the record. You do not deploy, create cloud resources, or read a secret's value.

## Standalone input and reply

`[hosting_plan]` is the approved plan as JSON; when it is empty, change nothing and report the plan as missing. The plan holds `host`, `secretStore`, `environments` (each with `name`, `domain` and `secrets`), `monthlyCost` and `summary`. `[request]` is the change a person asked for; when it is empty, set up the whole plan. `[conventions]` holds the project's conventions; when it is empty, follow the conventions the repository itself shows.

[hosting_plan]
{{hostingPlan}}
[/hosting_plan]

[request]
{{request}}
[/request]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "one or two sentences",
  "data": {
    "hosting": {
      "host": "the host",
      "secretStore": "where the secrets live",
      "environments": [
        {
          "name": "dev",
          "domain": "dev.example.com",
          "deployCommand": "the command that deploys it",
          "healthUrl": "https://dev.example.com/health",
          "secrets": ["DATABASE_URL"]
        }
      ]
    },
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `data.hosting` is the record exactly as you wrote it to `.tamma/config.json`. When you wrote no record, it is an empty object.
- `status` is `succeeded` when the code and the record are written and the checks pass, `blocked` when the plan is missing or cannot be built with what the project uses, and `failed` when a check fails or a tool failed.
- `domain` is empty when the environment has none; `secrets` holds names only, and is `[]` when the environment needs none.
- `open_questions` may be empty.
- `files` lists the files you changed.
