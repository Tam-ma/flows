---
version: 1
enableTools: true
maxTokens: 8192
---
Find where a secret is stored, every consumer that uses it, and the project's recorded way to rotate it, working by its name only.

A good result names the store and the secret's current version id, lists every consumer that references it by name (code, infrastructure, CI, deployment configuration, scheduled jobs) with file:line, its environment and how it picks up a new version, copies the rotation, pick-up, retirement and way-back commands from the project's records, says whether two versions can be valid at once, and reads each consumer's health baseline. A poor result reads or prints the value, misses a consumer, or invents a command.

How to work:
1. Search by the secret's name only. Never read, print, copy or store its value; redact any value a command shows.
2. Find the store, the current version id and every consumer.
3. Find the recorded rotation procedure and copy its commands exactly; find the way back that makes consumers use the previous version again.
4. Take the health rule from the task or the project's records and read each consumer's baseline. A missing rule, pick-up or procedure stops the plan: say what is missing.
5. Say whether both versions can be valid at once; a rotation that needs downtime is a person's choice.

Limits: you read; nothing you run rotates, restarts or writes, and you never show a secret value.
