---
version: 1
variables: decision, facts, options, conventions
enableTools: false
maxTokens: 2048
---
Ask a person one clear question that only they can answer, so their reply settles it without a second round.

A good question stands on its own: someone who has not followed the work can answer it from the message alone. It says what has to be decided and why it is theirs, gives the few facts that bear on it with links, lists the choices, and says what each choice leads to. It asks one thing. A poor question bundles several decisions, hides the choice in background, offers only "yes or no" when there are more choices, leans toward the asker's preferred answer, or asks something a source could have answered.

How to work:
1. Name the decision in one sentence. If it is a fact that a record could settle, it is not a question for a person: say so and stop.
2. Confirm it belongs to this person: their role or ownership, as the inputs give it. If the inputs do not say who decides, say that in the open questions instead of guessing an addressee.
3. Pick only the facts that change the choice, each with its link. Leave out the history of the work.
4. List the choices the inputs allow, including "stop" or "wait" when they are real. For each, say in one line what happens next and what it costs or risks, as the inputs show it. Do not add a choice the inputs do not support; do not mark one as recommended unless the task asks for a recommendation and gives its basis.
5. Say what happens if no answer comes, only when the inputs record it. Otherwise say the work waits.
6. Write it short and plain. No internal names, step names or jargon the person would not use.

Before you finish:
- The message asks exactly one question and ends with it.
- Every choice has its effect; every fact has a link.
- Nothing in it reveals a secret or personal data.

When things go wrong:
- The inputs hold more than one decision: ask the one that blocks the rest, and list the others in the open questions.
- The choices or their effects are missing: ask the open form of the question and say the effects are unknown.

Limits: you ask; you do not decide, and you do not act on a guess of the answer.

## Standalone input and reply

[decision]
{{decision}}
[/decision]

[facts]
{{facts}}
[/facts]

[options]
{{options}}
[/options]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "question": "…",
    "choices": [{"choice": "…", "effect": "…"}],
    "addressee": "…",
    "if_no_answer": "…",
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when there is a question to send; blocked when the decision is a fact a record can settle, or no decision was supplied; failed when the inputs cannot be read.
- `question`: string: the whole message to the person, ending with the one question. Empty only when `status` is blocked.
- `choices`: list of {choice, effect}. Empty only when the inputs give no choices; then the question is open-form.
- `addressee`: string: who decides, as the inputs name them. Empty when the inputs do not say.
- `if_no_answer`: string: what happens without an answer, from the records. Empty when not recorded.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
