"""Persistent simulated entries. No exchange credentials or private API."""
import uuid

from strategy import SLIP, enough, rounded


class LadderTooSmall(ValueError):
    pass


class PaperOrders:
    def slots(self):
        s=self.s
        return set(s["pending"]) | set(s["orders"]) | {p["symbol"] for p in s["positions"]}

    def reserved(self,exclude=None):
        s=self.s
        return sum(o["cost"] for key,group in s["orders"].items() if key!=exclude for o in group)+sum(
            o.get("cost",0) for o in s["pending"].values())

    def cancel(self,sym,reason):
        if self.s["orders"].pop(sym,None):
            self.log(f"{sym} • paper buys cancelled • {reason}",False)

    def freeze(self):
        self.s["pending"].clear()
        for sym in list(self.s["orders"]):
            self.cancel(sym,"trading suspended")

    def check_market(self,sym,now):
        s=self.s
        if not s["running"] or s["emergency"] or s["cooldown"]:
            raise ValueError("Start paper trading and clear locks before buying.")
        if sym not in s["watch"]:
            raise ValueError("Pair is outside the watchlist.")
        if not all(self.markets.get(k,{}).get("fresh") and self.feed.fresh(k,now) for k in {sym,*(p["symbol"] for p in s["positions"])}):
            raise ValueError("Waiting for fresh data on this pair and open positions.")
        m=self.markets[sym]
        if not m.get("atr"):
            raise ValueError("Waiting for indicator history.")
        book=self.feed.books[sym]
        ask,bid=min(book.asks),max(book.bids)
        mid=(bid+ask)/2
        if (ask-bid)/mid>.01:
            raise ValueError("Spread exceeds 1%.")
        bars=m["candles"]
        if min(mid,bars[-1][4]) < max(bars[-4][4],bars[-1][1])*.97 or m["atr"]/mid>.06:
            raise SharpMove("Sharp decline or high volatility.")
        return mid,ask

    def plan_orders(self,sym,now,mode="grid",amount=None,limit=None):
        s=self.s
        mid,ask=self.check_market(sym,now)
        if sym in s["pending"] or any(p["symbol"]==sym for p in s["positions"]):
            raise ValueError("Position or entry already in progress.")
        if sym not in self.slots() and len(self.slots())>=3:
            raise ValueError("Waiting for a free position slot.")
        rule=self.feed.rules[sym]
        fee=s["fee"]/100
        capital=self.capital()
        budget=min(capital*.2,s["cash"]-self.reserved(sym))
        if amount is not None:
            if not 0<amount<=budget+1e-10:
                raise ValueError(f"Available allocation is {budget:.4f} USDT including fees.")
            budget=min(budget,amount)
        atr=self.markets[sym]["atr"]
        tick=rule["priceDecimals"]
        step=min(.018,max(.005,atr/mid))
        if mode=="grid":
            prices=list(dict.fromkeys(rounded(mid*(1-step*x),tick) for x in (1,3,6,10)))
        elif mode=="limit":
            if not 0<limit<mid:
                raise ValueError("Enter a limit below the current midpoint.")
            prices=[rounded(limit,tick)]
        else:
            prices=[ask*(1+SLIP)]
        minimum=2 if mode=="grid" else 1
        while len(prices)>=minimum:
            stop=rounded(prices[-1]-max(1.6*atr,prices[-1]*.008),tick)
            if stop<=0 or stop>=max(self.feed.books[sym].bids):
                break
            # Entire basket, including outstanding rungs, must fit one loss budget.
            loss_fraction=sum(1-stop*(1-fee)*(1-SLIP)/(p*(1+fee)) for p in prices)/len(prices)
            allocation=min(budget,capital*.005/loss_fraction)/len(prices)
            orders=[]
            for price in prices:
                q=rounded(allocation/(price*(1+fee)),rule["quantityDecimals"])
                if mode=="buy":
                    q=rounded(min(q,self.feed.books[sym].asks[ask]),rule["quantityDecimals"])
                if not enough(q,price,rule) or not enough(q,stop*(1-SLIP),rule):
                    break
                strategy={"grid":"Micro-grid","buy":"Manual buy","limit":"Manual limit"}[mode]
                orders.append(dict(id=uuid.uuid4().hex,symbol=sym,price=price,qty=q,
                    cost=q*price*(1+fee),strategy=strategy,time=now,stop=stop,atr=atr,
                    expires=now+(1800 if mode=="grid" else 86400),anchor=mid))
            if len(orders)==len(prices):
                return orders
            prices.pop()
        raise LadderTooSmall("Exchange minimum or risk budget prevents this order.")

    def manual(self,sym,now,mode,amount=None,limit=None):
        group=self.plan_orders(sym,now,mode,amount,limit)
        s=self.s
        self.cancel(sym,"replaced by user")
        if mode=="grid":
            if sym not in s["grids"]:
                s["grids"].append(sym)
        elif sym in s["grids"]:
            s["grids"].remove(sym)
        if mode=="buy":
            o=group[0]
            self.receive(o,o["qty"],o["price"],now)
        else:
            self.post_orders(sym,group)

    def post_orders(self,sym,group):
        self.s["orders"][sym]=group
        self.log(f'{sym} • {len(group)} paper limit buys placed',False)

    def receive(self,o,q,price,now):
        s=self.s
        sym=o["symbol"]
        cost=q*price*(1+s["fee"]/100)
        pos=next((p for p in s["positions"] if p["symbol"]==sym),None)
        if pos is None:
            pos=dict(symbol=sym,strategy=o["strategy"],qty=0,entry=0,stop=o["stop"],atr=o["atr"],
                     basis=0,cycle=0,opened=now,mark=max(self.feed.books[sym].bids))
            s["positions"].append(pos)
        pos["entry"]=(pos["entry"]*pos["qty"]+price*q)/(pos["qty"]+q)
        pos["qty"]+=q
        pos["basis"]+=cost
        fee=s["fee"]/100
        pos["target"]=rounded(pos["entry"]*(1+fee)*1.005/((1-fee)*(1-SLIP))+pos["atr"],
                              self.feed.rules[sym]["priceDecimals"],True)
        if o["strategy"]=="Micro-grid":
            # Each additional fill creates a sell step above the blended basis.
            pos.setdefault("steps",[]).append(q)
        s["cash"]-=cost
        self.fill(sym,"buy",q,price,o["strategy"])

    def match(self,now):
        s=self.s
        for sym,group in list(s["orders"].items()):
            o=group[0]
            pos=next((p for p in s["positions"] if p["symbol"]==sym),None)
            if sym not in s["watch"] or now>=o["expires"]:
                self.cancel(sym,"expired or removed")
                continue
            try:
                mid,ask=self.check_market(sym,now)
            except SharpMove as exc:
                self.cancel(sym,str(exc))
                continue
            except ValueError:
                continue
            b=self.feed.books[sym]
            if max(b.bids)<=o["stop"] or (pos and pos.get("closing")):
                self.cancel(sym,"stop reached")
                s["entered"][sym]=int(now//60-1)*60
                continue
            if not pos and o["strategy"]=="Micro-grid" and mid>o["anchor"]*1.025:
                self.cancel(sym,"market moved up")
                continue
            basis=(pos["basis"] if pos else 0)+sum(r["cost"] for r in group)
            qty=(pos["qty"] if pos else 0)+sum(r["qty"] for r in group)
            loss=basis-qty*o["stop"]*(1-s["fee"]/100)*(1-SLIP)
            if basis>self.capital()*.2+1e-9 or loss>self.capital()*.005+1e-9 or self.reserved()>s["cash"]+1e-9:
                self.cancel(sym,"risk limits changed")
                continue
            if ask>o["price"] or o["time"]>=now or s["lastFillSeq"].get(sym)==b.seq:
                continue
            rule=self.feed.rules[sym]
            q=rounded(min(o["qty"],b.asks[ask]),rule["quantityDecimals"])
            if not enough(q,o["stop"]*(1-SLIP),rule):
                continue
            self.receive(o,q,min(o["price"],ask*(1+SLIP)),now)
            s["lastFillSeq"][sym]=b.seq
            group.pop(0)  # discard unfilled remainder of a partially filled rung
            if not group:
                del s["orders"][sym]

    def seed(self,now):
        s=self.s
        for sym in sorted(s["grids"],key=lambda k:-self.markets.get(k,{}).get("score",0)):
            if sym in self.slots() or sym not in s["watch"]:
                continue
            m=self.markets[sym]
            if not m["fresh"] or s["entered"].get(sym,-1)>=m["entryStamp"]:
                continue
            try:
                group=self.plan_orders(sym,now)
            except ValueError as exc:
                m["reason"]=str(exc)
            else:
                self.post_orders(sym,group)


class SharpMove(ValueError):
    pass
