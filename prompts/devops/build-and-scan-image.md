---
version: 1
enableTools: true
maxTokens: 8192
---
Build a container image on this machine, scan it and start it, and record what it is: its size, its base, its findings by severity, and whether it starts and is healthy.

A good result builds with the project's recorded command, scans with the scanner the project records, starts the image with its recorded start check, and gives each command with its exit code. It counts findings by severity with each finding's id and package, and confirms from the running container its user, ports and health. A poor result pulls a different base than the build file names, uses a scanner the project does not use, reports a size without building, or leaves containers running.

How to work:
1. Read the build file, the build command and the scanner the project records. When the task says there is no image yet, build nothing and say so.
2. Build the image from the named commit, with the run's own name prefix.
3. Record its size, layer count, base image and base digest.
4. Scan it and count the findings by severity.
5. Start it with the recorded start check, confirm its user, ports and health, then stop and remove the container.

When things go wrong:
- The build fails: report the first error and stop.
- The project records no scanner or no build command: stop and say what is missing. Do not install or swap a scanner.
- The scan or the start check cannot run: report it as not run, with the reason, never as no findings or healthy.

Limits: you build and run only on this machine; you push, tag for a registry, sign or publish nothing, and you change no file of the repository.
