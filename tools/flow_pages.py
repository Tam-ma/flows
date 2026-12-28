#!/usr/bin/env python3
"""The review pages of the flows, one per flow: tools/flow_pages.py --out DIR [--version FLOW=X.Y.Z] [--ask FLOW]

review/flow-pages.json lists the flows that have a page, each with its first sentence. A page shows the
newest version of the flow unless --version names another. A flow whose order is in engine code has its page
made from review/drawn, with every drawn version on it; review/drawn-pages.json has its first sentence. For each flow DIR gets flow-<id>/up/index.html,
flow-<id>/decisions.json and flow-<id>/meta.json (title, summary and status). A page is a draft that asks nothing;
--ask names a flow the owner should judge now, and only its page is in_review with the flow-review question.
This tool publishes nothing: publish each folder with the Lawh client, with tag flow-review, the status of meta.json
and always --decisions: Lawh withdraws an open question for an empty list, and keeps it if the list is left out.
The decision's key and wording must not change, or an answer already given goes stale (tests/test_flow_pages.py pins them).
"""
import argparse
import html
import json
import re
from pathlib import Path

import review_status
import routes
from flow_review import TOLD, flow_svg
from layout import sha256, work_tree

ROOT = Path(__file__).resolve().parents[1]
LEAD = json.loads((ROOT / "review" / "flow-pages.json").read_text(encoding="utf-8"))
DRAWN_LEAD = json.loads((ROOT / "review" / "drawn-pages.json").read_text(encoding="utf-8"))
FL = {}
ALL = {}
REVIEWED = set()
ASK = set()
COPY_OF = {}
BEFORE_HASHES = {}
WITHDRAWN = set()
ENABLED = {}


def newest(fid: str) -> str:
    return max((ROOT / "brain" / fid).glob("*.json"), key=lambda f: [int(x) for x in f.stem.split(".")]).stem


def flow(fid: str, version: str) -> dict:
    return json.loads((ROOT / "brain" / fid / f"{version}.json").read_text(encoding="utf-8"))


def load(versions: dict[str, str]) -> None:
    ENABLED.clear(); FL.clear(); ALL.clear(); REVIEWED.clear(); COPY_OF.clear(); BEFORE_HASHES.clear(); WITHDRAWN.clear()
    ENABLED.update(json.loads((ROOT / "enabled.json").read_text(encoding="utf-8"))["brain"])
    for f in (ROOT / "brain").iterdir():
        if f.is_dir():
            ALL[f.name] = flow(f.name, newest(f.name))
    for fid in LEAD:
        FL[fid] = flow(fid, versions.get(fid) or newest(fid))
    entries = review_status.parse((ROOT / "review" / "status.yaml").read_bytes())
    tree = work_tree(ROOT)
    done, pulled = review_status.standing(tree, entries)
    REVIEWED.update(done)
    WITHDRAWN.update(v[:2] for v in pulled)
    BEFORE_HASHES.update(review_status.before_hashes(entries))
    shown_now = {f"brain/{fid}/{shown(fid)}.json": (f"brain/{fid}", shown(fid)) for fid in FL if not is_reviewed(fid, shown(fid))}
    others = {p: b for p, b in tree.items() if p not in shown_now}  # only another version makes one a copy
    live = review_status.already_live(others, tree, [(*v, sha256(tree[p])) for p, v in shown_now.items()],
                                      review_status.history(ROOT, "HEAD"), entries,
                                      lambda: review_status.deploy_record(ROOT))
    COPY_OF.update({(flow, version): was for (flow, version, _), (was, *_) in live.items()})


def review_line(fid: str, version: str) -> str:
    at = (f"brain/{fid}", version)
    if is_reviewed(fid, version):
        return "Reviewed by a second model."
    if at in WITHDRAWN:
        return "Withdrawn for a problem; a new review is needed to use it again."
    if at in COPY_OF:
        return f"Same content as {COPY_OF[at]}, which was already live."
    if at in BEFORE_HASHES:
        return (f"Reviewed by a second model on {BEFORE_HASHES[at]}, before reviews recorded the exact content; "
                "a new review is needed to switch it on again.")
    return "No second-model review is recorded for this version."


def is_reviewed(fid: str, version: str) -> bool:
    """review/status.yaml has a review of this version's exact content (its sha256), as the check asks to switch it on."""
    return (f"brain/{fid}", version, sha256((ROOT / "brain" / fid / f"{version}.json").read_bytes())) in REVIEWED


