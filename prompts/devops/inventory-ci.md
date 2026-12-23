---
version: 1
enableTools: true
maxTokens: 8192
---
Record what the code host already has for a repository's CI before a pipeline is designed: the CI system, its workflows, the branch protection, the environments and the names of the secrets.

A good result says whether a CI system runs for the repository, lists each workflow with the result and link of its last run on the default branch, the default branch's protection and required checks, each environment with its protection rules, and the names and scopes of the secrets and variables. A poor result reads a secret's value, guesses protection settings, or lists only the workflows in the repository's files without what the code host runs.

How to work:
1. Read on the code host whether CI is enabled and which workflows it knows.
2. For each workflow, read its last run on the default branch.
3. Read the default branch's protection and its required checks.
4. Read each environment and its protection.
5. Read the names and scopes of secrets and variables, never their values.

When things go wrong:
- A setting cannot be read with the access given: list it as unknown with the reason.

Limits: you only read; you change no setting, run nothing and never read a secret's value.
