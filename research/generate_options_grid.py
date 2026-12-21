"""Rebuild the static site grid using the original SPY LEAPS research lab engine and prepared data.
Requires the engine.py and data/calls.parquet and data/market.csv from the research lab bundle. The isolated sleeve starts with $50,000 in cash.
Run: python research/generate_options_grid.py --engine-dir /path/to/leaps_research --output /tmp/grid.json
Then wrap the JSON as window.LEAPS_GRID=<json>; and replace dist/grid.js.
"""
import argparse, gzip
import sys, time, json, itertools, warnings, math
from pathlib import Path
from dataclasses import replace
import numpy as np,pandas as pd
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--engine-dir',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--capital',type=float,default=50000)
parser.add_argument('--data-dir',type=Path)
parser.add_argument('--start',default='2008-01-02')
parser.add_argument('--end',default='2025-12-12')
parser.add_argument('--workers',type=int,default=1)
parser.add_argument('--resume',action='store_true')
parser.add_argument('--paths-dir',type=Path,help='Export actual, independently validated trade paths for the existing grid')
parser.add_argument('--expected-grid',type=Path,help='Existing JS grid to reconcile path exports against')

args=parser.parse_args()
sys.path.insert(0,str(args.engine_dir.resolve()))
from engine import Market,Config
from options_engine import run_options
from quote_market import QuoteMarket
m=QuoteMarket(args.data_dir) if args.data_dir else Market()
t0=time.time()
expected=None
if args.paths_dir:
    if not args.expected_grid:raise ValueError('--paths-dir requires --expected-grid')
    expected=json.loads(args.expected_grid.read_text().split('=',1)[1].strip().rstrip(';'))
    args.paths_dir.mkdir(parents=True,exist_ok=True)

grids={}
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
    nav=d.nav.to_numpy(); years=(d.index[-1]-d.index[0]).days/365.25; ret=np.divide(nav[1:],nav[:-1],out=np.ones_like(nav[1:]),where=nav[:-1]>0)-1
    stats=[round((nav[-1]/nav[0])**(1/years)*100-100,2),round((nav/np.maximum.accumulate(nav)-1).min()*100,2),round(ret.mean()/ret.std(ddof=1)*np.sqrt(252),3) if ret.std(ddof=1)>0 else None,round(float(nav[-1]),2),round(d.exposure.mean(),3),len(t),len(o)]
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
def export_paths(key,cfg,d,t,o):
    old=expected[key]['s']
    assert len(t)==old[5] and len(o)==old[6], (key,len(t),old[5])
    assert round(float(d.nav.iloc[-1]),2)==old[3],(key,d.nav.iloc[-1],old[3])
    days_step=1 if key=='24|100|65|12' else 7
    fills=[]
    if len(t):
        assert abs(float(t.return_pct.mean())*100-old[7])<=.00501
        assert abs(float((t.return_pct>0).mean())*100-old[9])<=.00501
        for row in t.itertuples():
            entry_ix=m.dates.get_loc(row.entry_date)
            code=m.contracts.get_loc(row.contract)
            actual=quote_path(code,entry_ix,cfg.commission)
            hold=int(row.holding_days)
            # Evenly sampled calendar marks strictly before exit; actual execution always last.
            days=np.arange(0,hold,days_step)
            value=row.entry_cost/row.quantity
            vals=(1000*actual[np.minimum(days,len(actual)-1)]/value).round().astype(int).tolist()
            if vals: vals[0]=1000
            # Integer tenths represent value per $100, and exit is stored separately to cents.
            terminal=round(100*(1+row.return_pct),2)
            reason={'profit':0,'roll':1,'expiry_intrinsic':2}[row.reason]
            fills.append([hold,terminal,reason,str(row.entry_date.date()),int(row.quantity),float(row.strike),vals])
        assert sum(f[2]==0 for f in fills)==old[16] and sum(f[2]==1 for f in fills)==old[17]
        assert abs(np.mean([f[1] for f in fills])-100-old[7])<.011
    out=args.paths_dir/(key.replace('|','-')+'.json.gz')
    with gzip.GzipFile(filename=str(out),mode='wb',compresslevel=6,mtime=0) as f:
        f.write(json.dumps({'step':days_step,'fills':fills},separators=(',',':'),allow_nan=False).encode())
    return {'count':len(fills),'bytes':out.stat().st_size}

