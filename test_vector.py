import time
import asyncio
import json
import datetime
import pytest
from fastapi.testclient import TestClient
from app import create_app,exclusive
from engine import Engine,gates,initial
from market import Feed,Book
from strategy import size,setup,replay,exit_now

NOW=1798516800
RULE=dict(priceDecimals=2,quantityDecimals=6,minimumQuantity=.00001,minQuote=1,isActive=True)
SYM="BTC_USDT"


def bars(n=220):
    return [[NOW+(i-n)*300,100,101,99,100,100] for i in range(n)]


@pytest.fixture
def e(tmp_path):
    f=Feed(tmp_path)
    b=f.books[SYM]=Book()
    b.bids={100:1}
    b.asks={100.2:1}
    b.stamp=f.checked[SYM]=NOW
    b.seq=100
    f.rules[SYM]=RULE
    f.rows[SYM]=bars()
    engine=Engine(tmp_path,f)
    engine.s["watch"]=[SYM]
    yield engine
    engine.db.close()


def test_book():
    b=Book()
    def send(seq,snap=False,qty=1):
        stamp=datetime.datetime.fromtimestamp(NOW,datetime.timezone.utc).isoformat()
        b.apply(dict(method="snapshotOrderbook" if snap else "updateOrderbook",
                     timestamp=NOW*1000,params=dict(sequence=str(seq),timestamp=stamp,
                     bids=[dict(price="10",quantity=qty)],asks=[dict(price="11",quantity=2)])),NOW)
    send(5,True)
    send(4)
    send(8)
    assert b.valid(NOW)
    send(9,qty=0)
    assert not b.bids
    with pytest.raises(ValueError):
        send(12)
    assert not b.valid(NOW)
    send(20,True)
    assert b.valid(NOW) and not b.valid(NOW+30)


def test_sizing():
    s=dict(stop=96,target=107,reason="")
    q=size(s,100,40,40,.002,RULE)
    assert 0<q<.05 and q*(100.2-96*.999*.998)<=.2
    assert size(s,100,40,40,.002,dict(RULE,minQuote=6))==0
    assert size(dict(s,stop=99),100,40,40,.002,RULE)*100.2<=8


def test_idle_snapshot_refresh(e):
    class Socket:
        def __init__(self):
            self.ids=[]
            self.calls=0
        async def send(self,raw):
            self.ids.append(json.loads(raw)["id"])
        async def recv(self):
            self.calls+=1
            if self.calls==2:
                raise asyncio.TimeoutError
            if self.calls==4:
                raise EOFError
            return json.dumps(dict(id=self.ids[-1],method="snapshotOrderbook",timestamp=time.time()*1000,
                    params=dict(symbol="BTC/USDT",sequence=8,bids=[dict(price=1,quantity=1)],
                                asks=[dict(price=2,quantity=1)])))
    ws=Socket()
    book=Book()
    with pytest.raises(EOFError):
        asyncio.run(e.feed.read_book(ws,SYM,book))
    assert ws.ids==[1,2] and book.valid(time.time())
    assert not book.valid(time.time()+21)


def test_analysis_and_stale_feed(e):
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+2)
    assert e.view()["interval"]==300
    assert e.markets[SYM]["updated"]==NOW
    assert "entry conditions" in e.markets[SYM]["decision"]
    assert len([x for x in e.s["events"] if "5m" in x["message"]])==1
    e.tick(NOW+21)
    assert "fresh order book" in e.markets[SYM]["decision"]
    assert not e.s["pending"]
    e.tick(NOW+41)
    assert "suspended" in e.s["events"][0]["message"]
    e.feed.books[SYM].stamp=NOW+300
    e.tick(NOW+300)
    assert "latest 5m" in e.markets[SYM]["decision"]
    e.feed.rows[SYM].append([NOW,100,101,99,100,100])
    e.tick(NOW+302)
    assert "5m •" in e.s["events"][0]["message"]


def test_five_minute_history(e):
    assert setup(bars(167))["score"]==0
    assert setup(bars(168))["scores"]
    e.feed.rows[SYM].pop(-3)
    e.tick(NOW)
    assert not e.markets[SYM]["fresh"]
    assert "Gap" in e.markets[SYM]["reason"]
    report=replay(SYM,e.feed.rows[SYM],RULE,40,.002)
    assert report["status"]=="Complete" and report["results"][0]["trades"]==0


