"""Public data only. There is intentionally no exchange order transport."""
import asyncio
import datetime
import json
import time
from pathlib import Path

import httpx
from websockets.asyncio.client import connect
from strategy import BAR
from intraday import Tape, fill_quiet

HISTORY=4500
ROOT="https://api.nonkyc.io/api/v2/market/"


class Book:
    def __init__(self):
        self.bids={}
        self.asks={}
        self.seq=None
        self.first=True
        self.stamp=0

    def apply(self, frame, now):
        p=frame["params"]
        seq=int(p["sequence"])
        if frame["method"]=="snapshotOrderbook":
            self.__init__()
            stamp=float(frame["timestamp"])/1000
        else:
            if self.seq is None:
                raise ValueError("Snapshot required")
            if self.first and seq<=self.seq:
                return
            if not self.first and seq!=self.seq+1:
                self.stamp=0
                raise ValueError("Sequence gap")
            self.first=False
            stamp=datetime.datetime.fromisoformat(p["timestamp"]).timestamp()
        if abs(stamp-now)>30:
            self.stamp=0
            raise ValueError("Stale book")
        for side in ("bids","asks"):
            levels=getattr(self,side)
            for row in p[side]:
                price,qty=float(row["price"]),float(row["quantity"])
                if qty>0 and price>0:
                    levels[price]=qty
                else:
                    levels.pop(price,None)
        self.seq=seq
        self.stamp=stamp

    def valid(self,now):
        return bool(-3<=now-self.stamp<=20 and self.bids and self.asks and max(self.bids)<min(self.asks))


