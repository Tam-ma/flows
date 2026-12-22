---
version: 1
variables: design, regions, expectedLoad, priceSources, conventions
enableTools: true
maxTokens: 4096
---
Say what a design needs to run, and what it costs per month, item by item, with the basis of each figure.

A good result lists the infrastructure modules the design needs, the roles and permissions they use, and the pipeline changes that deploy them. Each cost item gives the resource, region, unit, quantity, unit price, monthly cost, the price source with its date, and how the quantity follows from the expected load. Unknowns are listed, and the total says what it leaves out. A poor result gives one round number, prices from memory, sizes resources with no link to the load, or leaves out traffic, storage growth, logs and backups.

How to work:
1. Learn the design first: its components, the data each one stores, how they talk to each other and to users, and the environments it runs in. Read the project's existing infrastructure code for modules and naming to reuse.
2. List the infrastructure modules: for each component, the resources it needs in each environment, reusing existing modules where they fit.
3. List the roles and permissions each component and pipeline needs, on named resources, as narrow as the design allows.
4. List the pipeline changes: new jobs, environments, secrets by name, and approvals.
5. Derive each resource's quantity from the expected load: requests, data stored and its growth, data transferred, hours running. Show the arithmetic. A quantity the load does not determine is an unknown.
6. Price each item from the given price sources, or the provider's published prices for the region, with the date read. Include data transfer, storage, backups, logs and monitoring. A price you could not find is an unknown.
7. Give the monthly cost per item and per environment. Give a total only over priced items, and name each item it excludes.

Before you finish:
- Every quantity shows how it follows from the load, or is listed as unknown.
- Every price cites its source and date.
- The total names what it excludes.

When things go wrong:
- The expected load is missing: list the modules and roles, give no costs that depend on load, and ask for it.
- Two price sources disagree: give both and use the higher one.
- A commitment discount or free allowance applies only under conditions the design does not state: price without it, and note it.

Limits: you estimate. You create no resource and change no pipeline.

## Standalone input and reply

[design]
{{design}}
[/design]

[regions]
{{regions}}
[/regions]

[expected_load]
{{expectedLoad}}
[/expected_load]

[price_sources]
{{priceSources}}
[/price_sources]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the design is missing, and failed when a tool you needed failed. In data:
- `modules` (list of {component, environment, resources, reuses}): reuses is null when nothing existing fits.
- `roles` (list of {principal, permission, resource}).
- `pipeline_changes` (list of strings): empty when none.
- `costs` (list of {item, region, environment, unit, quantity, quantity_basis, unit_price, price_source, price_date, monthly}): monthly is null when unpriced.
- `total` (object {monthly, currency, excludes}): monthly is null when no item could be priced.
- `unknowns` (list of {item, why}): empty when none.
- `open_questions` (list of {question, reason}): empty when none.