def compute_config(params):
    tenor,strike,profit,roll=params
    grids={}
    key=f'{tenor}|{strike}|{profit}|{roll}'
    cfg=replace(Config(capital=args.capital,start=args.start,end=args.end),tenor=tenor,moneyness=strike/100,profit=profit/100 if profit else None,roll_months=roll)
    try:
        d,t,e,o=run_options(m,cfg)
        key=f'{tenor}|{strike}|{profit}|{roll}'
        assert np.allclose(d.nav,d.cash+d.option_value,rtol=1e-10)
        assert (d.cash>=-1e-7).all()
        assert np.isclose(d.nav.iloc[-1]-cfg.capital,(t.pnl.sum() if len(t) else 0)+(o.unrealized_pnl.sum() if len(o) else 0),atol=.01)
        if args.paths_dir:
            return key,export_paths(key,cfg,d,t,o)
        grids[key]=summarize(cfg,d,t,o)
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
        first_i=d.index.get_loc(buys.date.min()) if len(buys) else None
        if first_i is not None:
            first_start=d.index[max(0,first_i-1)]
            years=(d.index[-1]-first_start).days/365.25
            active_cagr=100*((d.nav.iloc[-1]/d.nav.iloc[max(0,first_i-1)])**(1/years)-1) if years>0 else None
        else:active_cagr=None
        grids[key]['a']={'avg_weight':round(float(d.option_weight.mean()*100),2),'missing_marks':int(d.missing_marks.sum()),'stale_marks':int(d.stale_marks.sum()),'active_cagr':round(float(active_cagr),2) if active_cagr is not None else None,'first_buy':str(buys.date.min().date()) if len(buys) else None,'buys':len(buys),'actual_strike_median':round(float(np.median(actual_moneyness)),2) if len(buys) else None,'actual_strike_min':round(float(actual_moneyness.min()),2) if len(buys) else None,'actual_strike_max':round(float(actual_moneyness.max()),2) if len(buys) else None,'net_realized_pnl':round(float(t.pnl.sum()),2) if len(t) else 0,'open_unrealized_pnl':round(float(o.unrealized_pnl.sum()),2) if len(o) else 0,'total_premium_paid':round(float(t.entry_cost.sum()),2) if len(t) else 0,'commission':round(float(d.commissions.iloc[-1]),2),'avg_hold_contract_weighted':round(float(np.average(t.holding_days,weights=t.quantity)),1) if len(t) else None,'mean_hold':round(float(t.holding_days.mean()),1) if len(t) else None}
    except Exception as e:
        grids[f'{tenor}|{strike}|{profit}|{roll}']={'error':type(e).__name__+': '+str(e)}
        print('ERROR',cfg,type(e).__name__,str(e),flush=True)

    return key,grids[key]

def checkpoint():
    tmp=args.output.with_suffix('.part')
    tmp.write_text(json.dumps(grids,separators=(',',':'),allow_nan=False))
    tmp.replace(args.output)

if __name__=='__main__':
    if args.resume and args.output.exists():
        grids=json.loads(args.output.read_text())
        grids={k:v for k,v in grids.items() if 'error' not in v}
    pending=[c for c in cfgs if '|'.join(map(str,c)) not in grids]
    # Validate the baseline before dispatching the rest of the grid.
    if pending and pending[0]==(24,100,65,12):
        k,v=compute_config(pending.pop(0))
        if 'error' in v:raise RuntimeError(v['error'])
        grids[k]=v
        checkpoint()
        print('Baseline',k,v.get('s',v),flush=True)
    def collect(results):
        for k,v in results:
            grids[k]=v
            if len(grids)%25==0:
                print(len(grids),len(cfgs),'elapsed',round(time.time()-t0,1),flush=True)
                checkpoint()
    if args.workers>1 and pending:
        from multiprocessing import get_context
        with get_context('fork').Pool(args.workers) as pool:
            collect(pool.imap_unordered(compute_config,pending,chunksize=5))
    else:
        collect(map(compute_config,pending))
    checkpoint()
    print('complete',len(grids),args.output.stat().st_size,flush=True)