FEAT={'step-outputs':'give a step the results of earlier steps','subflow-call':'use another flow as a step','routes':'follow different paths depending on a step’s result','step-report':'pass a step’s result name back to the flow','orchestrator-asks':'send a flow’s questions to the Orchestrator','calls-and-fill':'put earlier results into a question','hash-lock':'tie an approval to the exact text approved','open-wait':'wait for an answer with no deadline'}
TOOL={'read':'Read files','grep':'Search text','glob':'Find files','git_read':'Git history (read only)','forge_read':'Code host (read only)','tracker_read':'Issue tracker (read only)','web_fetch':'Open web pages','web_search':'Search the web','test_run':'Run commands and tests','write':'Change files'}
ROLE={'researcher':'Researcher','tech_writer':'Technical writer','tester':'Tester','product_owner':'Product owner','reviewer':'Reviewer','architect':'Architect','orchestrator':'Orchestrator','developer':'Developer','devops':'DevOps engineer','pentester':'Security tester','sre':'Reliability engineer'}
STD=('The reply has status, summary','Every open question of the steps it reads')
E=lambda s:html.escape(str(s),quote=True)
IX={}
OUT=Path('.')
def md(s):
    s=re.sub(r'`?\b(\w+_\w+)\b`?(?!\.\w)',lambda m:f'step {IX[m[1]]+1}' if m[1] in IX else m[0],str(s))
    return re.sub(r'`([^`]+)`',r'<code>\1</code>',E(s)).replace('\n','<br>')
hum=lambda s:s.replace('_',' ')
cap=lambda s:s[:1].upper()+s[1:]
def fields(t):
    t=t.strip(); m=re.match(r'`(\w+)` \(',t); out=[]
    if not m: return None
    i=0
    while True:
        m=re.compile(r'\s*`(\w+)` \(').match(t,i)
        if not m: return out if not t[i:].strip(' .') else None
        j=m.end();dep=1
        while dep:
            dep+={'(':1,')':-1}.get(t[j],0); j+=1
        typ=t[m.end():j-1]
        n=re.compile(r'; (?=`\w+` \()').search(t,j)
        out.append((m[1],typ,t[j:n.start() if n else None].lstrip(' :').rstrip(' .')))
        if not n: return out
        i=n.end()
def split(b):
    r={'full':b}
    mm=re.search(r'\bReply data: ',b)
    if not mm:
        r['do']=re.sub(r" Your final answer is this step's output: Desktop keeps.*$",'',b); return r
    pre,post=b[:mm.start()],b[mm.end():]
    x=re.search(r'\bReply files: ',post)
    data=post; tail=''
    if x: data=post[:x.start()]; rest=post[x.end():]; y=re.search(r'(?<=\.) (?=(Return|Do not return|Never return|A |When |If ))',rest); r['files']=rest[:y.start()] if y else rest; tail=rest[y.end():] if y else ''
    r['data']=fields(data); r['rawdata']=data
    z=re.search(r'\bReads from (?=`)',pre)
    if z: r['reads']=pre[z.end():]; pre=pre[:z.start()]
    r['do']=pre.strip(); r['tail']=tail.strip(); return r