class Feed:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.books={}
        self.tapes={}
        self.rows={}
        self.rules={}
        self.checked={}
        self.errors={}
        self.stream_error={}
        self.last_book={}
        self.confirmed={}  # newest candle received from the exchange's history
        self.lock=asyncio.Lock()
        self.next=0

    async def get(self,path,**params):
        async with self.lock:
            await asyncio.sleep(max(0,self.next-time.monotonic()))
            self.next=time.monotonic()+1.2
            async with httpx.AsyncClient(timeout=12) as c:
                r=await c.get(ROOT+path,params=params)
                if r.status_code==429 or '"1034"' in r.text[:150] or '"code":1034' in r.text[:150]:
                    self.next=time.monotonic()+max(90,int(r.headers.get("Retry-After","0")) if r.headers.get("Retry-After","").isdigit() else 90)
                    raise ValueError("Cooldown")
                r.raise_for_status()
                return r.json()

    async def refresh(self,symbol):
        rule=await self.get("info",symbol=symbol)
        if rule["symbol"].replace("/","_")!=symbol:
            raise ValueError("Symbol mismatch")
        self.rules[symbol]=rule
        self.checked[symbol]=time.time()
        old=self.rows.get(symbol,[])
        recent=old and time.time()-self.confirmed.get(symbol,0)<40*BAR
        raw=await self.get("candles",symbol=symbol,resolution=BAR//60,
                           countBack=48 if recent else HISTORY,firstDataRequest=1)
        now=time.time()
        rows=sorted([[int(b["time"])//1000,*[float(b[k]) for k in ("open","high","low","close","volume")]]
                     for b in raw["bars"] if b["time"]/1000+BAR<=now])
        if not rows:
            raise ValueError("No history")
        self.confirmed[symbol]=rows[-1][0]
        if recent:
            # Reload in case trades closed another candle during the request.
            merged={r[0]:r for r in self.rows[symbol]}
            merged.update((r[0],r) for r in rows)
            rows=[merged[t] for t in sorted(merged)]
        self.rows[symbol]=fill_quiet(rows)[-HISTORY:]
        self.errors.pop(symbol,None)

    def sync(self,symbol,now):
        """Close candles from the trade stream until exchange history confirms them."""
        tape=self.tapes.get(symbol)
        rows=self.rows.get(symbol)
        if not rows or symbol not in self.confirmed or not tape or not tape.connected:
            return
        cut=self.confirmed[symbol]
        local={r[0]:r for r in rows if r[0]>cut}
        out=[r for r in rows if r[0]<=cut]
        t=cut+BAR
        while out and t+BAR<=now:
            bar=tape.bar(t,out[-1][4]) or local.get(t)
            if not bar:
                break
            out.append(bar)
            t+=BAR
        self.rows[symbol]=out[-HISTORY:]

    def live(self,symbol,now):
        """The candle still forming, or None while it can't be known in full."""
        self.sync(symbol,now)
        tape=self.tapes.get(symbol)
        rows=self.rows.get(symbol)
        start=int(now//BAR)*BAR
        if not tape or not tape.connected or not rows or rows[-1][0]!=start-BAR:
            return None
        return tape.bar(start,rows[-1][4])

    async def poll(self,symbol):
        while True:
            try:
                await self.refresh(symbol)
                now=time.time()
                self.sync(symbol,now)
                # Confirm each close. Retry only if trades couldn't supply the candle.
                await asyncio.sleep(20 if now-self.rows[symbol][-1][0]>=2*BAR else BAR+2-now%BAR)
            except Exception as e:
                self.errors[symbol]=type(e).__name__
                await asyncio.sleep(45)

    async def read_book(self,ws,symbol,book):
        request_id=0
        while True:
            request_id+=1
            await ws.send(json.dumps(dict(method="subscribeOrderbook",id=request_id,
                                         params=dict(symbol=symbol,limit=100))))
            waiting=True
            deadline=time.monotonic()+8
            while True:
                try:
                    raw=await asyncio.wait_for(ws.recv(),max(.01,deadline-time.monotonic()))
                except asyncio.TimeoutError:
                    if waiting:
                        raise
                    # An idle market may have no deltas. Only a real snapshot
                    # can refresh the book, never a heartbeat or a local timestamp.
                    break
                frame=json.loads(raw)
                if frame.get("error"):
                    raise ValueError("Subscription rejected")
                method=frame.get("method")
                if method not in ("snapshotOrderbook","updateOrderbook"):
                    continue
                if frame["params"]["symbol"].replace("/","_")!=symbol:
                    raise ValueError("Unexpected market")
                if method=="snapshotOrderbook":
                    if frame.get("id")!=request_id:
                        continue
                    waiting=False
                elif waiting:
                    continue
                now=time.time()
                book.apply(frame,now)
                if book.valid(now):
                    self.last_book[symbol]=book.stamp
                    self.stream_error.pop(symbol,None)
                deadline=time.monotonic()+max(1,12-(now-book.stamp))

    async def stream(self,symbol):
        delay=2
        while True:
            book=self.books[symbol]=Book()
            try:
                async with connect("wss://ws.nonkyc.io",open_timeout=10,close_timeout=2) as ws:
                    await self.read_book(ws,symbol,book)
            except Exception as exc:
                if book.seq is not None:
                    delay=2
                if str(exc)=="Subscription rejected":
                    delay=90
                self.stream_error[symbol]=str(exc) if type(exc)==ValueError else type(exc).__name__
                book.stamp=0
                await asyncio.sleep(delay)
                delay=min(120,delay*2)
            finally:
                book.stamp=0

    async def read_trades(self,ws,symbol,tape):
        request_id=0
        while True:
            # Ask again when the market is idle. The connection stays in use, and
            # the snapshot proves that no trade was missed.
            request_id+=1
            await ws.send(json.dumps(dict(method="subscribeTrades",id=request_id,params=dict(symbol=symbol))))
            waiting=True
            while True:
                try:
                    raw=await asyncio.wait_for(ws.recv(),10 if waiting else 45)
                except asyncio.TimeoutError:
                    if waiting:
                        raise
                    break
                msg=json.loads(raw)
                if msg.get("error"):
                    raise ValueError("Trade subscription rejected")
                if msg.get("method") not in ("snapshotTrades","updateTrades"):
                    continue
                if msg["params"]["symbol"].replace("/","_")!=symbol:
                    raise ValueError("Unexpected trade symbol")
                tape.apply(msg,time.time())
                if msg["method"]=="snapshotTrades":
                    waiting=False

    async def trade_stream(self,symbol):
        tape=self.tapes[symbol]=Tape()
        delay=2
        try:
            while True:
                try:
                    async with connect("wss://ws.nonkyc.io",open_timeout=10,close_timeout=2,
                                       ping_interval=15,ping_timeout=10) as ws:
                        await self.read_trades(ws,symbol,tape)
                except Exception as exc:
                    if tape.connected:
                        delay=2
                    if str(exc)=="Trade subscription rejected":
                        delay=90
                    tape.connected=False
                    tape.error="Reconnecting • "+(str(exc) if type(exc)==ValueError else type(exc).__name__)
                    await asyncio.sleep(delay)
                    delay=min(delay*2,120)
        finally:
            tape.connected=False
            if self.tapes.get(symbol) is tape:
                self.tapes.pop(symbol,None)

    def issue(self,symbol,now):
        self.sync(symbol,now)
        rows=self.rows.get(symbol)
        rule=self.rules.get(symbol,{})
        if symbol in self.stream_error:
            return "Reconnecting • "+self.stream_error[symbol]
        if not rows or now-self.checked.get(symbol,0)>=600:
            return "Waiting for market history • "+self.errors.get(symbol,"loading")
        if not rule.get("isActive") or any(rule.get(k) for k in ("isPaused","pauseBuys","pauseSells")):
            return "Market paused or inactive"
        if not self.books.get(symbol) or not self.books[symbol].valid(now):
            return "Waiting for a fresh order book"
        if not BAR<=now-rows[-1][0]<2*BAR:
            return "Waiting for the latest 5m candle"
        return ""

    def fresh(self,symbol,now):
        return not self.issue(symbol,now)

    def record(self,symbol,now):
        book=self.books[symbol]
        path=self.folder/(symbol+".5m.jsonl")
        candle_path=self.folder/(symbol+".5m.candles.json")
        if not candle_path.exists() or candle_path.stat().st_mtime<self.rows[symbol][-1][0]+BAR:
            temp=candle_path.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(rows=self.rows[symbol],rules=self.rules[symbol])))
            temp.replace(candle_path)
        if path.exists() and path.stat().st_size>8_000_000:
            path.replace(path.with_suffix(".previous"))
        with path.open("a") as out:
            out.write(json.dumps([now,book.seq,sorted(book.bids.items(),reverse=True)[:10],
                                  sorted(book.asks.items())[:10],self.live(symbol,now)])+"\n")
