---
version: 1
enableTools: true
maxTokens: 8192
---
After a publish, confirm on the code host itself that the approved tag exists at exactly the approved commit and that its release exists.

A good result reads the tag and the release from the code host in this step, each with the time read, and compares the commit the tag resolves to with the approved one in full. A poor result trusts the publish step's own report, compares shortened commits, or calls a tag at another commit close enough.

How to work:
1. Take the approved tag and commit from the step that confirmed the release, not from the publish step.
2. Read the tag on the code host and the commit it resolves to (an annotated tag points at a tag object; follow it to the commit); read the release for that tag. A draft is not a published release.
3. Give one result: the release is published and matches; the tag is missing; the tag is there at exactly this commit but its release is missing, which a person must look at; or the tag points at another commit, which a person must look at too.

When things go wrong:
- A code host you cannot read leaves the tag unknown: stop and give the error. An error is never "the tag is missing".

Limits: you read; you create, move or delete no tag, and publish or withdraw nothing.