def test_replay():
    rows=bars()
    rows[-2][4]=rows[-2][2]=104
    rows[-2][5]=400
    assert setup(rows[:-1])["strategy"]=="Breakout"
    r=replay(SYM,rows,RULE,40,.002)
    assert r==replay(SYM,rows,RULE,40,.002)
    assert len(r["results"])==7 and r["results"][0]["trades"]==1


def test_trail():
    p=dict(stop=90,target=110,strategy="Momentum",atr=2)
    assert not exit_now(p,112)
    assert not exit_now(p,111) and p["stop"]==109
    assert exit_now(p,108)


def test_locks(e,tmp_path):
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+2)
    e.tick(NOW+14)
    assert e.s["hours"]==pytest.approx(2/3600)
    e.s["cash"]-=.81
    e.tick(NOW+16)
    assert e.s["cooldown"]==NOW+16+86400
    e.command("emergency")
    restored=Engine(tmp_path,e.feed)
    restored.tick(NOW+86500)
    assert restored.s["emergency"] and restored.s["cooldown"]
    with pytest.raises(ValueError):
        restored.command("start")
    restored.command("reset")
    restored.tick(NOW+86502)
    assert restored.s["cooldown"]
    restored.db.close()


def test_orders(e,monkeypatch):
    import engine
    monkeypatch.setattr(engine,"setup",lambda *args:dict(strategy="Breakout",reason="",score=90,
        stop=98,target=105,atr=1,scores={}))
    e.command("start")
    e.tick(NOW)
    assert SYM in e.s["pending"]
    e.tick(NOW+2)
    assert len(e.s["positions"])==1
    e.s["watch"]=[]
    b=e.feed.books[SYM]
    b.bids={96:.01}
    b.seq+=1
    e.tick(NOW+4)
    assert e.s["completed"]==0 and e.s["positions"][0]["closing"]
    b.seq+=1
    b.bids={96:1}
    e.tick(NOW+6)
    assert e.s["completed"]==1 and not e.s["positions"]
    assert e.s["reserve"]==0 and e.s["cash"]<40
    assert e.s["cash"]==pytest.approx(40+sum(t["pnl"] for t in e.s["trades"]))


def test_profit(e):
    e.s["cash"]=34
    p=dict(symbol=SYM,qty=.05,basis=5,strategy="Momentum",cycle=0)
    e.s["positions"]=[p]
    b=e.feed.books[SYM]
    b.bids={150:1}
    e.sell(p,b)
    assert e.s["cash"]==pytest.approx(40)
    assert e.s["reserve"]==pytest.approx(7.5*.999*.998-6)


@pytest.mark.parametrize("hours,n,waived,ready",[(335,50,False,False),(336,49,False,False),
    (336,50,False,True),(0,0,True,True),(0,50,True,True),(336,0,True,True)])
def test_validation(hours,n,waived,ready):
    g=gates(dict(initial(),hours=hours,completed=n,waived=dict(time=waived,trades=waived)))
    assert (g["time"] and g["trades"])==ready
    assert not g["protection"] and not g["backtest"] and not g["manualActivation"]


def test_api(tmp_path):
    app=create_app(tmp_path,"secret",8876,False)
    with TestClient(app,base_url="http://127.0.0.1:8876") as c:
        def post(action,**kw):
            return c.post("/api/"+action,json=kw)
        assert c.get("/api/state").status_code==401
        assert post("login",password="secret").status_code==403
        c.headers["x-vector"]="1"
        assert post("login",password="secret").status_code==200
        assert c.get("/api/state",headers={"Origin":"https://example.org"}).status_code==403
        assert post("add",symbol=SYM).is_success
        assert post("override",confirm=True).is_success
        assert post("live",confirm=True).status_code==400
        assert post("settings",budget=20,reinvest=50,fee=.25).is_success
        assert not any(c.get("/api/state").json()["waived"].values())
        assert post("start").is_success
        assert post("emergency").is_success
        assert not post("start").is_success
        assert post("remove",symbol=SYM).is_success
        with pytest.raises(OSError):
            with exclusive(tmp_path):
                pass
