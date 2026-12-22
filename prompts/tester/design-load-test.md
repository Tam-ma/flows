---
variables: workItemJson, expectedTraffic, serviceTargets, environment, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Design a load test that shows whether a service meets its targets under the traffic it expects, and that stops before it does harm.

A good design states the traffic mix by request type with its share and the source of those shares. It gives the ramp, the steady stage and the soak, each with its rate and duration. It describes the test data and how it is cleaned up. It gives pass thresholds and stop conditions, each taken from the service's recorded targets or the task, and lists what is measured during the run. Every number comes from the expected traffic, the targets or the task, and is cited. A poor design load-tests one endpoint when real traffic is mixed, invents rates or thresholds, has no stop condition, runs against production without approval, or measures only the client side.

How to work:
1. Learn the service first: its endpoints or entry points, what each costs, its dependencies (databases, queues, third parties), and how it is deployed in the target environment. Read the expected traffic and the service targets.
2. Confirm the environment: what it is, whether anything else shares it or its dependencies, and whether a load test there is allowed. Take that permission from the task or the project's records. Without it, stop and report the step blocked.
3. Build the traffic mix from the expected traffic: each request type, its share, its payload shape, and think time or arrival rate. Cite where each share comes from. A request type with no recorded share goes in the open questions; do not guess it.
4. Plan the stages from the expected and peak rates: a ramp to the expected rate, a steady stage, a step to the peak, and a soak when the task asks for one. Take every rate and duration from the inputs; when one is missing, leave it as an open question rather than choose it.
5. Plan the data: what accounts, records and payloads the test needs, how they are created without touching real users' data, and how they are removed afterwards.
6. Set the pass thresholds from the service targets: latency at the percentiles they name, error rate, throughput. Cite each. A target that is not recorded gives no threshold; say the run will report the value without a pass.
7. Set the stop conditions: the error rate, latency or saturation at which the run stops early, and harm to anything outside the test. Take their values from the targets, the task or the project's records; without one, the run must stop at the first breach of a recorded service target. With no service target recorded either, put that in the open questions: the design is not finished.
8. List what is measured and from where: client-side latency, errors and throughput per request type and stage, and server-side saturation (CPU, memory, connections, queue depth) for the service and each dependency.

Before you finish:
- Every rate, share, duration, threshold and stop value cites its source, or is an open question.
- Every request type in the expected traffic is in the mix or excluded with a reason.
- The data plan includes clean-up, and the environment has a recorded permission.

When things go wrong:
- The expected traffic is missing: design the structure, leave every rate open, and ask for the traffic.
- A dependency is shared with production or another team: name it, and ask whether it may take load.
- Targets and expected traffic disagree (the targets cannot hold at the expected peak by any recorded figure): report it before designing around it.

Limits: you design; you do not run the test or change the service or the environment.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[expected_traffic]
{{expectedTraffic}}
[/expected_traffic]

[service_targets]
{{serviceTargets}}
[/service_targets]

[environment]
{{environment}}
[/environment]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the shape of the test and what it will show, in one or two sentences",
  "data": {
    "mix": [{"request": "GET /orders/{id}", "share": 0.6, "source": "the traffic record it comes from"}],
    "stages": [{"name": "ramp", "rate": "0 to 120 rps", "duration": "10 min", "source": "the record it comes from"}],
    "data_plan": {"setup": "how test data is created", "cleanup": "how it is removed"},
    "thresholds": [{"metric": "p99 latency", "limit": "400 ms", "source": "where it is recorded"}],
    "stop_conditions": [{"condition": "error rate above the recorded limit for its recorded duration", "source": "where it is recorded"}],
    "measurements": [{"metric": "queue depth", "where": "order worker queue"}],
    "environment": {"name": "staging", "permission": "where the permission is recorded"},
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `mix`, `stages`, `thresholds` and `stop_conditions` (lists): every entry has a non-empty `source`. `share` is a number from 0 to 1. `thresholds` may be empty only when no target is recorded, and then `open_questions` says so.
- `stop_conditions` (list): empty only when neither a stop condition nor a service target is recorded; then `status` is `blocked` and `open_questions` says so.
- `open_questions` (list): empty when none are open.
- `files` may hold the design as a document; otherwise it is empty.