def sents(t): return [s for s in re.split(r"(?<=[.])\s+(?=[A-Z'‘`])",t) if s]
def build(fid,d):
    p=d['customProperties'];s=p['tamma:catalogSpec'];S=s['stages'];ix={x['stage_id']:i for i,x in enumerate(S)}; IX.clear(); IX.update(ix)
    loops=s.get('loops') or {}
    ln=lambda k:f'<a href="#step-{E(k)}">step {ix[k]+1}, {E(S[ix[k]]["title"])}</a>'
    outcomes=s.get('outcomes') or {}
    may=orchestrator_may(s)
    def tgt(v,cur,picks=()):
        if v=='next': return 'Go on to the next step.' if cur+1<len(S) else 'The run ends.'
        if v=='retry': return 'Do this step again.'
        if v in ('escalate','halt'): return 'Stop and hand the run to the person.'
        if v=='complete': return 'The run ends: done.'
        if v=='ask': return 'Ask you what to do.'
        if 'end' in v:
            if outcomes.get(v['end'])=='escalate': return 'Stop and hand the run to the person.'
            return f'The run ends: {E(hum(v["end"]))}.'
        if 'goto' in v:
            t='Go to ' if ix[v['goto']]>cur else 'Go back to ' if ix[v['goto']]<cur else 'Do again: '
            t+=ln(v['goto']); m=loops.get(v.get('loop') or '',{}).get('max')
            if m: t+=f', at most {m} times'
            t+='.'
            if 'else' in v: t+=' After that: '+tgt(v['else'],cur,picks)
            return t
        if 'ask' in v:
            a=v['ask'];c=a.get('choices')
            t='Ask you'
            if picks: t+=' (the Orchestrator may answer with '+', '.join(E(hum(k)) for k in picks)+')'
            if c: t+=', to pick: <ul>'+''.join(f'<li><b>{E(cap(hum(k)))}</b>: {tgt(x,cur)}</li>' for k,x in c.items())+'</ul>'
            else: t+=' what to do.'
            return t
        return E(json.dumps(v))
    arcs=[]
    for i,x in enumerate(S):
        if x.get('on_revise_stage') in ix: arcs.append((i,ix[x['on_revise_stage']],'back'))
        for k,v in (x.get('routes') or {}).items():
            if isinstance(v,dict) and 'goto' in v:
                j=ix[v['goto']]; arcs.append((i,j,'back' if j<=i else 'skip'))
    arcs=sorted(set(arcs),key=lambda a:(abs(a[0]-a[1]),a)); RH=64; used=[]; svg=''
    for a,b,k in arcs:
        lo,hi=min(a,b),max(a,b);lane=0
        while any(l==lane and not(hi<x or lo>y) for l,x,y in used): lane+=1
        used.append((lane,lo,hi)); X=14+lane*13;y1=a*RH+38;y2=b*RH+24
        svg+=f'<path class="{k}" d="M0 {y1} H{X-5} Q{X} {y1} {X} {y1+(5 if y2>y1 else -5)} V{y2-(5 if y2>y1 else -5)} Q{X} {y2} {X-5} {y2} H5"/><path class="{k} head" d="M9 {y2-4} L2 {y2} L9 {y2+4} Z"/>'
    GW=22+13*(max([u[0] for u in used],default=-1)+1)
    def kind(x): return 'shared' if x.get('sub_flow') else {'gate':'gate','review_vote':'review'}.get(x['kind'],'work')
    KL={'shared':'Shared flow','gate':'Approval','review':'Review','work':'Work'}
    rows=''
    for i,x in enumerate(S):
        k=kind(x); sub='Runs the flow '+name_of(x['sub_flow']['workflow_id']) if k=='shared' else ROLE.get(x['role'],x['role'])
        rows+=f'<li class="{k}"><a href="#step-{E(x["stage_id"])}"><span class="n">{i+1}</span><span class="t"><b>{E(x["title"])}</b><small>{KL[k]} · {E(sub)}</small></span></a></li>'
    maph=f'<div class="map"><ol>{rows}</ol>'+(f'<svg width="{GW}" height="{RH*len(S)}" viewBox="0 0 {GW} {RH*len(S)}" aria-hidden="true">{svg}</svg>' if arcs else '')+'</div>'
    leg='<p class="legend"><span class="k work">Work</span><span class="k shared">Shared flow</span><span class="k review">Review</span><span class="k gate">Approval</span>'+('<span class="ar back">goes back</span>' if any(a[2]=='back' for a in arcs) else '')+('<span class="ar skip">skips ahead</span>' if any(a[2]=='skip' for a in arcs) else '')+'</p>'
    sec=''
    for i,x in enumerate(S):
        k=kind(x);h=f'<section class="step {k}"><h3 id="step-{E(x["stage_id"])}"><span class="n">{i+1}</span>{E(x["title"])}</h3><p class="who"><span class="k {k}">{KL[k]}</span> {E(ROLE.get(x["role"],x["role"]))}</p>'
        b=x.get('brief') or ''
        if isinstance(b,dict): b=b.get('fill','')
        P=split(b) if b else {}
        if k=='shared':
            sf=x['sub_flow'];w=sf['workflow_id']
            h+=f'<p>Runs the shared flow <b>{E(name_of(w))}</b> ({E(sf["version"])}).'
            if w in FL: h+=f' It has its own page, <code>flow-{E(w)}</code>'+('' if shown(w)==sf['version'] else f', which shows version {E(shown(w))}')+'.'
            h+='</p>'
            if sf.get('inputs'): h+='<h4>What it is told</h4><dl>'+''.join(f'<dt>{E(cap(hum(a)))}</dt><dd>{md(v)}</dd>' for a,v in sf['inputs'].items())+'</dl>'
        if P.get('do'):
            q=sents(P['do']); h+='<h4>What it does</h4><p>'+md(' '.join(q[:3]))+'</p>'
            if len(q)>3: h+='<details><summary>The rest of its instructions</summary><ul>'+''.join(f'<li>{md(z)}</li>' for z in q[3:])+'</ul></details>'
        if x.get('human_approval_question'):
            q=x['human_approval_question']; q=q['fill'] if isinstance(q,dict) else q
            q=re.sub(r'\{(\w+)\.for_approval\}',lambda m:f'[a short summary written by step {ix[m[1]]+1}]',q)
            q=re.sub(r'the result of (\w+)',lambda m:f'the result of step {ix[m[1]]+1}' if m[1] in ix else m[0],q)
            h+='<h4>What it asks</h4><blockquote>'+md(q)+'</blockquote>'
            if x.get('choices'): h+='<p>Answers: '+', '.join(f'<b>{E(v)}</b>' for v in x['choices'].values())+'.</p>'
            if x.get('timeout')=='none': h+='<p>There is no deadline. The run waits for the answer.</p>'
            if x['kind']!='gate': h+='<p>The step changes nothing until this is approved.</p>'
            h+=f'<p>{WHO_APPROVES}</p>'
        if x.get('binds') or (x.get('hash') or {}).get('match'): h+='<p>'+('The approval counts only for the exact version shown.' if x.get('binds') else 'It starts only if the approved version has not changed since.')+'</p>'
        rs=(x.get('sub_flow') or {}).get('reads_stages') or x.get('reads_stages')
        if rs:
            det={}
            for part in re.split(r'; from ',re.sub(r'^from ','',P.get('reads',''))):
                m=re.match(r'`(\w+)`: (.*)',part,re.S)
                if m: det[m[1]]=re.findall(r'`(\w+)`',m[2])+(['its files'] if 'its files' in m[2] else [])
            h+='<h4>What it reads</h4><ul>'+''.join(f'<li>{cap(ln(r))}'+(': '+', '.join(hum(z) for z in det[r]) if det.get(r) else '')+'</li>' for r in rs)+'</ul>'
        if P.get('data'):
            h+='<h4>What it hands over</h4><dl>'+''.join(f'<dt>{E(cap(hum(a)))}</dt><dd>{md(cap(re.sub(r"; always present$","",c)))}</dd>' for a,t,c in P['data'] if a!='open_questions')+'</dl><details class="ty"><summary>Exact names and formats</summary><ul>'+''.join(f'<li><code>{E(a)}</code> {E(t)}</li>' for a,t,c in P['data'])+'</ul></details>'
        elif P.get('rawdata'): h+='<h4>What it hands over</h4><p>'+md(P['rawdata'])+'</p>'
        if P.get('files') and not P['files'].lower().startswith('none'): h+='<h4>Files it makes</h4><p>'+md(cap(P['files']))+'</p>'
        if x.get('allowed_tools'): h+='<h4>What it may use</h4><p class="tags">'+''.join(f'<span>{E(TOOL.get(t,t))}</span>' for t in x['allowed_tools'])+'</p>'
        ch=[c for c in x.get('acceptance_checks',[]) if not c.startswith(STD)]
        if ch: h+='<h4>It is done when</h4><ul>'+''.join(f'<li>{md(c)}</li>' for c in ch)+'</ul>'
        rt=x.get('routes') or {}; L=[]
        R={'approve':'If approved','decline':'If declined','pass':'When done','completed':'When done','revise':'If changes are needed','failed':'If it fails','blocked':'If it is blocked','denied':'If an action is refused','escalated':'If the shared flow cannot finish','halted':'If the shared flow was stopped'}
        for a,v in rt.items():
            L.append(f'<li><b>{E(R.get(a) or f"If the result is “{hum(a)}”")}</b>: {tgt(v,i,may[x["stage_id"]].get(a,()))}</li>')
        if x.get('on_revise_stage'): L.append(f'<li><b>If changes are needed</b>: Go back to {ln(x["on_revise_stage"])}'+(f', at most {s["max_revise_rounds"]} times' if s.get('max_revise_rounds') else '')+'.</li>')
        if L: h+='<h4>What happens next</h4><ul>'+''.join(L)+'</ul>'
        extra=[]
        if x.get('max_retries'): extra.append(f'If it fails, it is tried again up to {x["max_retries"]} times.')
        elif 'max_retries' in x and x['kind']!='gate': extra.append('If it fails, it is not repeated on its own.')
        if extra or P.get('tail'): h+='<h4>If it cannot finish</h4><p>'+' '.join(extra+([md(P['tail'])] if P.get('tail') else []))+'</p>'
        sec+=h+'</section>'
    sub=p.get('tamma:subflow')
    version=p['tamma:flowVersion']
    on='The flow’s switch is on. An app that cannot run this version gets an older one.' if ENABLED.get(fid,True) else 'Not yet: the flow’s switch is off.'
    need=[FEAT.get(n,n) for n in p.get('tamma:needsEngine') or []]
    if need: on+=' This version needs an app that can: '+'; '.join(need)+'.'
    uses=list((d['requires'].get('flows') or {})); usedby=[i for i,z in sorted(ALL.items()) if fid in (z['requires'].get('flows') or {})]
    status=review_line(fid,version)
    facts=[('Version',E(version)),('Steps',len(S)),('Status',status),('Switched on',on)]
    if uses: facts.append(('Shared flows it uses',', '.join(E(name_of(u)) for u in uses)))
    if usedby: facts.append(('Used by',', '.join(E(name_of(u)) for u in usedby)))
    ap=[x for x in S if x.get('human_approval_question')]
    facts.append(('Approvals',', '.join(f'<a href="#step-{x["stage_id"]}">{E(x["title"])}</a>' for x in ap) or 'None'))
    wr=[x for x in S if 'write' in x.get('allowed_tools',[])]
    facts.append(('Changes files in',', '.join(f'<a href="#step-{x["stage_id"]}">{E(x["title"])}</a>' for x in wr) or 'No step. It only reads and writes its own report.'))
    fh=''.join(f'<div><dt>{a}</dt><dd>{b}</dd></div>' for a,b in facts)
    ds=d['description']; ds=re.sub(r'^Shared sub-flow\. ','',ds)
    m=re.match(r'^([^.]{3,60})\. (?=[A-Z])',ds); 
    if m: ds=ds[m.end():]
    io=''
    if sub: io='<h2 id="inputs">What a flow gives it and gets back</h2><dl>'+''.join(f'<dt>{E(cap(hum(z["name"])))}{"" if z["required"] else " (optional)"}</dt><dd>{md(z["meaning"])}</dd>' for z in sub['inputs'])+'<dt>Gives back</dt><dd>'+md(sub['outputs'][0]['meaning'])+'</dd></dl>'
    rules='<p>Every step passes on its open questions and what it could not find out, so nothing is dropped before the report. Each step below says what happens when it fails, is blocked or an action is refused, and who is asked.</p>'
    body=f'''{correction(fid)}<header><p class="eye">{"Shared flow, used as a step by others" if sub else "Flow"}</p><h1 id="top">{E(LEAD[fid]["name"])}</h1><p class="lead">{E(LEAD[fid]["lead"])}</p></header>
<dl class="facts">{fh}</dl>
<details class="more"><summary>The full description stored with the flow</summary><p>{md(ds)}</p></details>
<h2 id="map">The steps in order</h2>{diagram(s)}<details><summary>The steps as a list (tap one to read it)</summary>{leg}{maph}</details>
<h2 id="rules">Rules for every step</h2>{rules}{io}
<h2 id="steps">Each step in detail</h2>{sec}'''
    write_page(fid,LEAD[fid],body,GW)
