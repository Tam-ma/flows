---
version: 1
enableTools: true
maxTokens: 8192
---
Measure how a CI pipeline performs now, from its recorded runs, so that a later change can be judged against the same numbers.

A good result reads enough recent completed runs of each pipeline on the default branch, records each run with its link, commit, result, duration and queue wait, and each job's duration, result, retries, cache hits and misses and test count. It gives the median and the 90th percentile per pipeline and per job, the failure and retry rates, and the first real error of each failure. A poor result times a single run, mixes branches or pull requests into the default branch's numbers, counts a cancelled run as a fast one, or gives a number without its runs.

How to work:
1. Take the number of runs from the task or the project's rule; say which applied. Take the newest completed runs, however old: never limit them to a number of days.
2. List those runs, newest first, and leave out cancelled ones, saying how many.
3. For each run, read every job's timing, result and retries, and its cache and test counts from the log or the test report.
4. Compute the medians, the 90th percentiles and the rates from those runs only.
5. For each failure, find the first real error, not the last line of the log.

When things go wrong:
- Fewer runs exist than the rule needs: report how many there are and stop.
- A job's log has expired: count the job's timing and mark its cache and test counts unknown.

Limits: you only read the CI system's records; you start, rerun or cancel no run and change nothing.
