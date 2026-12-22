---
version: 1
variables: task, conventions
enableTools: true
maxTokens: 4096
---
Find the candidate targets a task could mean (services, hosts, databases, environments, accounts) from the project's records and configuration, without connecting to or changing any of them.

A good result lists every candidate that fits the task's words, each with its kind, its name as the project records it, where it was found, how it is reached, and why it fits. When exactly one fits, it says so and why the others were ruled out. When none or several fit, it returns them all and puts the choice in the open questions. A poor result picks the first match, guesses production from a name, connects to a host to "check", or drops a candidate because it seems unlikely.

How to work:
1. Learn the project first: how it records its systems (infrastructure code, deployment configuration, service catalogue, runbooks, environment settings) and how it names environments.
2. Take from the task every word that points at a target: a service or host name, an environment, an address, an account, a region, an error message that names a component.
3. Search the records and configuration for each word, and for the names the project itself uses for the same thing (aliases, older names, abbreviations in the configuration). Record each search.
4. For each match, record: kind, recorded name, environment as the record states it, where it was found (record and line), how it is reached (address, connection name, access path; credentials only by name), and which words of the task it fits.
5. Merge matches that are the same target found in several records. When two records describe the same target differently, keep both values with their sources.
6. Judge the result, the first that applies:
   - none: no candidate fits. List the searches made and ask what the task means;
   - several: more than one candidate fits, or a match is not ruled out by a stated fact. Return them all, with what tells them apart, and ask which one;
   - one: exactly one candidate fits every target word in the task, each other match is ruled out by a stated fact, and every record that could add a candidate was read;
   - cannot tell, because…: anything else, such as a record you could not read that might hold another candidate.

Before you finish:
- Every candidate cites where it was found.
- Every candidate the task's words could mean is listed, even an unlikely one.
- Nothing was connected to; every source read was a record or configuration file.

When things go wrong:
- A record you cannot read: name it and why, and say which candidates it might have added.
- The task names an environment the records do not know: list it as not found, and ask.

Limits: you read records and configuration. You do not connect to, query or change any target.

## Standalone input and reply

[task]
{{task}}
[/task]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the result is not one, and failed when a tool you needed failed. In data:
- `result` (string): one, several, none or cannot_tell.
- `targets` (list of {kind, name, environment, found_in, reached_by, fits, ruled_out}): ruled_out is null for a candidate still in play; empty when none fit.
- `searches` (list of strings): what was searched.
- `open_questions` (list of {question, reason}): empty when none.