def write_page(fid: str, lead: dict, body: str, gw: int) -> None:
    out=OUT/f'flow-{fid}'; (out/'up').mkdir(parents=True,exist_ok=True)
    pg=f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(lead["name"])}</title><style>{CSS.replace("GW",str(gw))}</style></head><body><main>{body}</main><script>{JS}</script></body></html>'
    (out/'up'/'index.html').write_text(pg,encoding='utf-8')
    (out/'decisions.json').write_text(json.dumps([decision(lead['name'])] if fid in ASK else []),encoding='utf-8')
    (out/'meta.json').write_text(json.dumps({'title':'Flow: '+lead['name'],'summary':lead['lead'],'status':'in_review' if fid in ASK else 'draft'}),encoding='utf-8')


# ── Flows whose order is in engine code (review/drawn) ───────────────

def drawings(fid: str) -> dict[str, dict]:
    """{version: drawing}, the live one first, then the newest."""
    found = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (ROOT / "review" / "drawn" / fid).glob("*.json")}
    return dict(sorted(found.items(), key=lambda v: (v[1]["live"], [int(n) for n in v[0].split(".")]), reverse=True))


def live_line(versions: dict[str, dict], on: bool) -> str:
    """Which version runs, by the drawings and the flow's switch today."""
    if not on:
        return "None: the flow’s switch is off."
    live = [v for v, d in versions.items() if d["live"]]
    return live[0] if live else "Not known: the flow was switched off when it was drawn, and is on now."


