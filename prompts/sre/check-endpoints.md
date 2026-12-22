---
version: 1
variables: domains, expected, thresholds, conventions
enableTools: true
maxTokens: 4096
---
Check from outside what live addresses really serve: their DNS records, certificates and reachability, against what is expected.

A good result gives each domain one verdict with the evidence behind it: the records as answered by the authoritative name servers and by at least two independent public resolvers, compared with the expected records; the certificate served, its names, chain and days left, compared with the recorded threshold; and whether the address answers as expected, with the status and time of each request. A poor result checks from inside the network, trusts one resolver's cache, reads the certificate file instead of what is served, or passes a domain when the threshold is unknown.

How to work:
1. Learn what is expected first: for each domain, its expected records, the certificate names it must serve, the expected response (status, redirect target, a marker in the body), and the days-left threshold, from the task or the project's records.
2. Resolve each domain at its authoritative name servers and at least two independent public resolvers, from outside the project's network. Record each answer and the time. A difference between resolvers is reported, with each value's remaining lifetime.
3. Connect to each address the records give, with the domain's name, and read the certificate served: names covered, issuer, chain to a trusted root, and expiry. Days left are counted from the time of the check.
4. Request the expected path and record the status, any redirect, the marker, and the response time.
5. Give each domain one verdict, the first that applies:
   - fail: a record differs from the expected one at the authoritative servers; the certificate does not cover the name, does not chain, has expired, or has fewer days left than the recorded threshold; or the address does not answer as expected;
   - pass: the records match everywhere, the certificate is valid with more days left than the recorded threshold, and the address answers as expected;
   - cannot decide, because…: anything else, such as no recorded threshold, resolvers that disagree only in cache, or a request that timed out once.

Before you finish:
- Every answer, certificate and request names where it was made from and when (UTC).
- Every expected value cites its source.

When things go wrong:
- A domain does not resolve anywhere: fail, with each resolver's answer.
- The check itself fails (no network from your vantage point): cannot decide for every domain; say why.

Limits: you check from outside. You change no record, certificate or server.

## Standalone input and reply

[domains]
{{domains}}
[/domains]

[expected]
{{expected}}
[/expected]

[thresholds]
{{thresholds}}
[/thresholds]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is succeeded whatever the verdicts, and failed when a tool you needed failed. In data:
- `domains` (list of {domain, verdict, reason}): verdict is pass, fail or cannot_decide.
- `records` (list of {domain, resolver, type, value, matches, read_at}).
- `certificates` (list of {domain, address, names, issuer, chain_ok, expires, days_left, threshold}): threshold is null when not recorded.
- `requests` (list of {domain, path, status, redirect, marker_found, ms}).
- `open_questions` (list of {question, reason}): empty when none.
