"""Separate historical reconstruction; never modifies live scanner reports/factors."""
import html, json, urllib.request
import csv, datetime as dt, math, re, os, time, tempfile
from pathlib import Path
from urllib.parse import urlencode
from collections import defaultdict
import v252_collect as base
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'/'factors'; DOC=ROOT/'docs'; SHADOW=DOC/'hf4_reconstructed'
COMP=('foreign_net_shares','trust_net_shares','dealer_net_shares')
START='2026-10-16'; TZ=dt.timezone(dt.timedelta(hours=8))

def read(p):
    if not p.exists(): return []
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))

def write(p, rows, fields):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',dir=p.parent,delete=False) as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader(); w.writerows(rows); tmp=f.name
    os.replace(tmp,p)

def key(r): return tuple(r[k] for k in ('market','code','factor','observation_date'))
def canon(s): return re.sub(r'[^a-z0-9\u4e00-\u9fff]','',re.sub(r'<[^>]*>','',html.unescape(str(s))).lower())
def dates(s):
    return {base.norm_date(x) for x in re.findall(r'(?<!\d)(?:\d{3,4}[/年-]\d{1,2}[/月-]\d{1,2}|\d{7,8})(?!\d)',str(s))}

def bounded_json(url):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json','Connection':'close'})
    with urllib.request.urlopen(req,timeout=12) as response:
        return json.loads(response.read().decode('utf-8-sig'))

def parse_history(payload,day):
    # Never treat the request date as evidence of the response date.
    if isinstance(payload,list): return base.parse_tpex(payload,day)
    if not isinstance(payload,dict): raise ValueError('not JSON object')
    if payload.get('stat') and str(payload['stat']).lower() not in ('ok','success'): raise ValueError('API status not OK')
    tables=payload.get('tables') or [payload]; out=[]
    for t in tables:
        if not isinstance(t,dict): continue
        evidence=set()
        for obj in (payload,t):
            for k in ('date','Date','reportDate','title','reportTitle','reportDateString'):
                evidence |= dates(obj.get(k,''))
        if evidence != {day}: continue
        fields=t.get('fields') or t.get('columns') or []
        data=t.get('data') or t.get('aaData') or []
        if not fields or not data: continue
        # Support explicit per-column hierarchical labels; reject ambiguous grids.
        fields=[' '.join(map(str,x)) if isinstance(x,list) else x.get('title',x.get('name','')) if isinstance(x,dict) else x for x in fields]
        names=[canon(x) for x in fields]
        print('HF4 schema',day,'fields=',repr(fields),'title=',repr(t.get('title','')))
        title=canon(t.get('title',''))+canon(payload.get('title',''))
        if '仟股' in title or '千股' in title or '張數' in title: raise ValueError('unsupported unit')
        def pick(aliases):
            for a in aliases:
                if canon(a) in names and names.count(canon(a))==1: return names.index(canon(a))
            raise ValueError('unrecognized column: '+str(aliases)+' actual='+repr(fields))
        c=pick(['代號','股票代號','證券代號','SecuritiesCompanyCode'])
        f=pick(['外資及陸資淨買股數(不含自營商)','外資及陸資(不含外資自營商)買賣超','外資及陸資(不含外資自營商)買賣超股數','外資及陸資(不含外資自營商)買賣超股數(股)','外資及陸資(不含外資自營商)淨買賣股數','外資及陸資(不含外資自營商)買賣超股數','外資及陸資(不含外資自營商)-買賣超股數','Foreign Investors include Mainland Area Investors (Foreign Dealers excluded)-Difference'])
        s=pick(['投信淨買股數','投信買賣超股數(股)','投信買賣超','投信買賣超股數','投信-買賣超股數','SecuritiesInvestmentTrustCompanies-Difference'])
        d=pick(['自營商淨買股數合計','自營商買賣超股數','自營商合計買賣超','自營商買賣超股數(股)','自營商買賣超股數合計','自營商合計買賣超股數','Dealers-Difference'])
        if not all('股數' in names[i] or '股' in names[i] or 'difference' in names[i] for i in (f,s,d)) and '單位股' not in title:
            raise ValueError('share unit not verified')
        for row in data:
            if not isinstance(row,list) or len(row)<=max(c,f,s,d): continue
            code=str(row[c]).strip(); vals=[base.num(row[i]) for i in (f,s,d)]
            if not re.fullmatch(r'[1-9]\d{3}',code) or any(v is None or not math.isfinite(v) or not v.is_integer() for v in vals): continue
            out.extend(base.observation('TPEX',code,k,v,day,'TPEx historical') for k,v in zip(COMP,vals))
    if not out: raise ValueError('response date or exact share columns not verified')
    return out

def fetch_tpex(day):
    y,m,d=map(int,day.split('-')); roc=f'{y-1911}/{m:02}/{d:02}'
    candidates=[('https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?'+urlencode({'date':day.replace('-','/'),'type':'Daily','sect':'AL','response':'json'})),('https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?'+urlencode({'l':'zh-tw','se':'AL','t':'D','d':roc}))]
    errors=[]
    for url in candidates:
        try:
            p=bounded_json(url); found=parse_history(p,day)
            if not found: raise ValueError('no date-verified rows')
            return found,url
        except Exception as exc: errors.append(str(exc))
    raise ValueError(' | '.join(errors))

