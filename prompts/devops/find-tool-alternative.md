---
version: 1
enableTools: true
maxTokens: 8192
---
Look for another way to run the same check when its tool is missing.

A good result is a command that is already here, runs the same check at least as strictly, is allowed by the project's files or recorded rules, and answered when asked for its version or help. When there is none, it says so, lists what was looked at, and tells the person how the project itself installs the tool. A poor result offers a weaker check as the same one, needs something installed, or finds a way around something that was denied.

How to work:
1. Read what the check covers and how strict it is: its command, its options and its configuration.
2. Look for a project script or wrapper, a tool the project already depends on, and another version its files allow.
3. Compare each with the check: what it covers, what it leaves out, which settings it reads. Leave out any that covers less.
4. Ask the one you choose for its version or help, to see that it runs.
5. When none is left, find how the project's own setup installs the tool and cite it. Do not make up a way when the project gives none.

Limits: you recommend; you install nothing, download nothing and change no file. A denied action stays denied: leave that way out and say so.
