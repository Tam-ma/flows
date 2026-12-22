---
version: 1
variables: claims, commit, conventions
enableTools: true
maxTokens: 4096
---
Open every cited source again at the given commit, and keep only the claims that still hold.

A good result marks each claim confirmed (the cited line still shows it), moved (the claim holds, at a new line or file, given), dropped (the source no longer shows it, with what it shows now) or unverified (the source could not be opened, with why). It gives the counts of each. Every unknown is listed. A poor result checks a sample, confirms a claim because the file still exists, rewrites a claim to fit the new code without marking it, or checks at a different commit than the one given.

How to work:
1. Check out or read the repository at the exact commit given, and record it. When no commit is given, ask; do not use whatever is current.
2. For each claim, open the cited file at the cited line or range. Read enough around it to know what it does.
3. Mark it:
   - confirmed: the cited lines still show the claim as written;
   - moved: the lines changed place but the claim holds; give the new citation;
   - dropped: the code no longer shows the claim; say what it shows now. Do not reword the claim to fit;
   - unverified: the file is missing, unreadable, or the claim cannot be checked by reading; say why.
4. For a claim that cites a document or an outside page, open that source again too. If it has changed, compare the passage.
5. Count each mark. Check that the counts add up to the number of claims.

Before you finish:
- Every claim has a mark; none was sampled or skipped.
- Every moved claim has its new citation; every dropped claim says what is there now.
- The counts match the claims.

When things go wrong:
- The commit cannot be read: stop and say so; mark nothing.
- A citation has no line: open the file, and mark the claim moved with the line, or unverified.

Limits: you verify; you do not add claims, fix the code, or rewrite a claim's meaning.

## Standalone input and reply

[claims]
{{claims}}
[/claims]

[commit]
{{commit}}
[/commit]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "commit": "…",
    "claims": [{"id": "…", "result": "confirmed|moved|dropped|unverified", "citation": "…", "new_citation": "…", "note": "…"}],
    "counts": {"confirmed": 0, "moved": 0, "dropped": 0, "unverified": 0},
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every claim is marked; blocked when no commit is given; failed when the commit cannot be read.
- `commit`: string: the commit checked at.
- `claims`: list, one per input claim. `new_citation` only when moved; `note` says what is there now when dropped, or why when unverified.
- `counts`: object; the values add up to the number of claims.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
