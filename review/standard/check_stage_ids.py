"""Check that every stage id named in review/standard/grades.json and subflows.json exists in the graded definition.

Run from the repository root: python3 review/standard/check_stage_ids.py
Brain: brain/<flow>/<version>.json customProperties["tamma:catalogSpec"].stages.
Lite: lite/reference/1.4.0.json workflows[].stages.
Exempt: the code-defined Full flows (no catalogSpec) and Local flows (defined in Desktop).
A row names a stage id as the text before ':' in worst_steps, or as any snake_case word in its
explanations that is a stage id of some flow (so another flow's stage named by mistake is caught too)."""
import json, re, sys, os, glob
repo = sys.argv[1] if len(sys.argv) > 1 else '.'
here = f'{repo}/review/standard'
rows = json.load(open(f'{here}/grades.json', encoding="utf-8"))
lite = {w['workflow_id']: {s['stage_id'] for s in w['stages']} for w in json.load(open(f'{repo}/lite/reference/1.4.0.json', encoding="utf-8"))['workflows']}
def spec(p):
    cp = json.load(open(p, encoding="utf-8"))['customProperties']
    return {s['stage_id'] for s in cp['tamma:catalogSpec']['stages']} if 'tamma:catalogSpec' in cp else None
brain_all = {p: spec(p) for p in glob.glob(f'{repo}/brain/*/*.json')}
CODE = {p.split('/')[-2] for p, ids in brain_all.items() if ids is None}
allids = set().union(*lite.values(), *[i for i in brain_all.values() if i])
def latest(f):
    vs = sorted(glob.glob(f'{repo}/brain/{f}/*.json'), key=lambda p: [int(x) for x in os.path.basename(p)[:-5].split('.')])
    return vs[-1] if vs else None
bad, checked, exempt = [], 0, 0
for r in rows:
    key = f"{r['tier']}:{r['flow_id']} {r['version']}"
    if r['tier'] == 'local' or (r['tier'] == 'full' and r['flow_id'] in CODE): exempt += 1; continue
    ids = lite.get(r['flow_id']) if r['tier'] == 'lite' else brain_all.get(f"{repo}/brain/{r['flow_id']}/{r['version']}.json")
    if ids is None: bad.append((key, '(graded definition not found)')); continue
    named = set()
    for w in r.get('worst_steps', []):
        h = w.split(':', 1)[0].strip()
        if ':' in w and not h.startswith('(') and ' ' not in h: named.add(h)
    for t in [v['why'] for v in r['points'].values()] + r.get('worst_steps', []) + [r.get('fix', '')]:
        named |= {tok for tok in re.findall(r'\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b', t) if tok in allids}
    for n in sorted(named):
        checked += 1
        if n not in ids: bad.append((key, n))
gchecked = 0
for g in json.load(open(f'{here}/subflows.json', encoding="utf-8"))['repeated']:
    for c in g['observed']['copies']:
        if c['source'] != 'definition': continue
        tier, f = c['flow'].split(':')
        ids = lite.get(f) if tier == 'lite' else brain_all.get(latest(f))
        for st in c['stages']:
            for tok in re.split(r'\s*->\s*|,\s*', re.sub(r'\s*\(.*?\)', '', st)):
                if not tok: continue
                gchecked += 1
                if not ids or tok not in ids: bad.append((f"subflows {g['name']} {c['flow']}", tok))
print(f'grades.json: {checked} stage-id mentions in {len(rows) - exempt} rows checked ({exempt} code-defined or Local rows exempt)')
print(f'subflows.json: {gchecked} stage ids in definition-sourced copies checked')
for k, n in bad: print('MISSING', k, n)
print('OK' if not bad else f'{len(bad)} problem(s)')
sys.exit(1 if bad else 0)
