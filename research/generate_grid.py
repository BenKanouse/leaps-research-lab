"""Rebuild the static site grid using the original SPY LEAPS research lab engine and prepared data.
Requires the engine.py and data/calls.parquet and data/market.csv from the research lab bundle.
Run: python research/generate_grid.py --engine-dir /path/to/leaps_research --output /tmp/grid.json
To audit and enrich a previous grid rather than recalculate existing path charts, add --existing-grid dist/grid.js.
Then wrap the JSON as window.LEAPS_GRID=<json>; and replace dist/grid.js.
"""
import argparse
import sys, time, json, itertools, warnings, math
from pathlib import Path
from dataclasses import replace
import numpy as np,pandas as pd
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--engine-dir',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--existing-grid',type=Path)
args=parser.parse_args()
sys.path.insert(0,str(args.engine_dir.resolve()))
from engine import Market,Config,run
m=Market()
t0=time.time()
grids=json.loads(args.existing_grid.read_text().strip().removeprefix('window.LEAPS_GRID=').removesuffix(';')) if args.existing_grid else {}
cfgs=[(tenor,strike,profit,roll) for tenor,strike,profit,roll in itertools.product([12,18,24,36],[80,90,95,100,105,110,115,120,125,130],[30,50,65,100,0],[3,6,9,12]) if tenor>roll]
cfgs.sort(key=lambda x:(x!=(24,100,65,12),x[1]<=105,x[0],x[1],x[2],x[3]))
# Cached daily quote path for each actual contract entry. Never carry through sale dates.
from functools import lru_cache
@lru_cache(maxsize=30000)
def quote_path(code,entry_ix,fee):
    # The longest eligible tenor is 36 months; cap at the contract expiry and sample end.
    end_ix=min(len(m.dates)-1,int(np.searchsorted(m.daynum,m.chains[entry_ix].exp[m.chains[entry_ix].locate(code)],side='right')-1))
    # Exact same quote validity/carry policy as the portfolio engine.
    last_ix=entry_ix; last=0.
    daily=np.empty(end_ix-entry_ix+1)
    for i in range(entry_ix,end_ix+1):
        ch=m.chains[i];j=ch.locate(code)
        if j is not None and ch.valid[j]:last=ch.bid[j];last_ix=i
        if i-last_ix>5:last=0.
        daily[i-entry_ix]=max(0,100*last-fee)
    offsets=np.arange(int(m.daynum[end_ix]-m.daynum[entry_ix])+1)
    day_to_idx=np.searchsorted(m.daynum[entry_ix:end_ix+1]-m.daynum[entry_ix],offsets,side='right')-1
    return daily[day_to_idx]
def summarize(cfg,d,t,o):
    nav=d.nav.to_numpy(); years=(d.index[-1]-d.index[0]).days/365.25; ret=nav[1:]/nav[:-1]-1
    stats=[round((nav[-1]/nav[0])**(1/years)*100-100,2),round((nav/np.maximum.accumulate(nav)-1).min()*100,2),round(ret.mean()/ret.std(ddof=1)*np.sqrt(252),3),round(nav[-1]/1e6,3),round(d.exposure.mean(),3),len(t),len(o)]
    if not len(t):return {'s':stats+[None]*11,'p':[]}
    r=t.return_pct.to_numpy(); end=t.holding_days.to_numpy(int); maxday=int(end.max())
    # Plot sample every 14 calendar days; include final day exactly.
    days=np.unique(np.r_[np.arange(0,maxday+1,14),maxday])
    arr=np.full((len(t),len(days)),np.nan); cohort=np.empty_like(arr)
    for i,row in enumerate(t.itertuples()):
        entry_ix=m.dates.get_loc(row.entry_date); code=m.contracts.get_loc(row.contract)
        actual=quote_path(code,entry_ix,cfg.commission)
        value=row.entry_cost/row.quantity
        active=days<=end[i]
        vals=100*actual[np.minimum(days[active],len(actual)-1)]/value
        vals[0]=100
        if end[i] in days:vals[-1]=100*(1+r[i])
        arr[i,active]=vals
        cohort[i,:]=100*(1+r[i]);cohort[i,active]=vals
    count=np.sum(np.isfinite(arr),axis=0)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        quant=np.nanpercentile(arr,[10,25,50,75,90],axis=0)
    # Hide very small risk sets; every-fill mean always remains visible.
    rows=[]
    for i,day in enumerate(days):
        q=[int(round(z)) if np.isfinite(z) and count[i]>=10 else None for z in quant[:,i]]
        rows.append([int(day),*q,round(float(cohort[:,i].mean()),1),int(count[i])])
    assert abs(rows[-1][6]-100*(1+r.mean()))<=.051
    def rw(x):return round(float(x)*100,2) if np.isfinite(x) else None
    win=r>0;lose=r<0
    stats += [rw(r.mean()),rw(np.median(r)),rw(win.mean()),rw(r[win].mean()) if win.any() else None,rw(r[lose].mean()) if lose.any() else None,int(np.median(end)),rw(t.pnl.sum()/t.entry_cost.sum()),rw(r.max()),rw(r.min()),int((t.reason=='profit').sum()),int((t.reason=='roll').sum())]
    return {'s':stats,'p':rows}
