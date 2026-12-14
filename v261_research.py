"""Phase 2 research only. Frozen signal-close cohorts, no trading changes."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import numpy as np
import hashlib
from v261_live import attach
ROOT=Path(__file__).resolve().parent
KEY=['market','code','signal_date']; K=KEY+['horizon']; VERSION='261.1'; FREEZE='2026-12-08'
FEATURES=['type','stage','liquidity_pass','signal_MA2','signal_MA5','signal_close_above_ma20_pct','signal_ret20','regime2','dealer','strength']
def read(p,**kw):
    if not p.exists() and p.name=='v256a_event_trends.csv': p=p.with_suffix('.csv.gz')
    return pd.read_csv(p,dtype={'code':str},low_memory=False,**kw)
def save(x,p):
    tmp=p.with_suffix('.tmp'); x.to_csv(tmp,index=False,encoding='utf-8-sig'); tmp.replace(p)
def classify(m):
    r=m.ret1; prev=m.groupby('market').ret1.shift(); v=m.vol20
    return np.select([r.isna()|v.isna(),(prev<=-.025)&(r>=.015),r>=.025,r<=-.025,v>=.025],['unknown','extreme_reversal','extreme_up','extreme_down','high_volatility'],default=m.regime.where(m.regime.ne('extreme'),'unknown'))
def run(root=ROOT, now=None):
    root=Path(root); d=root/'docs'; o=d/'v26_phase2'; o.mkdir(parents=True,exist_ok=True)
    now=now or datetime.now(ZoneInfo('Asia/Taipei')); today=now.date().isoformat()
    t=read(d/'v256a_event_trends.csv'); m=read(d/'v256a_market_daily.csv').sort_values(['market','date']); f=read(d/'hf6_integrated/v254_event_factors.csv')
    assert not t.duplicated(K).any() and not f.duplicated(KEY).any() and not m.duplicated(['market','date']).any()
    m['regime2']=classify(m); save(m,o/'v261_market_regime.csv')
    s=t[t.horizon.eq(1)][KEY+FEATURES[:7]].copy(); s=s.merge(m[['market','date','regime2']].rename(columns={'date':'signal_date'}),on=['market','signal_date'],how='left',validate='many_to_one')
    # HF6 is retrospective and may contain later reconstructed values. Never use it for live enrollment.
    cols=['dealer_net_1d_shares','institutional_net_5d_volume_ratio']; s=s.merge(f[KEY+cols+[c+'_available_at' for c in cols]],on=KEY,how='left',validate='one_to_one')
    cutoff=pd.to_datetime(s.signal_date+'T23:59:59+08:00',utc=True)
    for c in cols:
        s[c]=s[c].where(pd.to_datetime(s[c+'_available_at'],utc=True,errors='coerce')<=cutoff)
    s['dealer']=np.select([s[cols[0]].isna(),s[cols[0]]>0],['unknown','buy'],default='nonbuy'); r=s[cols[1]]; s['strength']=np.select([r.isna(),r<=-.05,r<=0,r<.05],['unknown','sell_strong','nonbuy','buy_weak'],default='buy_strong')
    s=s[KEY+FEATURES]; s['regime2']=s.regime2.fillna('unknown')
    ledger=o/'v261_forward_ledger.csv'; old=pd.read_csv(ledger, dtype={'code':str,'version':str}, low_memory=False) if ledger.exists() else pd.DataFrame(columns=KEY+FEATURES+['captured_at','version'])
    if old.duplicated(KEY).any():
        raise ValueError(f'Forward ledger duplicate keys: {int(old.duplicated(KEY, keep=False).sum())} rows; ledger preserved')
    if not old.empty and not old.version.eq(VERSION).all():
        raise ValueError(f'Forward ledger version mismatch: {old.version.value_counts(dropna=False).to_dict()}; expected {VERSION}; ledger preserved')
    fresh=s[(s.signal_date==today)&(s.signal_date>FREEZE)].copy() if now.hour>=16 else s.iloc[:0].copy()
    fresh=fresh.merge(old[KEY],on=KEY,how='left',indicator=True); fresh=fresh[fresh._merge.eq('left_only')].drop(columns='_merge'); fresh=attach(fresh,root,now); fresh['captured_at']=now.isoformat(); fresh['version']=VERSION
    old=pd.concat([old,fresh],ignore_index=True);
    if len(fresh) or not ledger.exists(): save(old,ledger)
    hist=s[s.signal_date<=FREEZE].assign(cohort='development'); live=old.assign(cohort='forward_frozen'); x=pd.concat([hist,live],ignore_index=True)
    p=read(d/'v256b_trades.csv.gz',usecols=K+['policy','status','entry_date','exit_date','entry','exit','net_return_pct','fixed_window']); p=p[p.policy.isin(['BASE','TP1R'])]; assert not p.duplicated(K+['policy']).any()
    b=p[p.policy.eq('BASE')].drop(columns='policy'); q=p[p.policy.eq('TP1R')].drop(columns='policy'); z=b.merge(q,on=K,suffixes=('_base','_tp'),validate='one_to_one'); z=x.merge(z,on=KEY,how='left',validate='one_to_many')
    same=z.entry_date_base.eq(z.entry_date_tp)&np.isclose(z.entry_base,z.entry_tp,equal_nan=False)&(z.entry_date_base>z.signal_date)
    fixed=z.fixed_window_base.astype(str).str.lower().isin(['true','1'])&z.fixed_window_tp.astype(str).str.lower().isin(['true','1'])
    # Require full H market sessions after entry, regardless of early exits.
    cal=m[['market','date']].copy(); cal['session']=cal.groupby('market').cumcount(); last=cal.groupby('market').session.max(); z=z.merge(cal.rename(columns={'date':'entry_date_base','session':'entry_session'}),on=['market','entry_date_base'],how='left',validate='many_to_one'); full=(z.market.map(last)-z.entry_session)>=z.horizon
    complete=z.net_return_pct_base.notna()&z.net_return_pct_tp.notna(); valid=same&full&complete
    z['eligible']=valid; z['paired_resolved']=same&complete; z['extreme_return']=z[['net_return_pct_base','net_return_pct_tp']].abs().max(axis=1)>=20
    save(z[z.extreme_return| (complete&~same)],o/'v261_trade_audit.csv')
    funnel=[]
    for (cohort,market),g in x.groupby(['cohort','market']):
        masks=[pd.Series(True,index=g.index),g.stage.notna(),g.stage.eq('等待啟動'),g.stage.eq('等待啟動')&g.liquidity_pass.eq(1),g.stage.eq('等待啟動')&g.liquidity_pass.eq(1)&g.signal_MA5.eq(1)]
        for label,mask in zip(['all','stage_known','waiting','liquid','MA5'],masks): funnel.append(dict(cohort=cohort,market=market,step=label,events=int(mask.sum())))
        for h in [1,3,5,10,20]:
            a=z[(z.cohort==cohort)&(z.market==market)&z.horizon.eq(h)&z.stage.eq('等待啟動')&z.liquidity_pass.eq(1)&z.signal_MA5.eq(1)]; funnel.append(dict(cohort=cohort,market=market,step=f'paired_fixed_H{h}',events=int(a.eligible.sum())))
    save(pd.DataFrame(funnel,columns=['cohort','market','step','events']),o/'v261_low_funnel.csv')
    z=z[z.liquidity_pass.eq(1)].copy(); z['trend_gap']=pd.cut(z.signal_close_above_ma20_pct,[-np.inf,0,5,10,np.inf],labels=['below','0_5','5_10','above10']).astype(object).fillna('unknown')
    groups=[]
    for model,a in [('ALL',z),('B_reversal',z[z.type.eq('B')]),('A_trend',z[z.signal_MA2.eq(1)]),('B_low',z[z.stage.eq('等待啟動')&z.signal_MA5.eq(1)])]:
        for dims in [[],['regime2'],['dealer'],['strength'],['trend_gap'],['regime2','dealer'],['regime2','trend_gap']]:
            for k,g in a.groupby(['cohort','market','type','horizon']+dims,dropna=False):
                e=g[g.eligible]; delta=e.net_return_pct_tp-e.net_return_pct_base; days=e.groupby('signal_date').net_return_pct_tp.mean(); groups.append(dict(zip(['cohort','market','type','horizon']+dims,k),model=model,experiment='|'.join(dims) or 'baseline',events=len(g),resolved_pairs=int(g.paired_resolved.sum()),resolved_tp_mean=g.loc[g.paired_resolved,'net_return_pct_tp'].mean(),n=len(e),days=len(days),base_mean=e.net_return_pct_base.mean(),tp_mean=e.net_return_pct_tp.mean(),paired_delta=delta.mean(),tp_equal_day=days.mean(),tp_win=100*e.net_return_pct_tp.gt(0).mean(),reportable=int(len(e)>=30 and len(days)>=10)))
    save(pd.DataFrame(groups),o/'v261_performance.csv'); audit=dict(version=VERSION,freeze=FREEZE,run_at=now.isoformat(),development=len(hist),forward_total=len(old),forward_added=len(fresh),paired_fixed=int(valid.sum()),upstream_fixed_pairs=int(fixed.sum()),paired_resolved=int((same&complete).sum()),source_latest=s.signal_date.max(),ledger_sha256=hashlib.sha256(ledger.read_bytes()).hexdigest()); audit.update(hotfix='HF2',forward_dealer_known=int(old.dealer.ne('unknown').sum()),forward_strength_known=int(old.strength.ne('unknown').sum()),new_dealer_known=int(fresh.dealer.ne('unknown').sum()),new_strength_known=int(fresh.strength.ne('unknown').sum())); save(pd.DataFrame(audit.items(),columns=['check','value']),o/'v261_audit.csv'); print('V2.6 Phase 2:',audit)
if __name__=='__main__': run()
