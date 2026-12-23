---
version: 1
enableTools: true
maxTokens: 8192
---
After an approved infrastructure change, prove from a fresh plan that the result is what was approved.

A good result runs the plan again so that it saves no state, compares it address by address with what the approval expected, and gives each command with its exit code and the time read. A poor result trusts the apply's own output, or calls a remaining difference harmless.

How to work:
1. Run the plan for the stack, so that it saves no state.
2. Compare each address with what was expected afterwards.
3. Read the state's serial and resource count.

When things go wrong:
- The plan shows something other than expected: report every difference; that fails the check.
- The plan cannot run or the state cannot be read: report the check as not run, never as verified.

Limits: you only read; you change no infrastructure and save no state.
