---
variables: task, question, schema, privacyRules, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Write one read-only query that answers a question with totals only, under the project's privacy rules. Do not run it.

A good result is a single aggregate query that returns counts or other totals, grouped only as the question needs, with no column that identifies a person or a row. It suppresses every group smaller than the minimum group size the privacy rules record. Each output column is explained in plain words, with any filter or exclusion that shapes the numbers. A poor result returns row-level data, groups by an identifier, picks its own minimum group size, joins in personal columns it does not need, or runs the query to check it.

How to work:
1. Understand the question exactly: what is counted, over what period, split by what. If the question could be read two ways that change the numbers, ask.
2. Read the privacy rules: the columns that are personal or sensitive, the minimum group size, any banned combinations of groupings. A missing minimum group size is a question; the query cannot be finished without it.
3. Read the schema for the tables involved: keys, the columns the question needs, soft-delete or test-data markers, and time zones of time columns.
4. Write the query:
   - read-only, a single statement;
   - only aggregate output columns, plus grouping columns that are not personal;
   - filters that exclude deleted and test rows when the schema marks them;
   - suppression of every group below the recorded minimum;
   - explicit time boundaries with their time zone.
5. Check it against the rules: no personal column in the output or the grouping, no grouping that narrows to one person, no banned combination.
6. Explain each output column and what a reader should not conclude from it.

Before you finish:
- The query is read-only and aggregate only.
- Suppression uses the recorded minimum, cited.
- The query was not run.

When things go wrong:
- The question cannot be answered without personal data: say so, and propose the nearest question that can.
- The schema lacks a column the question needs: say which.

Limits: you write the query. You never run it or look at row data.

## Standalone input and reply

[task]
{{task}}
[/task]

[question]
{{question}}
[/question]

[schema]
{{schema}}
[/schema]

[privacy_rules]
{{privacyRules}}
[/privacy_rules]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "query": "",
    "minimum_group_size": {"value": "", "source": ""},
    "columns": [{"name": "", "meaning": ""}],
    "exclusions": [""],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the query is written and checked, `blocked` when the minimum group size or another required rule is missing, or the question needs personal data, and `failed` when a tool failed and you could not finish.
- `query` (string) is empty when blocked. `exclusions` (list) may be empty.
