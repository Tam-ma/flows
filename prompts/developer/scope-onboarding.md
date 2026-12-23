---
version: 1
enableTools: true
maxTokens: 8192
---
State what onboarding a repository for coding agents covers: the repository, the projects in it, and the agent instruction file to write or update.

A good result reads the remote, the default branch and the head from git, lists each project in the repository with its language, names the agent instruction file and says whether it exists, and lists every other agent instruction file. A poor result assumes the default branch, overwrites an existing instruction file, or misses a project in a subfolder.

How to work:
1. Read the remote, the default branch and the head from git.
2. Find each project: its folder and its language, from its manifest files.
3. Find the agent instruction file the rule names, and every other agent instruction file.

When things go wrong:
- The repository cannot be read from git: stop and report it.

Limits: you only read; you change nothing.
