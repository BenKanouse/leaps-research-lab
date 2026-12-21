"""Cash-funded LEAPS-only account; shares the prepared historical chain and quote policies
of the original research lab engine. No equity holdings, leverage borrowing or external contributions.
The scheduled budget accumulates when entries are unavailable, with each month adding 1/tranches
of current sleeve NAV. Purchases use only unreserved cash and available quoted size.
"""
import math
import numpy as np
import pandas as pd
from engine import Market, Config, Lot, periods, MULT

def run_options(m:Market,cfg:Config):
    cfg.validate()
    ii=np.flatnonzero((m.dates>=cfg.start)&(m.dates<=cfg.end))
    if len(ii)<2:raise ValueError('Need >=2 sessions')
    cash=float(cfg.capital); reserve=0.; pending_budget=0.
    lots=[]; trades=[]; events=[]; daily=[]
    comm=spread_cost=equity_cost=0.
    schedule=periods(m.dates,cfg.frequency)
    def liquid():return sum(l.qty*MULT*l.bid for l in lots)
    def optdelta(i):return sum(l.qty*MULT*l.delta*m.spot[i] for l in lots if i-l.last_i<=cfg.max_missing)
    def wealth():return cash+liquid()
    def evt(i,event,**kw):events.append(dict(date=m.dates[i],event=event,**kw))
    def spend(amount):
        nonlocal cash
        if amount>max(0,cash-reserve)+1e-8:raise RuntimeError('Cash constraint')
        cash-=amount
    def buy(i,code,budget,reason):
        nonlocal comm,spread_cost
        if code is None:
            evt(i,'entry_no_signal',reason=reason);return 0.
        ch=m.chains[i];j=ch.locate(code)
        if not ch.executable(j,cfg,'buy'):
            evt(i,'entry_quote_unavailable',reason=reason,contract=str(m.contracts[code]));return 0.
        # Today's quote only decides whether prior-selected order can fill and its actual size.
        cost=ch.ask[j]*MULT+cfg.commission
        maxcash=max(0,cash-reserve)
        qty=int(math.floor(max(0,min(budget,maxcash))/cost))
        if cfg.cap_quote_size:
            used=sum(l.qty for l in lots if l.code==code and l.entry_i==i)
            qty=min(qty,max(0,int(ch.az[j])-used))
        if qty<=0:
            evt(i,'entry_insufficient_budget_or_size',reason=reason);return 0.
        spend(qty*cost);comm+=qty*cfg.commission
        hs=(ch.ask[j]-ch.bid[j])*MULT/2
        spread_cost+=qty*hs
        lots.append(Lot(code,i,qty,ch.ask[j],ch.strike[j],int(ch.exp[j]),ch.bid[j],ch.delta[j],i,hs))
        evt(i,'buy',reason=reason,contract=str(m.contracts[code]),quantity=qty,price=ch.ask[j],cost=qty*cost)
        return qty*cost
    def sell(i,l,qty,bid,reason,halfspread,settled=False):
        nonlocal cash,comm,spread_cost
        fee=0 if settled else cfg.commission*qty
        proceeds=bid*MULT*qty-fee;cash+=proceeds;comm+=fee;spread_cost+=qty*halfspread
        cost=(l.ask*MULT+cfg.commission)*qty
        trades.append(dict(contract=str(m.contracts[l.code]),entry_signal_date=m.dates[l.entry_i-1] if l.entry_i else pd.NaT,
            entry_date=m.dates[l.entry_i],exit_date=m.dates[i],expiry=pd.Timestamp(np.datetime64(int(l.exp),'D')),strike=l.strike,
            quantity=qty,entry_ask=l.ask,exit_bid=bid,entry_cost=cost,exit_proceeds=proceeds,pnl=proceeds-cost,
            return_pct=proceeds/cost-1,holding_days=(m.dates[i]-m.dates[l.entry_i]).days,reason=reason,
            commission=qty*cfg.commission+fee,estimated_spread_cost=qty*(l.entry_spread+halfspread),settlement=settled))
        l.qty-=qty;evt(i,'sell',reason=reason,contract=str(m.contracts[l.code]),quantity=qty,price=bid,proceeds=proceeds)
        return max(proceeds,0)
    for step,i in enumerate(ii):
        i=int(i);ch=m.chains[i]
        if step:
            cash*=1+cfg.rf/252
        entry=(step==1 or (step>0 and schedule[i]!=schedule[i-1]))
        roll_budget=0.; immediate_budget=0.; gaps=stale_marks=0;used_bid={}
        for l in lots[:]:
            # Exit trigger determined on PRIOR session, not on execution session.
            if step>0 and not l.pending:
                if l.exp-m.daynum[i-1]<=cfg.roll_months*365.25/12:l.pending='roll'
                elif cfg.profit is not None and (l.bid*MULT-cfg.commission)/(l.ask*MULT+cfg.commission)-1>=cfg.profit and l.last_i==i-1 and m.chains[i-1].executable(m.chains[i-1].locate(l.code),cfg,'sell'):
                    l.pending='profit'
            j=ch.locate(l.code)
            if j is not None and ch.valid[j]:
                l.bid=float(ch.bid[j]);l.last_i=i
                if np.isfinite(ch.delta[j]) and 0<=ch.delta[j]<=1:l.delta=float(ch.delta[j])
                if ch.stale[j]:stale_marks+=1
            else:
                gaps+=1
                if i-l.last_i>cfg.max_missing:l.bid=0.
            expiry_session=(m.daynum[i]<=l.exp and (i==len(m.daynum)-1 and m.daynum[i]==l.exp or i+1<len(m.daynum) and m.daynum[i+1]>l.exp))
            if expiry_session:
                p=sell(i,l,l.qty,max(m.spot[i]-l.strike,0.),'expiry_intrinsic',0,True)
                reserve+=p
            elif l.pending and ch.executable(j,cfg,'sell'):
                qty=l.qty
                if cfg.cap_quote_size:qty=min(qty,max(0,int(ch.bs[j])-used_bid.get(l.code,0)))
                if qty:
                    used_bid[l.code]=used_bid.get(l.code,0)+qty
                    p=sell(i,l,qty,float(ch.bid[j]),l.pending,float(ch.ask[j]-ch.bid[j])*MULT/2)
                    if l.pending=='roll':roll_budget+=p
                    elif cfg.reinvest=='immediate':immediate_budget+=p
                    else:reserve+=p
                if l.qty:evt(i,'exit_partial_or_blocked',reason=l.pending,contract=str(m.contracts[l.code]))
            elif l.pending:evt(i,'exit_quote_unavailable',reason=l.pending,contract=str(m.contracts[l.code]))
            if not l.qty:lots.remove(l)
        def headroom():
            return max(0,cash)
        def candidate():
            return m.candidate(i-1,cfg.tenor,cfg.moneyness,cfg.roll_months,cfg.max_spread,cfg.tenor_tolerance,cfg.strike_tolerance,cfg.reject_stale,cfg.cap_quote_size)
        if roll_budget+immediate_budget>0:
            b=roll_budget+immediate_budget
            used=buy(i,candidate(),min(b,headroom()),'roll_or_profit_replacement')
            # Unspent replacement proceeds are held until next scheduled entry.
            reserve+=max(0,b-used)
        if entry:
            pending_budget=min(wealth(),pending_budget+wealth()/cfg.tranches+reserve)
            reserve=0.
            used=buy(i,candidate(),min(pending_budget,headroom()),'scheduled')
            pending_budget=max(0,pending_budget-used)
        # Uninvested capital remains cash; no equity or outside contribution.
        reserve=min(max(reserve,0),cash)
        opt_notional=optdelta(i)
        nav=wealth()
        if nav<0:raise RuntimeError('Negative sleeve value')
        daily.append(dict(date=m.dates[i],nav=nav,cash=cash,option_value=liquid(),
          exposure=opt_notional/nav if nav>0 else 0.,option_weight=liquid()/nav if nav>0 else 0.,lots=len(lots),contracts=sum(l.qty for l in lots),
          missing_marks=gaps,stale_marks=stale_marks,commissions=comm,spread_cost=spread_cost,equity_cost=equity_cost))
    daily=pd.DataFrame(daily).set_index('date')
    open_lots=pd.DataFrame([dict(contract=str(m.contracts[l.code]),entry_date=m.dates[l.entry_i],qty=l.qty,entry_ask=l.ask,
         terminal_bid=l.bid,strike=l.strike,expiry=pd.Timestamp(np.datetime64(int(l.exp),'D')),pending=l.pending,
         unrealized_pnl=l.qty*MULT*(l.bid-l.ask)-l.qty*cfg.commission) for l in lots])
    return daily,pd.DataFrame(trades),pd.DataFrame(events),open_lots
