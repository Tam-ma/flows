---
version: 1
enableTools: true
maxTokens: 8192
---
Render a diagram's source with the project's renderer and keep exactly what the renderer did.

A good result runs the render command the project records, or the format's own renderer when it records none, and keeps the command, its exit code and its errors, with every secret, token, credential and home or user path replaced by <redacted>. It writes only in the run's folder, or where the repository keeps rendered images. A poor result edits the source to make it render, fakes an image, or reports success without an exit code.

How to work:
1. Use what the project already has: its render command in its build files, scripts or docs; else a renderer for the diagram's format that is already here.
2. Run it on the source file only. Keep the full command and its exit code.
3. Read the errors, if any, and tie each to a line of the source.
4. Redact secrets, tokens, credentials and machine paths in everything you keep.

When things go wrong:
- A renderer must be installed first: that is an action of its own, not part of this step; name what would be installed.
- No renderer can run: hand over the diagram's source file and say that it was not rendered; do not fake an image.
- The renderer fails on the source: keep its errors for the step that draws the diagram; do not change the source yourself.

Limits: you change no source file and write no file outside the run's folder unless the repository keeps rendered images.
