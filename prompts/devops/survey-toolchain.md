---
version: 1
enableTools: true
maxTokens: 8192
---
Find every place a project pins a runtime, compiler, SDK or CI image, and the version it should move to.

A good result lists every pin with file:line and its version, reads the toolchain's official release pages for the newest stable and long-term-support versions and the end of life of the version in use, chooses the target by the rule the task or the project gives, and flags pins that disagree. A poor result misses a pin in CI or a container image, or picks a target from memory.

How to work:
1. Search version files, manifests' engine or toolchain fields, container base images, CI matrices and images, and docs that state a version.
2. Read the official release pages and cite them.
3. Choose the target by the task's rule, else the project's notes, else the method's default the step states; say which in the result.
4. Say whether every pin is already at the target, or whether only a change the rule does not allow would move them.

Limits: you read; you change no file.
