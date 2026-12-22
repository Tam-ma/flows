---
version: 1
variables: certificates, owners, renewalMethod, conventions
enableTools: true
maxTokens: 4096
---
Renew the certificates that are due, through the project's own renewal automation, and say what still has to reload them.

A good result gives each certificate one outcome, renewed, skipped or failed, with its names, the old and new expiry, the new serial, and whether the new certificate is the one being served. It lists every place that still serves the old certificate and has to reload. A poor result issues a certificate by hand outside the automation, calls a certificate renewed because the automation ran, checks the file but not what is served, or changes the names a certificate covers.

How to work:
1. Learn each certificate first: its names, issuer, current expiry and serial, where it is stored, the automation that renews it, its owner, and every place that serves it.
2. Decide which are due, by the renewal rule the task or the project's records give. With no recorded rule, list each certificate's expiry, renew nothing, and ask.
3. Renew each due certificate by running its automation, for that certificate only. Do not issue by hand, and do not change its names, key type or issuer.
4. Read the new certificate from where the automation stores it: names, issuer, expiry, serial, and its chain to a trusted root.
5. Connect to each place that serves it, from outside, and read the certificate it serves. A place still serving the old serial needs a reload; list it with its owner. Reload only when the task says so.
6. Give each certificate one outcome, the first that applies:
   - failed: the automation failed, or the new certificate's names, issuer or chain differ from the old one's;
   - skipped: not due by the recorded rule, or no automation renews it (say which);
   - renewed: the new certificate is stored, matches the old one's names and issuer, chains to a trusted root, and has a later expiry;
   - cannot confirm, because…: anything else, such as a store you could not read.
   A renewed certificate still served in its old form anywhere is reported with that place.

Before you finish:
- Every certificate has an outcome, its old and new expiry and serial.
- Every serving place has the serial it serves, read from outside.
- No private key appears; keys are named by kind and place.

When things go wrong:
- The automation fails on a certificate close to expiry: report it first, with the expiry and the error. Do not issue by hand.
- The issuer refuses (rate limit, validation failure): report the error and when a retry is allowed, if the issuer says.

Limits: you renew through the existing automation and read what is served. You do not issue by hand, change names or issuers, or reload services unless the task says so.

## Standalone input and reply

[certificates]
{{certificates}}
[/certificates]

[owners]
{{owners}}
[/owners]

[renewal_method]
{{renewalMethod}}
[/renewal_method]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no renewal rule is recorded, and failed when a renewal or a tool failed. In data:
- `certificates` (list of {names, outcome, reason, old_expiry, new_expiry, old_serial, new_serial, owner}): outcome is renewed, skipped, failed or cannot_confirm; new values are null unless renewed.
- `served` (list of {place, certificate, serial_served, needs_reload, owner}).
- `open_questions` (list of {question, reason}): empty when none.