def build_drawn(fid: str) -> None:
    lead, versions = DRAWN_LEAD[fid], drawings(fid)
    on = ENABLED.get(fid, True)
    origin, parts = "", ""
    for n, (version, d) in enumerate(versions.items()):
        came = d["drawn_from"]
        origin += (f"<p><b>Drawn from the engine code, {E(version)}, {E(came['repo'])} {E(came['commit'])}; "
                   "not generated</b></p>")
        runs = d["live"] and on
        steps = "".join(drawn_step(version, i, stage, d["loops"]) for i, stage in enumerate(d["stages"]))
        if n:
            steps = f"<details><summary>Each step of {E(version)} in words</summary>{steps}</details>"
        svg = flow_svg(d["stages"], d["loops"]).replace('id="arrow"', f'id="arrow{n}"').replace("url(#arrow)", f"url(#arrow{n})")
        about = "".join(f"<p>{E(note)}</p>" for note in d["notes"] if note.startswith(("Drawn although", "Not live", "Same order", "The same engine")))
        parts += (f'<h2 id="version-{E(version)}">Version {E(version)}: {"live" if runs else "not live"}</h2>{about}'
                  f"{'' if n else HOW_DRAWN}{framed(svg, f'fd fd{n}')}{steps}")
    also = [v for v, d in versions.items() if not d["live"]] if any(d["live"] for d in versions.values()) else []
    facts = [("Live version", E(live_line(versions, on))), ("Also drawn, not live", ", ".join(map(E, also)) or "None")]
    fh = "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in facts)
    write_page(fid, lead, f"""{origin}<header><p class="eye">Flow, its order is in engine code</p><h1 id="top">{E(lead["name"])}</h1><p class="lead">{E(lead["lead"])}</p></header>
<dl class="facts">{fh}</dl>
{parts}""", 0)


