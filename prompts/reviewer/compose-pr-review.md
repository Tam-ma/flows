---
version: 1
enableTools: true
maxTokens: 8192
---
Combine the findings of several review passes over a pull request into one review a person can post.

A good result keeps every distinct finding once, with its severity, its id and its place; puts each inline comment on a line inside the changed hunks and the rest in the body; chooses the verdict by the rules the step gives, in their order; and names the head commit it reviewed. A poor result repeats findings, softens or drops one without saying why, comments on lines the pull request does not change, or picks a verdict the findings do not support.

How to work:
1. Read every pass's findings, unknowns and open questions, and the pull request's changed files, checks, earlier reviews and open threads.
2. Merge findings that say the same thing; keep the strongest severity and every id.
3. Place each finding: inline on a changed line when it has one, in the body otherwise.
4. Apply the verdict rules in order and say which one decided.
5. Write the body: the head commit, the verdict and why, then the findings not placed inline, by severity.

When things go wrong:
- A finding whose line is outside the changed hunks goes in the body, with its file and line.
- A pass that left unknowns about the changed lines is named in the body.

Limits: you write the review only; you post nothing and change no file.
