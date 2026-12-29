"""Run the paper engine on the public feed in a throwaway ledger and report uptime."""
import argparse
import asyncio
from collections import Counter
import json
import tempfile
import time

from app import run
from engine import Engine
from market import Feed


async def soak(pairs,minutes,profile):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        e=Engine(tmp,Feed(tmp))
        e.s.update(watch=pairs,grids=list(pairs),profile=profile)
        e.command("start")
        reasons={p:Counter() for p in pairs}
        ready={}
        live=Counter()
        begin=time.time()
        ticks=0
        tick=e.tick
        def watch(now):
            nonlocal ticks
            tick(now)
            ticks+=1
            for p in pairs:
                m=e.markets[p]
                if m["fresh"]:
                    ready.setdefault(p,now-begin)
                if p in ready:
                    live[p]+=m["live"] is not None
                    reasons[p]["ready" if m["fresh"] else m["reason"]]+=1
        e.tick=watch
        job=asyncio.create_task(run(e))
        await asyncio.sleep(minutes*60)
        job.cancel()
        await asyncio.gather(job,return_exceptions=True)
        print(json.dumps(dict(minutes=minutes,ticks=ticks,secondsToReady=ready,afterReady=reasons,
            formingCandle=live,emergency=e.s["emergency"],connectedMinutes=e.s["hours"]*60,
            openOrders={k:len(v) for k,v in e.s["orders"].items()},
            positions=[(p["symbol"],p["strategy"]) for p in e.s["positions"]],
            fills=[(t["symbol"],t["side"],t["strategy"],round(t["pnl"],4)) for t in e.s["trades"]],
            decisions={p:e.markets[p]["decision"] for p in pairs},
            events=[x["message"] for x in e.s["events"][:60]]),indent=1))
        e.db.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("pairs",nargs="+")
    parser.add_argument("--minutes",type=float,default=12)
    parser.add_argument("--profile",default="Active")
    args=parser.parse_args()
    asyncio.run(soak(args.pairs,args.minutes,args.profile))
