"""Verify and prepare QQQ historical option data using the original lab methodology."""
from pathlib import Path
import argparse, hashlib, json, subprocess
from concurrent.futures import ThreadPoolExecutor
import duckdb
import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

PIN='37f6c456fe1a4775c875673fb8ef907d5cd2fd66'
def prepare():
    manifest=json.loads((DATA/'source_manifest.json').read_text())
    for f in manifest:
        p=DATA/'raw'/f['name']
        if not p.exists() or p.stat().st_size!=f['size']:raise RuntimeError(f'Missing or truncated: {p}; run prepare.py --download')
        h=hashlib.sha1(f"blob {f['size']}\0".encode())
        with p.open('rb') as stream:
            for block in iter(lambda:stream.read(2**20),b''):h.update(block)
        if h.hexdigest()!=f['sha']:raise RuntimeError(f'Git blob mismatch: {p}')
    con=duckdb.connect()
    con.execute("SET threads=4; SET memory_limit='4GB'")
    opts=str(DATA/'raw/options_*.parquet')
    con.execute(f"""CREATE VIEW raw AS SELECT cast(date AS DATE) AS dt, cast(expiration AS DATE) AS expiry, * EXCLUDE(date,expiration)
      FROM read_parquet('{opts}')""")
    u=con.sql(f"SELECT cast(date as DATE) AS dt, close, adjusted_close, dividend_amount, split_coefficient FROM '{DATA/'raw/underlying_prices.parquet'}' ORDER BY 1").df()
    u=u.set_index('dt'); u.index=pd.DatetimeIndex(u.index)
    bounds=con.sql("SELECT min(dt),max(dt) FROM raw").fetchall()[0]
    days=mcal.get_calendar('NASDAQ').schedule(start_date=bounds[0],end_date=bounds[1]).index
    market=u.reindex(days)
    if market[['close','adjusted_close']].isna().any().any() or (market[['close','adjusted_close']]<=0).any().any():raise ValueError('Invalid benchmark underlying data')
    if not market.split_coefficient.eq(1).all():raise ValueError('Split handling required')
    actual=pd.DatetimeIndex(con.sql("SELECT DISTINCT dt FROM raw ORDER BY dt").df().dt)
    audit=con.sql("""SELECT count(*) AS rows, count(DISTINCT dt) AS quote_days, count(*) FILTER(WHERE type='call') AS calls,
      count(*) FILTER(WHERE bid IS NULL OR ask IS NULL OR NOT isfinite(bid) OR NOT isfinite(ask) OR bid<0 OR ask<=0 OR ask<bid) AS bad_quotes,
      count(*) FILTER(WHERE bid=0) AS zero_bids, count(*) FILTER(WHERE dt>expiry) AS past_expiry,
      count(*) FILTER(WHERE type='call' AND (delta IS NULL OR NOT isfinite(delta) OR delta<0 OR delta>1)) AS bad_call_delta
      FROM raw""").df().iloc[0].to_dict()
    duplicates=con.sql("SELECT coalesce(sum(n-1),0) FROM (SELECT count(*) AS n FROM raw GROUP BY dt,contract_id HAVING count(*)>1)").fetchall()[0][0]
    audit.update(duplicate_rows=int(duplicates),start=str(bounds[0]),end=str(bounds[1]),missing_exchange_dates=[str(d.date()) for d in days.difference(actual)],non_session_quote_dates=[str(d.date()) for d in actual.difference(days)],exchange_sessions=len(days))
    # Announced long-dated contract universe only; include their complete history, not only
    # survivors to end date. Selecting by observed original listing horizon does not determine trades:
    # each entry independently checks that date's quotes and days to expiry.
    con.register('sessions',pd.DataFrame({'dt':days}))
    con.execute("""CREATE TEMP TABLE ids AS SELECT DISTINCT contract_id FROM raw WHERE type='call' AND date_diff('day',dt,expiry)>=245""")
    con.execute("""CREATE TEMP TABLE calls AS
      WITH dedup AS (SELECT dt,expiry,contract_id,strike,bid,ask,bid_size,ask_size,volume,open_interest,delta, count(*) OVER (PARTITION BY dt,contract_id) AS dup
      FROM raw SEMI JOIN ids USING(contract_id) SEMI JOIN sessions USING(dt) WHERE type='call' AND dt<=expiry)
      SELECT *, (count(*) OVER w=5 AND min(bid) OVER w=max(bid) OVER w AND min(ask) OVER w=max(ask) OVER w
        AND coalesce(sum(volume) OVER w,0)=0) AS stale
      FROM (SELECT * FROM dedup WHERE dup=1)
      WINDOW w AS (PARTITION BY contract_id ORDER BY dt ROWS BETWEEN 4 PRECEDING AND CURRENT ROW)""")
    con.execute(f"COPY (SELECT * EXCLUDE(dup) FROM calls ORDER BY dt,contract_id) TO '{DATA/'calls.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    audit['long_universe_rows'],audit['stale_long_quote_rows']=con.sql("SELECT count(*), count(*) FILTER(WHERE stale) FROM calls").fetchall()[0]
    con.register('market_view',market.reset_index(names='dt'))
    audit['economically_implausible_asks']=con.sql("""SELECT count(*) FROM calls c JOIN market_view m ON c.dt=m.dt
       WHERE c.bid>=0 AND c.ask>=c.bid AND c.ask>0 AND
       (c.ask<greatest(m.close-c.strike,0)-greatest(.50,.005*m.close) OR c.ask>m.close+greatest(.50,.005*m.close))""").fetchall()[0][0]
    avail=con.sql("""SELECT year(c.dt) AS year, count(DISTINCT c.dt) AS dates,
       count(DISTINCT c.dt) FILTER (WHERE abs(date_diff('day',c.dt,c.expiry)-365)<=120) AS m12,
       count(DISTINCT c.dt) FILTER (WHERE abs(date_diff('day',c.dt,c.expiry)-548)<=120) AS m18,
       count(DISTINCT c.dt) FILTER (WHERE abs(date_diff('day',c.dt,c.expiry)-730)<=120) AS m24,
       count(DISTINCT c.dt) FILTER (WHERE abs(date_diff('day',c.dt,c.expiry)-1096)<=120) AS m36,
       max(date_diff('day',c.dt,c.expiry)) AS max_dte
       FROM calls c JOIN market_view m ON c.dt=m.dt
       WHERE c.bid>0 AND c.ask>=c.bid AND (c.ask-c.bid)/((c.ask+c.bid)/2)<=0.25
       AND c.delta BETWEEN 0 AND 1 AND c.ask_size>0 AND c.bid_size>0 AND NOT c.stale
       AND c.ask>=greatest(m.close-c.strike,0)-greatest(.50,.005*m.close) AND c.ask<=m.close+greatest(.50,.005*m.close)
       AND abs(c.strike/m.close-1)<=0.06 GROUP BY 1 ORDER BY 1""").df()
    # Raw quote availability regardless of displayed size, to expose early vendor gaps.
    relaxed=con.sql("""SELECT year(c.dt) AS year, count(DISTINCT c.dt) AS quoted_dates,
       count(DISTINCT c.dt) FILTER(WHERE abs(date_diff('day',c.dt,c.expiry)-730)<=120) AS m24_no_size,
       count(DISTINCT c.dt) FILTER(WHERE abs(date_diff('day',c.dt,c.expiry)-1096)<=120) AS m36_no_size,
       count(*) FILTER(WHERE abs(c.strike/m.close-1)<=0.025 AND abs(date_diff('day',c.dt,c.expiry)-730)<=120) AS atm24_rows,
       count(*) FILTER(WHERE abs(c.strike/m.close-1)<=0.025 AND abs(date_diff('day',c.dt,c.expiry)-730)<=120 AND (c.delta<0.05 OR c.delta>0.95)) AS atm24_extreme_deltas
       FROM calls c JOIN market_view m ON c.dt=m.dt WHERE c.bid>0 AND c.ask>=c.bid AND
       (c.ask-c.bid)/((c.ask+c.bid)/2)<=0.25 AND c.delta BETWEEN 0 AND 1 AND NOT c.stale
       AND c.ask>=greatest(m.close-c.strike,0)-greatest(.50,.005*m.close) AND c.ask<=m.close+greatest(.50,.005*m.close)
       AND abs(c.strike/m.close-1)<=0.06 GROUP BY 1 ORDER BY 1""").df()
    avail=avail.merge(relaxed,on='year',how='outer').sort_values('year')

    market.to_csv(DATA/'market.csv',index_label='date')
    audit['source_commit']=PIN
    (DATA/'audit.json').write_text(json.dumps(audit,indent=2,default=int))
    avail.to_csv(DATA/'availability.csv',index=False)
    print(json.dumps(audit,indent=2,default=int));print(avail.to_string(index=False))
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    DATA=parser.parse_args().root.resolve()
    prepare()
