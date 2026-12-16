"""HF3: preserve HF2 factor definitions and point-in-time cutoff; audit exclusions."""
import pandas as pd
import numpy as np
from pathlib import Path
KEY=['market','code','signal_date']
COMP=['foreign_net_shares','trust_net_shares','dealer_net_shares']

def attach(fresh,root,now):
    from v254_institutional import build
    fresh=fresh.copy(); fresh[['dealer','strength']]='unknown'
    root=Path(root); today=now.date().isoformat(); out=root/'docs/v26_phase2'; out.mkdir(parents=True,exist_ok=True)
    raw=pd.read_csv(root/'data/factors/factor_observations.csv',dtype={'code':str},keep_default_na=False)
    prices=pd.read_csv(root/'data/daily.csv',dtype={'code':str},keep_default_na=False)
    at=pd.to_datetime(raw.available_at,utc=True,errors='coerce')
    valid_source=~raw.source.str.contains('recover|reconstruct|hf[3456]',case=False,regex=True)
    base=raw.factor.isin(COMP)&(raw.observation_date<=today)
    eligible=base&valid_source&at.notna()&(at<=pd.Timestamp(now))
    audit=[]
    for market in ['TWSE','TPEX']:
        m=raw.market.eq(market)&raw.observation_date.eq(today)&raw.factor.isin(COMP)
        audit.append(dict(market=market,date=today,run_at=now.isoformat(),raw_today=int(m.sum()),source_rejected=int((m&~valid_source).sum()),invalid_time=int((m&at.isna()).sum()),future_availability=int((m&valid_source&(at>pd.Timestamp(now))).sum()),eligible_today=int((m&eligible).sum()),available_at_max=str(at[m].max()),new_signals=int(fresh.market.eq(market).sum())))
    raw=raw[eligible].copy()
    if raw.duplicated(['market','code','factor','observation_date']).any(): raise ValueError('duplicate live factor keys')
    prices=prices[prices.date<=today]
    features,_,counters=build(prices.to_dict('records'),raw.to_dict('records'))
    detail=[]
    for i,r in fresh.iterrows():
        f=features.get((r.market,r.code,r.signal_date),{})
        rec={k:r[k] for k in KEY}
        for col,metric in [('dealer','dealer_net_1d_shares'),('strength','institutional_net_5d_volume_ratio')]:
            reason='missing_daily_components' if not f else 'missing_five_session_flows_or_volume'
            if metric in f:
                v,stamp=f[metric]
                if stamp>now: reason='future_availability'
                elif not np.isfinite(v): reason='invalid_value'
                else:
                    fresh.at[i,col]=('buy' if v>0 else 'nonbuy') if col=='dealer' else ('sell_strong' if v<=-.05 else 'nonbuy' if v<=0 else 'buy_weak' if v<.05 else 'buy_strong')
                    reason='matched'
            rec[col+'_reason']=reason
        detail.append(rec)
    for a in audit:
        g=fresh[fresh.market.eq(a['market'])]; a.update(dealer_known=int(g.dealer.ne('unknown').sum()),strength_known=int(g.strength.ne('unknown').sum()))
    pd.DataFrame(audit).to_csv(out/'v261_hf3_live_audit.csv',index=False)
    pd.DataFrame(detail,columns=KEY+['dealer_reason','strength_reason']).to_csv(out/'v261_hf3_matching.csv',index=False)
    print('HF3 live audit:',audit); print('HF3 build counters:',dict(counters))
    return fresh
