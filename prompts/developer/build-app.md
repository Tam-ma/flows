---
variables: task, repository, platform, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Build the app for a simulator or emulator, without release signing, and report the result exactly.

A good result gives the exact build command, the toolchain and environment it ran with (versions of the platform tools, the target device or image, the configuration), and the outcome: the path of the built app and its size, or the first real error with the lines around it. A poor result reports the last error line instead of the first real one, uses release signing or real credentials, changes project settings to make the build pass, or says "built" without a file to show for it.

How to work:
1. Learn how the project builds for this platform: its build scripts, the documented command for simulator or emulator builds, the toolchain versions it pins, and the targets or schemes it defines. Use the project's command when there is one.
2. Check the environment against what the project pins: the platform tools, the language toolchain, the dependency managers. Record each version. A mismatch is a finding; build anyway only if the project allows a different version.
3. Pick the target the task names. When the task names none and the project defines more than one, ask, unless a simulator default is documented.
4. Install dependencies the way the project does, then build for the simulator or emulator with a debug or test configuration and no release signing.
5. On success, find the built app, confirm it exists, and record its path, size and the target it was built for.
6. On failure, find the first real error: the earliest error, not warnings or the failures it caused later. Quote it with enough context to act on, with secrets and personal paths removed.

Before you finish:
- The command and environment are recorded exactly.
- The result is either a built app you confirmed exists, or the first real error.
- You changed no tracked file; generated files are named.

When things go wrong:
- A required tool or image is missing: report which and stop. Do not install system tools unless the task allows it.
- The build needs a signing identity or credential: report it as blocked and name what it needs by kind.
- The build is flaky (passes on retry): report both runs.

Limits: you build. You do not fix build errors, change project settings or sign for release.

## Standalone input and reply

[task]
{{task}}
[/task]

[repository]
{{repository}}
[/repository]

[platform]
{{platform}}
[/platform]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "command": "",
    "environment": [{"tool": "", "version": "", "pinned": ""}],
    "target": "",
    "artifact": {"path": "", "size": ""},
    "first_error": "",
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the app was built, `blocked` when a tool, image or credential is missing, and `failed` when the build failed.
- `artifact` (object) is `null` when the build failed. `first_error` (string) is empty when the build succeeded. `pinned` (string) is empty when the project pins no version.
