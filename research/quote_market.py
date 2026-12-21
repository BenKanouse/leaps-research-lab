"""Quote-only form of the original research Market. No equity returns used."""
from pathlib import Path
import duckdb,numpy as np,pandas as pd
from engine import Market,Chain

class QuoteMarket(Market):
    def __init__(self,root):
        root=Path(root)
        self.market=pd.read_csv(root/'market.csv',parse_dates=['date']).set_index('date')
        self.dates=self.market.index
        self.daynum=self.dates.to_numpy(dtype='datetime64[D]').astype('int32')
        self.spot=self.market.close.to_numpy()
        con=duckdb.connect()
        con.execute("SET threads=4; SET memory_limit='4GB'")
        d=con.sql(f"SELECT dt,expiry,contract_id,strike,bid,ask,bid_size,ask_size,delta,stale FROM '{root/'calls.parquet'}' ORDER BY dt,contract_id").df()
        codes,self.contracts=pd.factorize(d.contract_id,sort=True)
        d['code']=codes
        d=d.drop(columns=['contract_id'])
        self.chain={pd.Timestamp(dt):Chain(g) for dt,g in d.groupby('dt',sort=False)}
        self.empty=Chain(d.iloc[:0])
        self.chains=[self.chain.get(dt,self.empty) for dt in self.dates]
        for i,ch in enumerate(self.chains):
            tolerance=max(.50,.005*self.spot[i])
            ch.valid &= (ch.ask>=np.maximum(self.spot[i]-ch.strike,0)-tolerance)&(ch.ask<=self.spot[i]+tolerance)
        del d;con.close()
