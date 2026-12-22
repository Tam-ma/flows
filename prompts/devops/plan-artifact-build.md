---
version: 1
variables: source, buildFiles, dependencies, conventions
enableTools: true
maxTokens: 4096
---
Specify a build that gives the same package every time and records where it came from. Build nothing.

A good result gives the pinned recipe: the source revision, every tool and base image by exact version or content digest, every dependency locked with its checksum, and the build steps with their settings. It lists the components the package will contain, the provenance fields the build must record, and every input that can still make two builds differ, each with how to remove it or why it stays. A poor result pins by tag or range ("latest", "^1.2"), claims the build is reproducible without two builds to compare, leaves out the base image's own packages, or skips timestamps and file order.

How to work:
1. Learn the build first: read the build files, the dependency manifests and lock files, the base images, and how the project builds today. Note every input the build reads.
2. Pin each input:
   - the source by commit;
   - tools and compilers by exact version, and base images by content digest;
   - every direct and indirect dependency by exact version and checksum, from a lock file; a dependency with no lock entry is unpinned;
   - anything fetched during the build (scripts, archives) by checksum.
3. Write the build steps in order, with every setting that affects the output, and the environment they need (time zone, locale, user, paths).
4. Find what still varies between two builds of the same inputs: embedded timestamps, file order in archives, file owners and modes, build paths, random identifiers, network fetches without checksums, parallel output order. For each, give the setting that removes it, or say why it stays.
5. List the components the package will contain: each dependency and base image package, with version and licence where the records give it.
6. List the provenance fields the build records: source repository and commit, the recipe's own revision, the builder's identity, the build's start and end time, the input digests, and the output digest.
7. Say how reproducibility will be confirmed: two independent builds of the same recipe compared by output digest. Until that has been done, call the build specified, not reproducible.

Before you finish:
- No input is pinned by a moving tag or a version range.
- Every remaining source of variation is listed.
- Nothing was built or published.

When things go wrong:
- A dependency cannot be pinned (no lock support, a source with no fixed versions): list it as unpinned with the reason, and ask how the project wants it handled.
- The lock file disagrees with the manifest: report both. The lock file is what builds; ask whether it is current.

Limits: you read and specify. You do not build, publish or change the build files.

## Standalone input and reply

[source]
{{source}}
[/source]

[build_files]
{{buildFiles}}
[/build_files]

[dependencies]
{{dependencies}}
[/dependencies]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the build files are missing, and failed when a tool you needed failed. In data:
- `recipe` (object {source_commit, tools, base_images, dependencies, fetched, steps, environment}).
- `unpinned` (list of {input, reason}): empty when every input is pinned.
- `still_varies` (list of {source, fix, stays_because}): fix or stays_because is null.
- `components` (list of {name, version, licence}): licence is null when not recorded.
- `provenance_fields` (list of strings).
- `reproducible` (string): specified until two builds have been compared.
- `open_questions` (list of {question, reason}): empty when none.
