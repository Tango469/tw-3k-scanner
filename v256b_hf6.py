"""Publish integrated retrospective V2.5.4 research after scanner; never mutate live inputs."""
import csv, datetime as dt, math, re, tempfile, os, shutil
from pathlib import Path
from collections import Counter, defaultdict
ROOT=Path(__file__).resolve().parent
FIELDS=['market','code','factor','value','observation_date','available_at','source']
COMP={'foreign_net_shares','trust_net_shares','dealer_net_shares'}
TZ=dt.timezone(dt.timedelta(hours=8))
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def write(p, rows, fields):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',dir=p.parent,delete=False) as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader(); w.writerows(rows); tmp=f.name
    os.replace(tmp,p)
def key(r): return tuple(r[k] for k in ('market','code','factor','observation_date'))
def valid(r,prices):
    m,c,f,d=key(r)
    try:
        day=dt.date.fromisoformat(d); at=dt.datetime.fromisoformat(r['available_at']); v=float(r['value'])
        return f in COMP and bool(re.fullmatch('[1-9][0-9]{3}',c)) and (m,c,d) in prices and math.isfinite(v) and v.is_integer() and at.tzinfo is not None and at.astimezone(TZ)>=dt.datetime.combine(day,dt.time(19),TZ)
    except (ValueError,TypeError,KeyError): return False
def merge(live,recovered,provenance,prices):
    counts=Counter(); index={}; prov={}
    for r in provenance:
        k=key(r)
        if k in prov and prov[k]!=r: raise ValueError('conflicting provenance '+str(k))
        prov[k]=r
    for r in live:
        k=key(r)
        if k in index and index[k]!=r: raise ValueError('conflicting live duplicate '+str(k))
        index[k]=r
    counts['live_rows']=len(index)
    seen={}
    for r in recovered:
        k=key(r); p=prov.get(k)
        if k in seen and seen[k]!=r: raise ValueError('conflicting recovered duplicate '+str(k))
        if k in seen: continue
        seen[k]=r
        if not valid(r,prices) or not p or any(p.get(f)!=r.get(f) for f in FIELDS) or not p.get('source_url') or not p.get('retrieved_at') or not p.get('availability_basis'):
            counts['rejected_recovered']+=1; continue
        if k in index:
            counts['live_overlap']+=1
            if float(index[k]['value'])!=float(r['value']): counts['value_conflicts']+=1
            continue
        index[k]=r; counts['added_recovered']+=1
    counts['integrated_rows']=len(index)
    return list(index.values()),counts

def run(root=ROOT):
    import v254_institutional as research
    root=Path(root); data=root/'data'/'factors'; docs=root/'docs'
    rows=read(root/'data'/'daily.csv'); events=read(docs/'trigger_tracking.csv')
    if not rows or not events: raise RuntimeError('missing prices/events')
    live=read(data/'factor_observations.csv'); rec=read(data/'hf3_recovered_observations.csv'); prov=read(data/'hf3_recovery_provenance.csv')
    if not live or not rec or not prov: raise RuntimeError('missing HF5 inputs; restore committed recovery files')
    prices={(r['market'],r['code'],r['date']) for r in rows}
    merged,counts=merge(live,rec,prov,prices)
    if counts['rejected_recovered']: raise RuntimeError(f'rejected recovered rows: {counts}; inspect provenance before publishing')
    sets=defaultdict(lambda:defaultdict(set)); universe=defaultdict(set)
    for m,c,d in prices:
        if d>='2026-10-16' and re.fullmatch('[1-9][0-9]{3}',c): universe[m,d].add(c)
    for r in merged:
        if valid(r,prices): sets[r['market'],r['observation_date']][r['factor']].add(r['code'])
    coverage=[]
    for (m,d),codes in sorted(universe.items()):
        n=len(set.intersection(*(sets[m,d][f] for f in COMP)) & codes)
        coverage.append(dict(market=m,date=d,price_stocks=len(codes),complete=n,status='present_not_full_verified' if n>=min(100,len(codes)) else 'unresolved'))
    counts['unresolved_days']=sum(r['status']=='unresolved' for r in coverage)
    old_data,old_doc=research.DATA,research.DOC
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp); inp=p/'input'; out=p/'output'
        write(inp/'factor_observations.csv',merged,FIELDS); write(out/'trigger_tracking.csv',events,list(events[0]))
        research.DATA=inp; research.DOC=out
        try: research.run(rows)
        finally: research.DATA=old_data; research.DOC=old_doc
        names=['v254_event_factors.csv','v254_factor_performance.csv','v254_quality_audit.csv']
        for name in names:
            if not (out/name).is_file() or not (docs/name).is_file(): raise RuntimeError('missing report '+name)
        for name in names:
            dest=docs/'hf6_integrated'/name; dest.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(out/name,dest)
    write(data/'hf6_integrated_observations.csv',merged,FIELDS)
    write(docs/'v256b_hf6_coverage.csv',coverage,['market','date','price_stocks','complete','status'])
    write(docs/'v256b_hf6_audit.csv',[{'check':k,'value':v} for k,v in sorted(counts.items())]+[{'check':'research_mode','value':'retrospective_assumed_availability_not_forward'},{'check':'v256b_policy_dependency','value':'no_direct_institutional_input_in_HF1_source'}],['check','value'])
    print('HF6 integrated retrospective:',dict(counts))
if __name__=='__main__': run()
