---
version: 1
variables: items, destinations, conventions
enableTools: true
maxTokens: 4096
---
Decide where each open item goes next: which kind of work, which issue, or which person handles it.

A good result gives every item exactly one destination from those the task allows, with the reason, and the exact hand-over: what the receiver gets and what they are asked to do. Items that need a person's decision go to a person, named by role or name from the inputs. A poor result routes by keyword, sends one item to two places, invents a destination, drops an item that fits nowhere, or quietly sends a risky item to automated work because a person is slow.

How to work:
1. Read each item: what it is, its severity and state, who raised it, and any decision already recorded on it.
2. Read the destinations the task allows and what each accepts: the kinds of item, the severities, and what each needs to start. Read the project's routing rules where they exist.
3. For each item, take the first that applies:
   - it needs a choice of product, priority, risk acceptance or spending: to a person, with the decision needed;
   - an existing open issue already covers it: to that issue, as an update, with the link;
   - a destination's recorded rule covers its kind and severity: there;
   - nothing covers it: to a person, saying no destination fits.
4. Never lower an item's severity to fit a destination. When the severity is missing, ask; until then route it as the most severe it could be.
5. Write the hand-over for each: the item with its evidence and links, what is asked, and any deadline the item or the rules record.
6. Check no item is routed twice and none is missing.

Before you finish:
- Every input item has exactly one destination and a reason.
- Every destination is one the task allows, or a person.
- Every hand-over is complete enough that the receiver need not read the source.

When things go wrong:
- Two rules point to different destinations: send it to a person and say which rules conflict.
- An item cannot be understood from the inputs: send it back to whoever raised it, as an open question.

Limits: you route; you do not start the work, fix the item, close it, or change its severity.

## Standalone input and reply

[items]
{{items}}
[/items]

[destinations]
{{destinations}}
[/destinations]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "targets": [{"item": "…", "destination": "…", "kind": "work|issue|person", "reason": "…", "rule": "…", "hand_over": "…"}],
    "needs_person": ["…"],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every item is routed, including to a person; blocked when no destinations are given; failed when the items cannot be read.
- `targets`: list, one per input item. `rule` is empty when no recorded rule applied. Empty only when there are no items.
- `needs_person`: list of item ids routed to a person. Empty when none.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
