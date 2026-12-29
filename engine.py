import json
import logging
import sqlite3
import time
import uuid
from pathlib import Path

from strategy import setup, size, exit_now, enough, rounded, SLIP, PROFILES, profile_bars
from orders import PaperOrders, LadderTooSmall
from intraday import analyze

VERSION="v4-intraday"
PREVIEW="BTC_USDT"
WAIVERS=("time","trades")
log=logging.getLogger("uvicorn.error")


def initial():
    return dict(version=VERSION, running=False, emergency=False, cooldown=0, budget=40.,
                cash=40., equity=40., reserve=0., reinvest=0., daily=0., day=None, baseline=40.,
                hours=0., completed=0, backtested=False, protected=False, waived=dict.fromkeys(WAIVERS,False),
                watch=[], positions=[], events=[], trades=[], alerts=dict(windows=False,discord=False,email=False),
                fee=.2, report=None, pending={}, entered={}, costBase=40., tracking=False,
                orders={},grids=[],lastFillSeq={},profile="Balanced",autoGrid=True)


def gates(s):
    return dict(time=s["hours"]>=336 or s["waived"]["time"], trades=s["completed"]>=50 or s["waived"]["trades"],
                backtest=s["backtested"], safety=not s["emergency"] and not s["cooldown"],
                protection=False, manualActivation=False)


