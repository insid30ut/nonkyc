"""Compare strategies on an earlier and a later period, with costs shown separately."""
import argparse
import json
from pathlib import Path
import re
import time

import httpx

from market import ROOT
from strategy import BAR, LOOKBACK, PROFILES, replay

PAGE=5000  # documented maximum candles per request


def download(symbol,days,get,now,pause=1.2):
    """Page backwards through closed candles. get(path,params) returns JSON."""
    rules=get("info",dict(symbol=symbol))
    if rules["symbol"].replace("/","_")!=symbol:
        raise ValueError("Symbol mismatch")
    rows={}
    end=int(now//BAR)*BAR
    start=end-days*86400
    while end>start:
        begin=max(start,end-PAGE*BAR)
        time.sleep(pause)
        raw=get("candles",{"symbol":symbol,"resolution":BAR//60,"from":begin,"to":end})
        batch={int(b["time"])//1000:[int(b["time"])//1000,*[float(b[k]) for k in ("open","high","low","close","volume")]]
               for b in raw["bars"]}
        batch={t:r for t,r in batch.items() if begin<=t<end}
        if not batch:
            break
        rows.update(batch)
        end=begin
    if not rows:
        raise ValueError("No history")
    return dict(rows=[rows[t] for t in sorted(rows)],rules=rules)


def compare(symbol,rows,rules,budget,fee,profile="Balanced",split=.6):
    """The later replay warms up on earlier bars but only trades later ones."""
    cut=int(len(rows)*split)
    warm=LOOKBACK*PROFILES[profile][1]//BAR
    parts={}
    for name,part in (("Earlier",rows[:cut]),("Later",rows[cut-warm:])):
        r=replay(symbol,part,rules,budget,fee,profile)
        # Signals use at most 20% of the budget, so full-budget holding is not like for like.
        r["holdMatched"]=r["hold"]*.2
        parts[name]=r
    return parts


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols",nargs="+")
    parser.add_argument("--fetch",type=int,metavar="DAYS",help="download this many days first")
    parser.add_argument("--capital",type=float,default=40)
    parser.add_argument("--fee",type=float,default=.2,help="percent per fill")
    parser.add_argument("--profile",choices=PROFILES,default="Balanced")
    args=parser.parse_args()
    data=Path(__file__).parent/"data"
    data.mkdir(exist_ok=True)

    def get(path,params):
        r=httpx.get(ROOT+path,params=params,timeout=20)
        r.raise_for_status()
        return r.json()

    for symbol in args.symbols:
        if not re.fullmatch("[A-Z0-9.-]{1,24}_USDT",symbol):
            parser.error("Use BASE_USDT")
        # Separate file: the running bot owns the .5m recordings.
        history=data/(symbol+".history.json")
        if args.fetch:
            history.write_text(json.dumps(download(symbol,args.fetch,get,time.time())))
        source=history if history.exists() else data/(symbol+".5m.candles.json")
        saved=json.loads(source.read_text())
        title=saved["rules"].get("primaryName") or symbol
        print(f'\n{symbol} ({title}), {len(saved["rows"])} candles from {source.name}')
        for period,r in compare(symbol,saved["rows"],saved["rules"],args.capital,args.fee/100,args.profile).items():
            print(f'{period}: holding {r["hold"]:+.2f}% with the full budget, {r["holdMatched"]:+.2f}% with 20% of it')
            print(f'  {"":18}trades  before costs   costs     net')
            for x in r["results"]:
                print(f'  {x["name"]:18}{x["trades"]:6}{x["gross"]:+13.2f}%{x["costs"]:7.2f}%{x["pnl"]:+7.2f}%')


if __name__=="__main__":
    main()
