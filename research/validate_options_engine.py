"""Run from the Site checkout: python research/validate_options_engine.py /path/to/leaps_research"""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from engine import Market,Config
from options_engine import run_options
from quote_market import QuoteMarket

m=QuoteMarket(Path(sys.argv[2]).resolve()) if len(sys.argv)>2 else Market()
cfg=Config(capital=50000,start=sys.argv[3] if len(sys.argv)>3 else "2008-01-02",end="2025-12-12")
d,t,e,o=run_options(m,cfg)
assert d.nav.iloc[0]==50000
assert np.allclose(d.nav,d.cash+d.option_value)
assert (d.cash>=-1e-8).all()
assert np.allclose(d.nav.iloc[-1]-cfg.capital,t.pnl.sum()+o.unrealized_pnl.sum())
assert np.allclose(t.return_pct,t.exit_proceeds/t.entry_cost-1)
assert (t.quantity==t.quantity.round()).all()
assert (t.entry_signal_date<t.entry_date).all()
assert (t.exit_date<=t.expiry).all()
for side in ['buy','sell']:
    fills=e[(e.event==side)&(e.reason!='expiry_intrinsic')]
    for (dt,contract),g in fills.groupby(['date','contract']):
        i=m.dates.get_loc(dt)
        code=m.contracts.get_loc(contract)
        ch=m.chains[i];j=ch.locate(code)
        assert ch.executable(j,cfg,side)
        assert np.allclose(g.price,ch.ask[j] if side=='buy' else ch.bid[j])
        assert g.quantity.sum()<=(ch.az[j] if side=='buy' else ch.bs[j])
years=(d.index[-1]-d.index[0]).days/365.25
cagr=100*((d.nav.iloc[-1]/d.nav.iloc[0])**(1/years)-1)
print('Baseline initial/ending NAV: ',d.nav.iloc[0],d.nav.iloc[-1])
print('CAGR: ',cagr,'max drawdown: ',100*(d.nav/d.nav.cummax()-1).min())
print('Validated cash ledger, historical execution quotes, size and no look-ahead entries for',len(t),'closed fills')

print("Missing/invalid quote lot-days:", int(d.missing_marks.sum()))
if len(sys.argv)>2:
    from dataclasses import replace
    assert round(cagr,2)==46.92 and round(100*(d.nav/d.nav.cummax()-1).min(),2)==-95.51
    for limit in [20,9999]:
        alt,_,_,_=run_options(m,replace(cfg,max_missing=limit))
        print("Sensitivity max_missing",limit,"CAGR",100*((alt.nav.iloc[-1]/alt.nav.iloc[0])**(1/years)-1),"max drawdown",100*(alt.nav/alt.nav.cummax()-1).min())
    # Separately test SPY over exactly the same dates.
    spy=Market()
    sd,st,_,_=run_options(spy,cfg)
    print("Matched-period SPY CAGR",100*((sd.nav.iloc[-1]/sd.nav.iloc[0])**(1/years)-1),"drawdown",100*(sd.nav/sd.nav.cummax()-1).min(),"closed fills",len(st))
