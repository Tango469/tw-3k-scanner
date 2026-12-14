"""Signal-day live factors, never read reconstructed HF6 data."""
import pandas as pd
import numpy as np
from pathlib import Path
KEY=['market','code','signal_date']
COMP=['foreign_net_shares','trust_net_shares','dealer_net_shares']
def attach(fresh,root,now):
    from v254_institutional import build
    fresh=fresh.copy(); fresh[['dealer','strength']]='unknown'
    if fresh.empty: return fresh
    root=Path(root); today=now.date().isoformat()
    raw=pd.read_csv(root/'data/factors/factor_observations.csv',dtype={'code':str},keep_default_na=False)
    prices=pd.read_csv(root/'data/daily.csv',dtype={'code':str},keep_default_na=False)
    at=pd.to_datetime(raw.available_at,utc=True,errors='coerce')
    # Existing collector uses a scheduled availability assumption; actual presence
    # in the live input at capture is also required. No reconstructed input.
    raw=raw[raw.factor.isin(COMP)&(raw.observation_date<=today)&(at<=pd.Timestamp(now))&~raw.source.str.contains('recover|reconstruct|hf[3456]',case=False,regex=True)].copy()
    if raw.duplicated(['market','code','factor','observation_date']).any(): raise ValueError('duplicate live factor keys')
    prices=prices[prices.date<=today]
    features,_,_=build(prices.to_dict('records'),raw.to_dict('records'))
    for i,r in fresh.iterrows():
        f=features.get((r.market,r.code,r.signal_date),{})
        for col,metric in [('dealer','dealer_net_1d_shares'),('strength','institutional_net_5d_volume_ratio')]:
            if metric not in f: continue
            v,at=f[metric]
            if at>now or not np.isfinite(v): continue
            fresh.at[i,col]=('buy' if v>0 else 'nonbuy') if col=='dealer' else ('sell_strong' if v<=-.05 else 'nonbuy' if v<=0 else 'buy_weak' if v<.05 else 'buy_strong')
    return fresh
