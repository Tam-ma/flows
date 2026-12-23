---
version: 1
enableTools: true
maxTokens: 8192
---
After a publish, confirm on the code host itself that the approved tag exists at exactly the approved commit and that its release exists.

A good result reads the tag and the release from the code host in this step, each with the time read, and compares the tag's commit with the approved one in full. A poor result trusts the publish step's own report, compares shortened commits, or calls a tag at another commit close enough.

How to work:
1. Take the approved tag and commit from the step that confirmed the release, not from the publish step.
2. Read the tag on the code host and the commit it points at; read the release for that tag.
3. Give one result: the release is there and matches (and whether it is to be deployed, as the release says); the tag is missing; the tag is there at exactly this commit but its release is missing, which a person must look at; or the tag points at another commit, which a person must look at too.

Limits: you read; you create, move or delete no tag, and publish or withdraw nothing.
