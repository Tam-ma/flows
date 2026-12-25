# Grading define-acceptance-criteria.md on released Desktops

A change to `prompts/product_owner/define-acceptance-criteria.md` reaches Desktops that are already installed.
`grade.py` sends a version of it to a model the way a release does, reads the reply the way that release does, and says
what the person would lose.

| File | What it is |
|---|---|
| `<case>/case.json` | One made-up request with three questions: `r1q1` answered, `r1q2` left to Tamma ("No preference, use your judgment."), `r1q3` not answered. `expect` holds what the grade looks for. |
| `<case>/contract.<release>.txt` | Everything the release adds after the stored prompt for that case, written by the release's own code. |
| `grade.py` | Composes the input, runs the model, reads the reply and grades it. |
| `release_reader/` | The program that wrote the contracts: it links the release's own crates. |

There are two cases:

- **`bookings`**: cancelling a meeting-room booking. It has a known false alarm. Desktop compares words to find an asked
  item that a document leaves out, so an out-of-scope line such as "Restoring a cancelled booking" reads as dropping "When
  a booking is cancelled, the room is free". The release then sends a good reply back. That says nothing about the
  prompt, so do not compare two versions on "taken first time" here.
- **`loans`**: a mail that warns a borrower before a loan ends. It asks the same three kinds of question without that
  clash, so "taken first time" means more here.

## Run it

```bash
git show origin/main:prompts/product_owner/define-acceptance-criteria.md > /tmp/before.md
python3 tests/prompt_cases/requirements_write/grade.py run \
  --prompt before=/tmp/before.md --prompt after=prompts/product_owner/define-acceptance-criteria.md --out /tmp/replies
```

This calls the local `claude` with its own sign-in, three times per case, release and prompt (36 calls), and prints a
table and what broke. `--case` and `--release` pick fewer. A saved reply is never replaced: a second try needs a new
`--out`. `grade.py grade --out DIR` grades saved replies again, and `grade.py compose` prints an input. CI runs only the
offline parts (`tests/test_requirements_write_cases.py`).

## The grade

Each run gets two answers.

**Taken first time**: the release takes the reply. Otherwise it asks the model again with the reason, which this does
not do.

**Nothing lost**: in the document as the release reads it,

- a criterion or an assumption states every part of what the person answered, and none says the opposite;
- one states a decision on the point left to Tamma;
- neither question is asked again as an open point;
- the unanswered question is an open point, nothing decides it, and it is not put out of scope. A line that says it waits
  ("until the open point is settled") is not a decision;
- the reader dropped no `openPoints` or `assumptions` entry.

A document sent back for its asked items gets this second answer too, but it is then a grade of a draft: the release
discards that document and the next attempt starts over. It shows what the prompt made the model write, not what the
person would get.

**The patterns are a screen, not a judge.** They look for words in one line at a time, and a new way to say something can
pass or fail wrongly. Read the replies before you rely on a pass, and read the reply behind any failure. When a pattern
turns out wrong, add the sentence to `tests/test_requirements_write_cases.py` first, and grade every saved reply again.

## The releases

- **0.1.69** has this prompt built into the app and never reads the published one, so a merge here does not reach this
  step there. Its runs show what the published prompt would do.
- **0.1.70** reads the published prompt. Its contract differs from 0.1.69's (`personChecks`, the rule on what may stay
  open), and it cuts a prompt's `## Standalone input and reply` section. Assumptions are plain strings: an object is
  kept only by its `description`.
- **0.1.71** asks for assumptions as objects (`about`, `chose`, `keeps_existing`, `why`) and sends back one it cannot
  read. It leaves out keys it does not know.

The role's `_system.md` is part of the same message in all three. There is no system prompt of its own, so the model
also has Claude Code's.

## The model

Desktop has no default model for this step: the person ranks their accounts for each role, and work does not start
before that. The step routes as `planner`, which is `architect`. For it, the Roles page suggests `claude-fable-5-2`
first (when the person has a Claude account that lists it), and an unpinned turn of that role runs at `low` effort.
`grade.py` uses both by default; `--model` and `--effort` change them.

A real turn can also read the project's files. Here it has no tools and an empty folder, so the input also lacks the
line on the sandbox that a turn with tools gets.

The reader leaves out `personChecks`; `release_reader` has them. Only the step's first attempt is run.

## A new release

Copy `release_reader/` out of this repository, put the path of a tamma-desktop checkout at the release's tag in its
`Cargo.toml`, copy that checkout's `Cargo.lock` beside it, and build. Then:

```bash
release-reader compose loans/case.json _system.md define-acceptance-criteria.md   # the input
release-reader read loans/case.json reply.txt                                     # how the release reads a reply
```

`<case>/contract.<release>.txt` is the input from its first `## Tamma step contract` line on. Write one for each case, add the release to `RELEASES`,
and compare `grade.py compose` and `read` with this program: they have to give the same.