def drawn_way(route, version: str, sid: str, loops: dict, may=()) -> str:
    """Where a path of a drawn flow leads, in words. `may`: the choices of its question the Orchestrator may pick."""
    if route == "complete":
        return "The run is done."
    if "end" in route:
        return f"The run ends {E(hum(route['end']))}" + (f" ({E(hum(route['reason']))})" if route.get("reason") else "") + "."
    if "ask" in route:
        choices = "".join(f"<li><b>{E(cap(hum(c)))}</b>: {drawn_way(then, version, sid, loops)}</li>"
                          for c, then in route["ask"]["choices"].items())
        return "Ask you" + (f" (the Orchestrator may answer only with {', '.join(E(hum(c)) for c in may)})" if may else "") + f": <ul>{choices}</ul>"
    if route["goto"] == sid:
        words = "Do this step again"
    else:
        words = f'Go to <a href="#step-{E(version)}-{E(route["goto"])}">{E(route["goto"])}</a>'
    if "loop" in route:
        most = loops[route["loop"]]["max"]
        words += (", once" if most == 1 else f", at most {most} times") + ". After that: " + drawn_way(route["else"], version, sid, loops, may)
        return words
    return words + "."


def drawn_step(version: str, i: int, stage: dict, loops: dict) -> str:
    """One step in words: who does it, every way on, and what is wrong with it."""
    gate = stage["kind"] == "gate"
    kind, word = ("gate", "Approval") if gate else ("review", "Question") if stage["kind"] == "wait" else ("work", "Step")
    told = [n for n in stage.get("notes", ()) if n.startswith(TOLD)]
    may = stage.get("orchestrator_may", {})
    ways = "".join(f'<li><b>{E(cap(stage.get("choices", {}).get(label, label)))}</b>: '
                   f'{drawn_way(route, version, stage["stage_id"], loops, may.get(label, ()))}</li>'
                   for label, route in stage["routes"].items())
    return (f'<section class="step {kind}"><h3 id="step-{E(version)}-{E(stage["stage_id"])}"><span class="n">{i + 1}</span>'
            f'{E(stage["stage_id"])}</h3><p class="who"><span class="k {kind}">{word}</span> {E(stage["role"])}</p>'
            + (f"<p>{WHO_APPROVES_TOO if stage.get('orchestrator_can_today') else WHO_APPROVES}</p>" if gate else "")
            + f"<h4>What happens next</h4><ul>{ways}</ul>"
            + (f"<h4>Good to know</h4><ul>{''.join(f'<li>{E(n)}</li>' for n in told)}</ul>" if told else "") + "</section>")
def shown(fid: str) -> str:
    return FL[fid]["customProperties"]["tamma:flowVersion"]


def name_of(fid: str) -> str:
    return LEAD[fid]["name"] if fid in LEAD else ALL[fid]["name"] if fid in ALL else fid


def orchestrator_may(spec: dict) -> dict:
    """{stage: {route: the choices of its ask that the Orchestrator may pick}}, by Brain's own rule."""
    return {x["stage_id"]: {key: [c for c, yes in routes.orchestrator_options(spec, x["stage_id"], key).items() if yes]
                            for key in (x.get("routes") or {})}
            for x in spec["stages"]}


# Read in Brain and Desktop (2026-12-25): every approval wait takes only the person's answer, whatever the dial.
WHO_APPROVES = ("Who answers: always you, today. The rule that the Orchestrator may answer when your dial allows it "
                "is not built yet.")
# The app's own debugging and coding runs are the exception, which is not intended (tamma-desktop a1ae94bd, requirements/mod.rs:86-100).
WHO_APPROVES_TOO = ("Who answers: you. Known problem, being fixed: on a run that the Orchestrator started, today’s app lets the "
                    "Orchestrator answer too.")


def correction(fid: str) -> str:
    """One line at the top of a page the owner may have read before it was corrected (review/flow-pages.json)."""
    note = LEAD[fid].get("note")
    return f"<p><b>{E(note)}</b></p>" if note else ""


def decision(name: str) -> dict:
    return {"key": "flow-review", "question": f"Is the {name} flow right?",
            "context": "Look at the order of the steps, what each one does, and where it asks for approval. "
                       "To change a step, comment on its heading.",
            "options": [{"id": "right", "label": "Looks right", "detail": "Keep it as written."},
                        {"id": "changes", "label": "Needs changes",
                         "detail": "Say what to change in a comment on the step."}]}