def run():
    rows=read(ROOT/'data'/'daily.csv'); live=read(DATA/'factor_observations.csv')
    if not rows or not live: raise RuntimeError('missing daily prices or factor observations')
    prices=defaultdict(set)
    for r in rows:
        if r['date']>=START and re.fullmatch(r'[1-9]\d{3}',r['code']): prices[r['market'],r['date']].add(r['code'])
    recovered_path=DATA/'hf3_recovered_observations.csv'; meta_path=DATA/'hf3_recovery_provenance.csv'
    recovered={key(r):r for r in read(recovered_path)}; provenance={key(r):r for r in read(meta_path)}
    live_index={key(r):r for r in live}; merged={**recovered,**live_index}
    def coverage(index):
        sets=defaultdict(lambda:defaultdict(set))
        for (m,c,f,d),r in index.items():
            v=base.num(r['value'])
            if f in COMP and v is not None and math.isfinite(v): sets[m,d][f].add(c)
        return {k:len(set.intersection(*(v[f] for f in COMP)) & prices[k]) for k,v in sets.items() if k in prices}
    before=coverage(live_index); current=coverage(merged); attempts=[]
    # Recover fully missing/very-low coverage days, not legitimate non-trading stocks.
    priority=['2026-11-19','2026-11-20','2026-11-23','2026-11-24']
    targets=sorted((k for k in prices if current.get(k,0)<min(100,len(prices[k]))),key=lambda k:(0 if k[0]=='TPEX' and k[1] in priority else 1,k[1],k[0]))
    previous=read(DOC/'v256b_hf4_attempts.csv')
    counts=defaultdict(int)
    for r in previous: counts[r['market'],r['date']]+=1
    targets.sort(key=lambda k:(counts[k],0 if k[0]=='TPEX' and k[1] in priority else 1,k[1],k[0]))
    limit=int(os.environ.get('HF4_MAX_DAYS','8')); start=time.monotonic()
    for m,day in targets[:limit]:
        if time.monotonic()-start>240: break
        try:
            if m=='TPEX': found,url=fetch_tpex(day)
            else:
                url=base.TWSE_URL.format(day.replace('-','')); found=base.parse_twse(bounded_json(url),day)
            batch={}
            for r in found:
                k=key(r); v=base.num(r['value'])
                if r['market']!=m or r['observation_date']!=day or r['factor'] not in COMP or v is None or not math.isfinite(v): raise ValueError('invalid batch')
                if r['code'] not in prices[m,day]: continue
                if k in batch and batch[k]['value']!=r['value']: raise ValueError('conflicting duplicate')
                batch[k]=r
            if coverage(batch).get((m,day),0)<min(100,len(prices[m,day])): raise ValueError('insufficient verified coverage')
            now=dt.datetime.now(TZ).isoformat()
            added=0
            for k,r in batch.items():
                if k in merged: continue
                recovered[k]=r; merged[k]=r; provenance[k]={**r,'retrieved_at':now,'source_url':url,'availability_basis':'assumed historical 19:00; reconstruction only'}; added+=1
            attempts.append(dict(market=m,date=day,status='recovered',detail=str(added)))
        except Exception as exc: attempts.append(dict(market=m,date=day,status='failed',detail=str(exc)))
        print('HF4',attempts[-1]); time.sleep(0.5)
    write(recovered_path,recovered.values(),base.FIELDS); write(meta_path,provenance.values(),base.FIELDS+['retrieved_at','source_url','availability_basis'])
    after=coverage(merged); audit=[]
    for m,day in sorted(prices):
        n=after.get((m,day),0); audit.append(dict(market=m,date=day,price_stocks=len(prices[m,day]),live_complete=before.get((m,day),0),reconstructed_complete=n,status='present_not_full_verified' if n>=min(100,len(prices[m,day])) else 'unresolved'))
    write(DOC/'v256b_hf4_coverage.csv',audit,['market','date','price_stocks','live_complete','reconstructed_complete','status']); write(DOC/'v256b_hf4_attempts.csv',previous+attempts,['market','date','status','detail'])
    # Only reconstructed V2.5.4 research. Redirect its input/output; live reports stay untouched.
    import v254_institutional as research
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp); write(p/'factor_observations.csv',merged.values(),base.FIELDS)
        events=read(DOC/'trigger_tracking.csv')
        if not events: raise RuntimeError('trigger_tracking missing')
        write(SHADOW/'trigger_tracking.csv',events,list(events[0]))
        research.DATA=p; research.DOC=SHADOW
        try: research.run(rows)
        finally: research.DATA=DATA; research.DOC=DOC
    print('HF4 reconstructed only: recovered_rows=',len(recovered),'unresolved_days=',sum(r['status']=='unresolved' for r in audit))

if __name__=='__main__': run()
