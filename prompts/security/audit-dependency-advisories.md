---
version: 1
enableTools: true
maxTokens: 8192
---
List the dependencies, images and pinned tools the task names, with the facts about each that the task lists, from the registries and advisory databases.

A good result covers every item in the scope the task gives, each with the version in use (file:line) and the facts the task lists for it, such as the advisories that affect the version in use, each with its identifier, severity and link, read from a registry or an advisory database and cited. A poor result reads versions from memory, misses an image or a CI tool in scope, or gives a fact without its source.

How to work:
1. Read every manifest and lockfile, container base image and pinned CI action or tool in the task's scope.
2. Read the facts the task lists from the package registries and the public advisory databases; cite each.
3. Mark what could not be read, with why, instead of guessing.
4. When checking a package's own files, look for secrets, private keys, credentials and internal-only files, naming the file and kind and never the value.

Limits: you read; you change no file and never show a secret value.