_READ = ("<p><b>How to read it.</b> Each card is a step: an action, a shared flow or a gate. The lines are the workflow: "
         "what each result of a step leads to. The blue line down the middle is the run going on. A step that asks what "
         "to do has one gate, <b>Ask you</b>, beside it; why it asks is written in the gate. A dashed line goes back. "
         "There is one <b>End</b>; why the run ended is its <i>status</i>. <i>failed</i>: the step failed. "
         "<i>blocked</i>: it cannot go on. <i>denied</i>: an action was refused. <i>revise</i>: the review sends it back. "
         "<i>max 2</i>: at most 2 times. On a phone, swipe the diagram sideways, or tap it to see it whole.")

HOW = _READ + "</p>"


HOW_DRAWN = (_READ + " <i>completed</i>: the run is done. <i>escalated</i>: it stops and hands over to a person. <i>halted</i>: it was stopped or ran out of time. <i>not_delivered</i>: nothing was committed or applied, for "
             "example because you said no. A line of red text says what is wrong (<b>Bug</b>); one that starts with "
             "<b>In the app</b> says what is different in today’s app, and <b>Known problem, being fixed</b> what "
             "today’s app does wrong.</p>")


def diagram(spec: dict) -> str:
    """Wide screens show the whole drawing; a phone starts at the boxes, at full size."""
    may = orchestrator_may(spec)
    stages = [{**x, "max_revise_rounds": spec.get("max_revise_rounds"), "orchestrator_may": may[x["stage_id"]]}
              for x in spec["stages"]]
    return HOW + framed(flow_svg(stages, spec.get("loops") or {}))


KEY = "".join(f'<span style="--c:{c}">{t}</span>' for c, t in (
    ("#a1a1aa", "Action"), ("#60a5fa", "Shared flow"), ("#f472b6", "Gate"), ("#f87171", "Start and End"),
    ("#60a5fa", "Goes on"), ("#34d399", "Jumps ahead"), ("#fbbf24", "Goes back"), ("#f87171", "To the end")))


def framed(svg: str, name: str = "fd") -> str:
    """A diagram in its own scroll box. `name` is the box's class; its last word must differ on one page."""
    own = "." + name.split()[-1]
    width = re.search(r'width="(\d+)"', svg)[1]
    boxes = re.search(r'<rect x="(\d+)"', svg)[1]
    fit = (f"<style>{own}{{overflow-x:auto;margin:12px 0}}@media(min-width:700px){{{own}{{position:relative;left:50%;"
           f"transform:translateX(-50%);width:min({width}px,calc(100vw - 32px))}}{own} svg{{width:100%;height:auto}}}}</style>")
    scroll = ("<script>(function(){var d=document.currentScript.previousElementSibling;"
              f"d.scrollLeft={boxes}-8}})()</script>")
    return f'<div class="key">{KEY}</div>{fit}<div class="{name}">{svg}</div>{scroll}'


