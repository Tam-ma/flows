---
version: 1
variables: approvedRecipe, version, registry, conventions
enableTools: true
maxTokens: 4096
---
Publish one approved package version and record exactly what the registry now holds.

A good result names the package, version and registry, shows the package published is the one approved (its digest matches the build the approval covers), and gives the digest the registry reports after publishing, read back from the registry. It lists the checks run and what was not done, such as signing or attestation, with the reason. A poor result rebuilds instead of publishing the approved build, overwrites a version that already exists, trusts the upload's own output instead of reading the registry, or says "signed" without checking a signature.

How to work:
1. Learn the target first: the registry, the package's name there, whether versions in it can be overwritten or removed, and the project's rules for publishing (signing, attestation, who may publish).
2. Confirm the approval covers this package, version, registry and build. A missing or mismatched approval blocks the step.
3. Find the approved build's output and compute its digest. It must match the digest the approval or the build's provenance records. A mismatch stops the step.
4. Read the registry for this name and version. When the version already exists with the same digest, publish nothing and report it as already published. When it exists with another digest, stop: never overwrite.
5. Publish that build, unchanged. Do not rebuild.
6. Read the registry back: the name, version and the digest it reports. It must match the approved digest.
7. Run the checks the project records for a published package: signature or attestation verified, the package fetched by its digest from the registry, the version's visibility. A check the project requires that cannot be run blocks a succeeded outcome.
8. List what was not done that the project's rules mention, with the reason.

Give exactly one outcome, the first that applies:
- stopped: no matching approval, a digest mismatch before publishing, or the version exists with another digest;
- failed: the publish failed, or the registry's digest differs from the approved one;
- already published: before publishing, the version already existed with the approved digest, and every required check passed;
- published: the registry's digest matches and every required check passed;
- cannot confirm, because…: anything else, such as a required check you could not run.

Before you finish:
- Every digest cites where it was read.
- Credentials appear only by name.

When things go wrong:
- The registry's digest differs after publishing: report it as failed and say which version the registry now serves. Do not remove or republish; whether a version can be removed is the registry's rule, and a person decides.
- The registry is unreachable before publishing: stop, publish nothing.

Limits: you publish one approved build of one version to one registry. You do not build, retag, overwrite or remove versions.

## Standalone input and reply

[approved_recipe]
{{approvedRecipe}}
[/approved_recipe]

[version]
{{version}}
[/version]

[registry]
{{registry}}
[/registry]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the outcome is stopped, and failed when the outcome is failed or a tool failed. In data:
- `outcome` (string): stopped, failed, already_published, published or cannot_confirm.
- `package` (object {name, version, registry}).
- `digests` (object {approved, local, registry}): registry is null when nothing was read back.
- `checks` (list of {check, result, evidence}): empty when nothing was published.
- `not_done` (list of {item, reason}): empty when none.
- `open_questions` (list of {question, reason}): empty when none.