for ix,(tenor,strike,profit,roll) in enumerate(cfgs):
    cfg=replace(Config(),tenor=tenor,moneyness=strike/100,profit=profit/100 if profit else None,roll_months=roll)
    try:
        d,t,e,o=run(m,cfg)
        key=f'{tenor}|{strike}|{profit}|{roll}'
        if key not in grids or 'error' in grids[key]:
            grids[key]=summarize(cfg,d,t,o)
        else:
            # Re-run every prior setting and verify the exact CAGR to two decimals.
            expected=round(((d.nav.iloc[-1]/d.nav.iloc[0])**(365.25/(d.index[-1]-d.index[0]).days)-1)*100,2)
            assert grids[key]['s'][0]==expected, (key,expected,grids[key]['s'][0])
        # Count the actual premium at risk and the realized selection tolerance.
        buys=e.loc[e.event.eq('buy')].copy() if len(e) else pd.DataFrame()
        if len(buys):
            b_ix=m.dates.get_indexer(buys.date)
            actual_moneyness=[]
            for bi,contract in zip(b_ix,buys.contract):
                code=m.contracts.get_loc(contract)
                ch=m.chains[bi];j=ch.locate(code)
                actual_moneyness.append(100*ch.strike[j]/m.spot[bi])
            actual_moneyness=np.array(actual_moneyness)
        else:actual_moneyness=np.array([])
        grids[key]['a']={'avg_weight':round(float(d.option_weight.mean()*100),2),'first_buy':str(buys.date.min().date()) if len(buys) else None,'buys':len(buys),'actual_strike_median':round(float(np.median(actual_moneyness)),2) if len(buys) else None,'actual_strike_min':round(float(actual_moneyness.min()),2) if len(buys) else None,'actual_strike_max':round(float(actual_moneyness.max()),2) if len(buys) else None,'net_realized_pnl':round(float(t.pnl.sum()),2) if len(t) else 0,'mean_hold':round(float(t.holding_days.mean()),1) if len(t) else None}
    except Exception as e:
        grids[f'{tenor}|{strike}|{profit}|{roll}']={'error':type(e).__name__+': '+str(e)}
        print('ERROR',cfg,type(e).__name__,str(e),flush=True)
    if ix==0 or (ix+1)%25==0:
        print(ix+1,len(cfgs),'elapsed',round(time.time()-t0,1),'cache',quote_path.cache_info(),flush=True)
        args.output.write_text(json.dumps(grids,separators=(',',':'),allow_nan=False))
args.output.write_text(json.dumps(grids,separators=(',',':'),allow_nan=False))
print('complete',len(grids),args.output.stat().st_size,flush=True)
