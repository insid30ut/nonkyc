"""Re-run the paper ledger over sampled book depth, without network I/O."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import re
import tempfile

from engine import Engine
from market import Book,Feed
from strategy import BAR, LOOKBACK


def replay_depth(folder,symbol,capital,fee):
    if not re.fullmatch("[A-Z0-9.-]{1,24}_USDT",symbol):
        raise ValueError("Use BASE_USDT")
    snapshot=json.loads((folder/(symbol+".5m.candles.json")).read_text())
    rows=snapshot["rows"]
    times=[r[0]+BAR for r in rows]
    with tempfile.TemporaryDirectory() as tmp:
        f=Feed(tmp)
        f.record=lambda *_:None
        f.rules[symbol]=snapshot["rules"]
        b=f.books[symbol]=Book()
        e=Engine(tmp,f)
        s=e.s
        s.update(budget=capital,cash=capital,equity=capital,costBase=capital,fee=fee,watch=[symbol],grids=[symbol])
        e.command("start")
        samples=0
        try:
            for ext in (".previous",".jsonl"):
                file=folder/(symbol+".5m"+ext)
                if not file.exists():
                    continue
                with file.open() as fh:
                    for line in fh:
                        if not line.endswith("\n"):
                            break
                        now,b.seq,bids,asks,*live=json.loads(line)
                        end=bisect_right(times,now)
                        if end<LOOKBACK or now-times[end-1]>=BAR:
                            continue
                        # Older recordings hold no forming candle and replay closed bars only.
                        f.live=lambda *_,bar=live[0] if live else None:bar
                        f.rows[symbol]=rows[end-LOOKBACK:end]
                        b.bids,b.asks=dict(bids),dict(asks)
                        f.checked[symbol]=b.stamp=now
                        # Recorded books are sampled, so use the next snapshot as the
                        # execution opportunity and drop orders across recording gaps.
                        if symbol in s["pending"] and 0<now-s["pending"][symbol]["time"]<25:
                            s["pending"][symbol]["time"]=now-2
                        e.tick(now)
                        samples+=1
            return dict(symbol=symbol,samples=samples,closed=s["completed"],open=len(s["positions"]),
                        netUSDT=s["equity"]+s["reserve"]-capital)
        finally:
            e.db.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("symbol")
    parser.add_argument("--capital",type=float,default=40)
    parser.add_argument("--fee",type=float,default=.2)
    args=parser.parse_args()
    print(replay_depth(Path(__file__).parent/"data",args.symbol,args.capital,args.fee))