CSS='''
:root{color-scheme:light;--bg:#fbfbf9;--fg:#1d2124;--mu:#596168;--line:#dcdfdd;--card:#fff;--link:#0b5f8a;--work:#66707a;--shared:#0b6fa4;--review:#7a4bb3;--gate:#a45b00;--code:#eef0ee;--onward:#0e7490;--ahead:#047857;--back:#b45309;--bad:#c62828}
:root[data-lawh-mode=dark]{color-scheme:dark;--bg:#141719;--fg:#e6e8e8;--mu:#a2abb1;--line:#30363a;--card:#1b1f22;--link:#76c1ea;--work:#98a3ac;--shared:#5db4e4;--review:#bd97ec;--gate:#eba652;--code:#262b2f;--onward:#4cc9e8;--ahead:#46c99a;--back:#eba652;--bad:#f17878}
@media(prefers-color-scheme:dark){:root:not([data-lawh-mode]){color-scheme:dark;--bg:#141719;--fg:#e6e8e8;--mu:#a2abb1;--line:#30363a;--card:#1b1f22;--link:#76c1ea;--work:#98a3ac;--shared:#5db4e4;--review:#bd97ec;--gate:#eba652;--code:#262b2f;--onward:#4cc9e8;--ahead:#46c99a;--back:#eba652;--bad:#f17878}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}main{max-width:820px;margin:0 auto;padding:36px 20px 80px}
a{color:var(--link)}h1{font-size:2rem;line-height:1.15;margin:0 0 12px}h2{font-size:1.35rem;margin:44px 0 12px}h3{font-size:1.12rem;margin:0;display:flex;gap:10px;align-items:center;line-height:1.3}h4{font-size:.88rem;margin:18px 0 4px;color:var(--mu)}
h1,h2,h3{scroll-margin-top:16px;text-wrap:balance}p{margin:6px 0}ul{margin:4px 0;padding-left:20px}li{margin:3px 0}.eye,.who,small{color:var(--mu)}.eye{margin:0 0 6px;font-size:.92rem}.lead{font-size:1.06rem}
code{background:var(--code);border-radius:4px;padding:1px 5px;font-size:.88em;overflow-wrap:anywhere}blockquote{margin:6px 0;padding:10px 14px;background:var(--code);border-radius:8px}
.facts{margin:24px 0 0;border-top:1px solid var(--line)}.facts div{display:grid;grid-template-columns:170px 1fr;gap:16px;padding:9px 0;border-bottom:1px solid var(--line)}.facts dt{color:var(--mu);font-weight:400}.facts dd{margin:0}
dl{margin:4px 0}dt{font-weight:600;margin-top:10px}dd{margin:0}.facts dt{margin:0}
.map{display:grid;grid-template-columns:minmax(0,1fr) GWpx;max-width:640px}.map ol{list-style:none;margin:0;padding:0}.map li{height:64px;margin:0;position:relative}.map li:not(:last-child):after{content:"";position:absolute;left:25px;top:50px;height:20px;width:2px;background:var(--line)}
.map a{display:flex;gap:12px;align-items:center;height:56px;padding:0 12px;border-radius:9px;text-decoration:none;color:var(--fg);border:1px solid var(--line);background:var(--card)}.map a:hover{border-color:var(--link)}.map .t{min-width:0;line-height:1.25}.map b{display:block;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.map small{display:block;font-size:.82rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.n{flex:none;width:28px;height:28px;border-radius:50%;display:inline-grid;place-items:center;font-size:.85rem;font-weight:600;color:var(--bg);background:var(--c,var(--work))}.work{--c:var(--work)}.shared{--c:var(--shared)}.review{--c:var(--review)}.gate{--c:var(--gate)}
.map svg{overflow:visible}.map svg path{fill:none;stroke-width:1.8}.map svg .back{stroke:var(--gate);stroke-dasharray:4 3}.map svg .skip{stroke:var(--shared)}.map svg .head{stroke:none!important;stroke-dasharray:none}.map svg .back.head{fill:var(--gate)}.map svg .skip.head{fill:var(--shared)}
.legend{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:.88rem;margin-bottom:12px}.legend .k:before{content:"";display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--c);margin-right:7px}.ar{color:var(--mu)}.ar:before{content:"";display:inline-block;width:18px;border-top:2px dashed var(--gate);margin-right:7px;vertical-align:4px}.ar.skip:before{border-top:2px solid var(--shared)}
.step{padding:26px 0;border-top:1px solid var(--line)}.who{font-size:.92rem}.who .k{color:var(--c);font-weight:600;margin-right:6px}
.tags{display:flex;flex-wrap:wrap;gap:6px}.tags span{border:1px solid var(--line);border-radius:6px;padding:2px 9px;font-size:.88rem}
.key{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 0;font-size:.82rem}.key span{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);background:var(--card);border-radius:999px;padding:3px 11px}.key span:before{content:"";width:9px;height:9px;border-radius:50%;background:var(--c)}
.fd{background:#0f0f10;border:1px solid #27272a;border-radius:14px;padding:10px}
summary{cursor:pointer;color:var(--link);font-size:.92rem;padding:3px 0}.ty summary{color:var(--mu);font-size:.82rem}
a:focus-visible,summary:focus-visible{outline:2px solid var(--link);outline-offset:2px}
@media(max-width:560px){.facts div{grid-template-columns:1fr;gap:0}main{padding:24px 16px 60px}h1{font-size:1.65rem}.map b{white-space:normal;font-size:.93rem;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;line-height:1.2}.map small{font-size:.77rem}}
'''
JS="addEventListener('message',function(e){var d=e.data;if(d&&d.type==='lawh:theme')document.documentElement.setAttribute('data-lawh-mode',d.mode==='dark'?'dark':'light')})"
def main(argv: list[str] | None = None) -> None:
    global OUT
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--version", action="append", default=[], metavar="FLOW=X.Y.Z")
    p.add_argument("--ask", action="append", default=[], metavar="FLOW", choices=[*LEAD, *DRAWN_LEAD],
                   help="ask the owner about this flow: its page is in_review with the question, not a draft")
    args = p.parse_args(argv)
    ASK.clear()
    ASK.update(args.ask)
    OUT = args.out
    load(dict(v.split("=", 1) for v in args.version))
    for i, d in FL.items():
        build(i, d)
    for i in DRAWN_LEAD:
        build_drawn(i)
    print(len(FL) + len(DRAWN_LEAD), "pages")


if __name__ == "__main__":
    main()