class Engine(PaperOrders):
    def __init__(self,folder,feed):
        self.feed=feed
        self.db=sqlite3.connect(Path(folder)/"vector.sqlite")
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY,data TEXT);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,data TEXT);
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY,channel TEXT,message TEXT,attempts INTEGER DEFAULT 0,due REAL DEFAULT 0);
        """)
        row=self.db.execute("SELECT data FROM state").fetchone()
        self.s=json.loads(row[0]) if row else initial()
        self.markets={}
        self.last=None
        self.recorded={}
        self.last_ok=None
        self.analyzed={}
        self.outages={}
        self.failure=""
        s=self.s
        if "waived" not in s:
            s["waived"]=dict.fromkeys(WAIVERS,s.pop("early",False))
        if s["version"]!=VERSION:
            if "orders" not in s:
                s.update(orders={},grids=list(s["watch"]),lastFillSeq={},profile="Balanced",autoGrid=True)
            s["previousValidation"]={k:s[k] for k in ("version","hours","completed","report","waived","backtested")}
            self.invalidate()
        if s["pending"]:
            s["pending"].clear()
            self.log("Restart cancelled outstanding paper entries")
        if s["report"] and s["report"]["status"]=="Running":
            s["report"]=None
        self.save()

    def save(self):
        self.db.execute("REPLACE INTO state VALUES(1,?)",(json.dumps(self.s,allow_nan=False),))
        self.db.commit()

    def rollback(self):
        """Discard a half-applied tick and return to the last saved ledger."""
        self.db.rollback()
        saved=json.loads(self.db.execute("SELECT data FROM state").fetchone()[0])
        if saved["report"] and saved["report"]["status"]=="Running":
            saved["report"]=None  # its worker holds the discarded report
        self.s.clear()
        self.s.update(saved)

    def step(self,now):
        """Run one tick. On any error, restore the ledger and lock trading."""
        outages,analyzed=dict(self.outages),dict(self.analyzed)
        try:
            self.tick(now)
            self.failure=""
            return True
        except Exception as exc:
            if self.failure!=repr(exc):
                log.exception("Paper engine stopped")
                self.failure=repr(exc)
            self.rollback()
            self.outages,self.analyzed=outages,analyzed
            if not self.s["emergency"]:
                self.command("emergency")
            return False

    def log(self,msg,notify=True):
        e=dict(time=time.time(),message=msg)
        self.s["events"]=[e,*self.s["events"][:149]]
        self.db.execute("INSERT INTO history(data) VALUES(?)",(json.dumps(e),))
        if notify:
            for channel,on in self.s["alerts"].items():
                if on:
                    self.db.execute("INSERT INTO alerts(channel,message) VALUES(?,?)",(channel,msg))

    def invalidate(self):
        self.s.update(version=VERSION,hours=0.,completed=0,waived=dict.fromkeys(WAIVERS,False),backtested=False,report=None)
        self.last=None
        self.log("New validation run started",False)

    def symbols(self):
        return set(self.s["watch"]) | {p["symbol"] for p in self.s["positions"]}

    def command(self,action):
        s=self.s
        if action=="start":
            if s["emergency"] or s["cooldown"] or not s["watch"]:
                raise ValueError("Add a watchlist pair and clear active locks before starting.")
            s["running"]=True
        elif action in ("pause","emergency"):
            s["running"]=False
            self.freeze()
            if action=="emergency":
                s["emergency"]=True
        elif action=="reset":
            if not s["emergency"]:
                raise ValueError("No emergency lock")
            s.update(emergency=False,running=False)
        else:
            raise ValueError("Unknown action")
        self.last=None
        self.log("Paper engine • "+action)
        self.save()

    def view(self):
        return dict(self.s,markets=self.markets,gates=gates(self.s),interval=PROFILES[self.s["profile"]][1],
                    reserved=self.reserved(),slots=len(self.slots()))

    def market(self,sym,now):
        f=self.feed
        rows=f.rows.get(sym,[])
        book=f.books.get(sym)
        rule=f.rules.get(sym,{})
        price=float(rule.get("lastPrice") or 0)
        spread=0
        if book and book.valid(now):
            bid,ask=max(book.bids),min(book.asks)
            price=(bid+ask)/2
            spread=(ask-bid)/price
        profile=self.s["profile"]
        rows=profile_bars(rows,profile)
        interval=PROFILES[profile][1]
        signal=setup(rows,spread,None,profile)
        issue=f.issue(sym,now)
        if not issue and (not rows or now-rows[-1][0]>=2*interval):
            issue="Waiting for the latest strategy candle"
        if not issue and signal["reason"].startswith("Gap in"):
            issue=signal["reason"]
        fast=None
        if sym in f.tapes:
            fast,entry=analyze(f.tapes[sym],book,f.rows.get(sym,[]),now,profile,self.s["fee"]/100,signal)
            if entry and not issue and (signal["reason"] or entry["score"]>signal["score"]):
                signal.update(entry)
            if issue:
                fast["reason"]=issue
        if issue:
            signal["reason"]=issue
        updated=book.stamp if book and book.valid(now) else f.last_book.get(sym)
        stamp=rows[-1][0] if rows else 0
        if signal.get("fastEntry"):
            stamp=int(now//60-1)*60
        return dict(signal,fast=fast,entryStamp=stamp,price=price,change=float(rule.get("changePercent") or 0),
                    fresh=not issue,updated=updated,candles=rows[-7*86400//interval:])

    def explain(self,syms,now):
        s=self.s
        blocked=sorted(k for k in syms if not self.markets[k]["fresh"])
        held={p["symbol"] for p in s["positions"]}
        for sym,m in self.markets.items():
            if sym not in s["watch"]:
                decision="Exit only" if sym in held else "Preview only • outside watchlist"
            elif s["emergency"]:
                decision="Emergency lock"
            elif s["cooldown"]:
                decision="Daily loss cooldown"
            elif not s["running"]:
                decision="Paper trading paused"
            elif not m["fresh"]:
                decision=m["reason"]
            elif sym in held:
                decision="Managing open position"
            elif blocked:
                decision="Entries suspended • waiting for "+", ".join(blocked)
            elif sym in s["pending"]:
                decision="Paper buy queued"
            elif sym in s["orders"]:
                decision=f'{len(s["orders"][sym])} resting paper buys • waiting for ask to reach limit'
            elif len(self.slots())>=3:
                decision="All three slots in use"
            elif m["candles"] and s["entered"].get(sym,-1)>=m["entryStamp"]:
                decision="Entry already attempted this candle"
            else:
                decision=m["reason"] or "Checking order limits"
            m["decision"]=decision
            if sym not in syms:
                continue
            if not m["fresh"]:
                start,alerted=self.outages.setdefault(sym,(now,False))
                if now-start>=20 and not alerted:
                    self.log(f'{sym} • {m["reason"]} • entries suspended')
                    self.outages[sym]=(start,True)
                continue
            if self.outages.pop(sym,(0,False))[1]:
                self.log(f"{sym} • market data restored",False)
            stamp=int(now//60)*60 if m["fast"] and s["profile"]!="Conservative" else m["candles"][-1][0]
            if s["running"] and self.analyzed.get(sym)!=stamp:
                label="1m" if m.get("fastEntry") else str(PROFILES[s["profile"]][1]//60)+"m"
                detail=" • "+m["fast"]["reason"] if m["fast"] else ""
                self.log(f'{sym} • {label} • {m["strategy"] or "Warming up"} {m["score"]}/100 • {decision}{detail}',False)
                self.analyzed[sym]=stamp

    def fill(self,sym,side,q,price,strategy,pnl=0):
        s=self.s
        t=dict(id=uuid.uuid4().hex,time=time.time(),symbol=sym,side=side,qty=q,
               price=price,fee=price*q*s["fee"]/100,pnl=pnl,strategy=strategy)
        self.db.execute("INSERT INTO history(data) VALUES(?)",(json.dumps(t),))
        s["trades"]=[t,*s["trades"][:249]]
        self.log(f"Paper {side} • {sym} • {strategy}")

    def capital(self):
        s=self.s
        return max(0,min(s["costBase"],s["cash"]+sum(p["basis"] for p in s["positions"])))

    def buy(self,sym,order):
        s=self.s
        m=self.markets[sym]
        if not m["fresh"] or m["reason"] or m["strategy"]!=order["strategy"]:
            return
        book=self.feed.books[sym]
        rule=self.feed.rules[sym]
        ask=min(book.asks)
        price=ask*(1+SLIP)
        fee=s["fee"]/100
        q=rounded(min(order["qty"],book.asks[ask],size(order,price,self.capital(),s["cash"]-self.reserved(),fee,rule)),
                  rule["quantityDecimals"])
        if not q or not enough(q,order["stop"]*(1-SLIP),rule):
            return
        cost=price*q*(1+fee)
        s["cash"]-=cost
        s["positions"].append(dict(symbol=sym,entry=price,qty=q,stop=order["stop"],
            target=order["target"],atr=order["atr"],strategy=order["strategy"],basis=cost,
            cycle=0,mark=max(book.bids),opened=order["time"]))
        self.fill(sym,"buy",q,price,order["strategy"])

    def sell(self,p,book):
        s=self.s
        sym=p["symbol"]
        rule=self.feed.rules.get(sym)
        if not rule:
            return  # after a restart the book can arrive before the market rules
        self.cancel(sym,"position exiting")
        best=max(book.bids)
        if p.get("lastSeq")==book.seq:
            return
        p["lastSeq"]=book.seq
        steps=p.get("steps",[])
        scale_out=(len(steps)>1 and best>=p["target"] and not p.get("closing")
                   and enough(steps[-1],best,rule) and enough(p["qty"]-steps[-1],p["stop"],rule))
        requested=steps[-1] if scale_out else p["qty"]
        p["closing"]=not scale_out
        if not enough(p["qty"],best,rule):
            if not p.get("dust"):
                self.log("Exit below exchange minimum • "+sym)
                p["dust"]=True
            return
        q=total=0
        for price,available in sorted(book.bids.items(),reverse=True):
            if scale_out and price<p["target"]:
                break
            take=min(available,requested-q)
            total+=take*price*(1-SLIP)
            q+=take
            if q>=requested:
                break
        if q<=0:
            return
        proceeds=total*(1-s["fee"]/100)
        basis=p["basis"]*q/p["qty"]
        pnl=proceeds-basis
        s["cash"]+=proceeds
        p["cycle"]+=pnl
        p["basis"]-=basis
        p["qty"]=round(max(0,p["qty"]-q),int(rule["quantityDecimals"]))
        if scale_out:
            steps[-1]=round(steps[-1]-q,int(rule["quantityDecimals"]))
            if steps[-1]<=0:
                steps.pop()
                p["target"]=rounded(p["target"]+p["atr"],rule["priceDecimals"],True)
        self.fill(sym,"sell",q,total/q,p["strategy"],pnl)
        if p["qty"]<=0:
            s["positions"].remove(p)
            s["completed"]+=1
        surplus=max(0,s["cash"]+sum(x["basis"] for x in s["positions"])-s["costBase"])
        reserved=surplus*(1-s["reinvest"]/100)
        s["reserve"]+=reserved
        s["cash"]-=reserved
        s["costBase"]+=surplus-reserved

    def tick(self,now):
        s=self.s
        syms=self.symbols()
        self.markets={sym:self.market(sym,now) for sym in sorted(syms|{PREVIEW})}
        ok=bool(syms) and all(self.markets[x]["fresh"] for x in syms)
        if ok and s["running"] and not s["emergency"] and not s["cooldown"]:
            if self.last is not None and 0<now-self.last<5:
                s["hours"]+=(now-self.last)/3600
            self.last=now
        else:
            self.last=None
        for sym in syms:
            if self.markets[sym]["fresh"] and now-self.recorded.get(sym,0)>=15:
                self.feed.record(sym,now)
                self.recorded[sym]=now
        for p in list(s["positions"]):
            book=self.feed.books.get(p["symbol"])
            if book and book.valid(now):
                p["mark"]=max(book.bids)
                if p["mark"]<=p["stop"]:
                    p["stopped"]=True  # a triggered stop finishes even during Emergency Stop
                trigger=p.get("stopped") or (not s["emergency"] and exit_now(p,p["mark"]))
                if trigger:
                    if self.markets[p["symbol"]]["candles"]:
                        s["entered"][p["symbol"]]=int(now//60-1)*60
                    self.sell(p,book)
        s["equity"]=s["cash"]+sum(p["qty"]*p["mark"] for p in s["positions"])
        total=s["equity"]+s["reserve"]
        day=int(now//86400)
        if s["day"]!=day:
            s.update(day=day,baseline=s["equityBeforeTick"] if "equityBeforeTick" in s else total,
                     dayBudget=self.capital())
        s["daily"]=total-s["baseline"]
        s["equityBeforeTick"]=total
        # A reported remainder below the exchange minimum is a known balance. It keeps its slot.
        reconciled=(s["cash"]>=0 and all(p["qty"]>0 and p["basis"]>0 for p in s["positions"])
                    and not s["pending"])
        if s["cooldown"] and now>=s["cooldown"] and ok and reconciled and not s["emergency"] and s["daily"]>-.02*s["dayBudget"]:
            s["cooldown"]=0
            self.log("Daily cooldown cleared after safety checks")
        if not s["cooldown"] and s["daily"]<=-.02*s["dayBudget"]+1e-10 and s["dayBudget"]>0:
            s["cooldown"]=now+86400
            self.freeze()
            self.log("Daily loss threshold reached • 24 hour pause")
        pending=s["pending"]
        s["pending"]={}
        for sym,group in list(s["orders"].items()):
            if now>=group[0]["expires"] or sym not in s["watch"]:
                self.cancel(sym,"expired or removed")
        if ok and s["running"] and not s["cooldown"] and not s["emergency"]:
            self.match(now)
            for sym,o in pending.items():
                if sym in s["watch"] and 0<now-o["time"]<6:
                    self.buy(sym,o)
            held={p["symbol"] for p in s["positions"]}
            for sym in sorted(s["watch"],key=lambda k:-self.markets[k]["score"]):
                m=self.markets[sym]
                group=s["orders"].get(sym)
                interval=60 if m.get("fastEntry") else PROFILES[s["profile"]][1]
                if group and (group[0]["strategy"]!="Micro-grid" or group[0]["time"]>=m["entryStamp"]+interval):
                    continue
                if sym not in self.slots() and len(self.slots())>=3:
                    continue
                if sym in held or m["reason"] or s["entered"].get(sym,-1)>=m["entryStamp"]:
                    continue
                if sym in s["grids"] and not group and sym not in s["entered"]:
                    # Prefer a starter ladder. A market minimum may allow a single
                    # qualifying signal even when two ladder levels won't fit.
                    try:
                        group=self.plan_orders(sym,now)
                    except LadderTooSmall:
                        pass
                    except ValueError as exc:
                        m["reason"]=str(exc)
                        continue
                    else:
                        self.post_orders(sym,group)
                        continue
                free=s["cash"]-self.reserved(sym)
                price=min(self.feed.books[sym].asks)*(1+SLIP)
                q=size(m,price,self.capital(),free,s["fee"]/100,self.feed.rules[sym])
                if q:
                    self.cancel(sym,"qualifying signal")
                    s["pending"][sym]=dict({k:m[k] for k in ("strategy","atr","stop","target","reason")},
                                           time=now,qty=q,id=uuid.uuid4().hex,cost=price*q*(1+s["fee"]/100))
                    s["entered"][sym]=m["entryStamp"]
                else:
                    m["reason"]="Order fails size, minimum value or net profit checks"
            self.seed(now)
        self.explain(syms,now)
        self.save()
