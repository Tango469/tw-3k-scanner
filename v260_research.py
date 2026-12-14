"""V2.6 Phase 1: retrospective, matched BASE/TP1R, no scanner changes."""
from pathlib import Path
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parent
KEY=['market','code','signal_date']
K=KEY+['horizon']
FREEZE='2026-12-03'

def read(p,**kw):
    if not p.exists() and p.name=='v256a_event_trends.csv': p=p.with_suffix('.csv.gz')
    return pd.read_csv(p,dtype={'code':str},low_memory=False,**kw)
def run(root=ROOT):
    docs=Path(root)/'docs'; out=docs/'v26_phase1'; out.mkdir(exist_ok=True)
    f=read(docs/'hf6_integrated/v254_event_factors.csv'); t=read(docs/'v256a_event_trends.csv'); p=read(docs/'v256b_trades.csv.gz',usecols=K+['policy','entry_date','exit_date','net_return_pct','fixed_window','status','entry'])
    # A/B morphology is not a join key in the policy export. Fail closed on collisions.
    assert not f.duplicated(KEY).any(), 'duplicate factor event key'
    assert not t.duplicated(K).any(), 'duplicate trend event key'
    p=p[p.policy.isin(['BASE','TP1R'])]; assert not p.duplicated(K+['policy']).any(), 'duplicate policy event key'
    b=p[p.policy.eq('BASE')].drop(columns='policy'); q=p[p.policy.eq('TP1R')].drop(columns='policy')
    x=b.merge(q,on=K,suffixes=('_base','_tp'),validate='one_to_one')
    x=x.merge(t[K+['type','stage','liquidity_pass','signal_MA2','signal_MA5','signal_market_regime','pre_MA2','pre_MA5','pre_market_regime','cutoff']],on=K,validate='one_to_one')
    cols=['event_date','v254_cutoff','dealer_net_1d_shares','dealer_net_1d_shares_available_at','institutional_net_5d_volume_ratio','institutional_net_5d_volume_ratio_available_at']
    x=x.merge(f[KEY+cols],on=KEY,how='left',validate='many_to_one')
    audit={'paired_rows':len(x)}
    same=x.entry_date_base.eq(x.entry_date_tp)&x.entry_date_base.eq(x.event_date)&np.isclose(x.entry_base,x.entry_tp,equal_nan=False)
    fixed=x.fixed_window_base.astype(str).str.lower().isin(['true','1'])&x.fixed_window_tp.astype(str).str.lower().isin(['true','1'])
    x['strict_fixed']=fixed; x=x[same&x.net_return_pct_base.notna()&x.net_return_pct_tp.notna()&x.liquidity_pass.eq(1)].copy(); audit['eligible_pairs']=len(x)
    cutoff=pd.to_datetime(x.v254_cutoff,utc=True,errors='coerce'); expected=pd.to_datetime(x.entry_date_base+'T00:00:00+08:00',utc=True,errors='coerce')
    for col in ['dealer_net_1d_shares','institutional_net_5d_volume_ratio']:
        at=pd.to_datetime(x[col+'_available_at'],utc=True,errors='coerce'); x[col]=x[col].where((at<cutoff)&cutoff.eq(expected))
    x['dealer']=np.select([x.dealer_net_1d_shares.isna(),x.dealer_net_1d_shares.gt(0)],['unknown','buy'],default='nonbuy')
    r=x.institutional_net_5d_volume_ratio
    x['strength']=np.select([r.isna(),r.le(-.05),r.le(0),r.lt(.05)],['unknown','sell_strong','nonbuy','buy_weak'],default='buy_strong')
    audit['unique_dealer_known_pairs']=int(x.dealer.ne('unknown').sum()); audit['unique_strength_known_pairs']=int(x.strength.ne('unknown').sum())
    x['model']=np.select([x.signal_MA2.eq(1),x.stage.eq('等待啟動')&x.signal_MA5.eq(1)],['A_trend','B_low'],default='other')
    # Independent overlapping model membership, not mutually exclusive.
    a=x[x.signal_MA2.eq(1)].assign(model='A_trend'); b=x[x.stage.eq('等待啟動')&x.signal_MA5.eq(1)].assign(model='B_low'); x=pd.concat([x.assign(model='ALL'),a,b],ignore_index=True)
    x.loc[~(pd.to_datetime(x.cutoff,errors='coerce')<pd.to_datetime(x.entry_date_base,errors='coerce')), 'pre_market_regime']='unknown'
    x['period']=np.where(x.signal_date>FREEZE,'forward_retrospective','development'); x['delta']=x.net_return_pct_tp-x.net_return_pct_base
    rows=[]
    for dims in [['strict_fixed'],[],['signal_market_regime'],['pre_market_regime'],['dealer'],['strength'],['pre_market_regime','dealer'],['pre_market_regime','strength']]:
        for key,g in x.groupby(['period','market','model','type','horizon']+dims,dropna=False):
            day=g.groupby('entry_date_base').delta.mean(); rows.append(dict(zip(['period','market','model','type','horizon']+dims,key),experiment='|'.join(dims) or 'baseline',n=len(g),days=len(day),base_mean=g.net_return_pct_base.mean(),tp_mean=g.net_return_pct_tp.mean(),paired_delta=g.delta.mean(),equal_day_delta=day.mean(),base_win=100*g.net_return_pct_base.gt(0).mean(),tp_win=100*g.net_return_pct_tp.gt(0).mean(),reportable=int(len(g)>=30 and len(day)>=10)))
    if not rows: raise RuntimeError('No matched completed trades; inspect input dates and keys')
    daily=x.groupby(['period','market','model','type','horizon','entry_date_base','dealer'],dropna=False).net_return_pct_base.agg(['mean','size']).reset_index()
    d=daily.pivot(index=['period','market','model','type','horizon','entry_date_base'],columns='dealer',values='mean').reset_index()
    d['buy_minus_nonbuy']=d.get('buy',np.nan)-d.get('nonbuy',np.nan)
    d.to_csv(out/'v260_dealer_same_day.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(rows).to_csv(out/'v260_cross_validation.csv',index=False,encoding='utf-8-sig')
    x.to_csv(out/'v260_matched_events.csv.gz',index=False,compression='gzip')
    audit.update(dealer_known=int(x.dealer.ne('unknown').sum()),strength_known=int(x.strength.ne('unknown').sum()),report_rows=len(rows),mode='retrospective_not_live_forward',freeze=FREEZE)
    pd.DataFrame(audit.items(),columns=['check','value']).to_csv(out/'v260_audit.csv',index=False); print('V2.6 Phase 1:',audit)
if __name__=='__main__': run()
