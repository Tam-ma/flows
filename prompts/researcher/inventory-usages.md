---
version: 1
variables: target, repositories, conventions
enableTools: true
maxTokens: 8192
---
Find every use of an API, a dependency or a named setting across the repositories the task names, and show where a search cannot see.

A good result lists every use with its file and line, the kind of use (call, import, type reference, configuration key, environment variable, string reference) and the module it sits in, with counts per kind and per module. It lists every search run, and names the places a text search cannot reach: names built at run time, reflection, generated code, configuration outside the repository. A poor result greps one name and stops, counts a comment as a use, misses an alias or a re-export, or presents its count as complete without naming its blind spots.

How to work:
1. Learn the thing to find and all its names: the main name, aliases, re-exports, wrapper functions, old names, and for a setting its key in each configuration format and its environment variable. Find more names from the definition itself and from imports that rename it.
2. For each repository, record its commit. Search for every name, with searches that fit the language: import statements, qualified calls, configuration keys, string literals. Record each search and how many hits it returned.
3. Open each hit and classify it: a real use (of which kind), a definition, a test, a comment or a document. Only real uses and tests count as uses; list tests separately.
4. Follow wrappers: a function that calls the target makes its own callers indirect uses. List them, marked indirect.
5. Look for what a text search misses: names assembled from parts, dynamic imports or lookups by string, generated code, and configuration read from outside. Search for the parts and the lookup functions, and record each place you cannot resolve.
6. Count uses per kind and per module, so the counts can be recomputed from the list.

Before you finish:
- Every use has its repository, file, line, kind and module.
- Every name and every search is listed with its count.
- Every blind spot names its place and why it cannot be seen.

When things go wrong:
- A repository cannot be read: list it as not searched.
- Too many hits to open one by one: open every hit in source code; for vendored or generated files, give counts per file and say they were not opened.

Limits: you find and list; you do not change any use, judge which must change, or estimate the work.

## Standalone input and reply

[target]
{{target}}
[/target]

[repositories]
{{repositories}}
[/repositories]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "names": ["…"],
    "usages": [{"repository": "…", "commit": "…", "path": "…", "line": 0, "kind": "…", "module": "…", "indirect": false, "test": false}],
    "counts": {"by_kind": {"…": 0}, "by_module": {"…": 0}, "total": 0},
    "searches": [{"repository": "…", "query": "…", "count": 0}],
    "blind_spots": [{"place": "…", "why": "…"}],
    "not_searched": [{"repository": "…", "error": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every repository was searched, or tried; blocked when the thing to find is not named; failed when no repository could be read.
- `names`: list of every name searched. Never empty.
- `usages`: list. Empty when nothing uses it.
- `counts`: object, recomputable from `usages`.
- `searches`: list of every search run. Empty only when `status` is failed.
- `blind_spots`: list. Empty only when no dynamic lookup, generated code or outside configuration exists.
- `not_searched`: list. Empty when every repository was searched.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
