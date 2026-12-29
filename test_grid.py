import pytest
from fastapi.testclient import TestClient
from app import create_app
from engine import Engine
from market import Book,Feed
from strategy import profile_bars,setup,rsi
from test_vector import NOW,SYM,RULE,bars


def market(e,symbol=SYM):
    f=e.feed
    b=f.books[symbol]=Book()
    b.bids,b.asks={99.99:100},{100.01:100}
    b.stamp=f.checked[symbol]=NOW
    b.seq=7
    f.rules[symbol]=dict(RULE)
    f.rows[symbol]=[[r[0],100,100.1,99.9,100,1] for r in bars(600)]
    return b


@pytest.fixture
def grid(tmp_path):
    e=Engine(tmp_path,Feed(tmp_path))
    market(e)
    e.s.update(watch=[SYM],grids=[SYM])
    e.command("start")
    e.tick(NOW)
    yield e
    e.db.close()


def move(e,bid,ask,t):
    b=e.feed.books[SYM]
    b.bids,b.asks={bid:100},{ask:100}
    b.seq+=1
    b.stamp=t
    e.tick(t)


def test_reservations_and_restart(grid,tmp_path):
    orders=grid.s["orders"][SYM]
    assert len(orders)==4 and all(o["price"]<100 for o in orders)
    assert grid.slots()=={SYM} and 4<grid.reserved()<=8
    assert sum(o["cost"]-o["qty"]*o["stop"]*.998*.999 for o in orders)<=.2
    other=Engine(tmp_path,grid.feed)
    assert other.s["orders"]==grid.s["orders"]
    other.command("emergency")
    assert not other.slots() and other.reserved()==0
    other.db.close()


def test_grid_fills_and_exits(grid):
    s=grid.s
    move(grid,99.4,99.48,NOW+2)
    assert len(s["positions"])==1 and len(s["orders"][SYM])==3
    move(grid,98.35,98.45,NOW+4)
    p=s["positions"][0]
    assert 98.45<p["entry"]<99.5 and len(grid.slots())==1
    q=p["qty"]
    move(grid,101,101.1,NOW+6)
    assert 0<p["qty"]<q and not s["orders"]
    move(grid,102,102.1,NOW+8)
    assert s["completed"]==1 and not s["positions"] and s["reserve"]>0


def test_manual(grid):
    grid.manual(SYM,NOW,"limit",2,99)
    assert grid.reserved()<=2 and not grid.s["grids"]
    with pytest.raises(ValueError):
        grid.manual(SYM,NOW,"buy",10)
    assert grid.s["orders"][SYM][0]["price"]==99
    grid.manual(SYM,NOW,"buy",2)
    assert not grid.s["orders"] and 38<=grid.s["cash"]<40
    with pytest.raises(ValueError):
        grid.manual(SYM,NOW,"buy",2)


def test_slot_release(grid):
    for k in ["A_USDT","B_USDT","C_USDT"]:
        market(grid,k)
        grid.s["watch"].append(k)
        grid.s["grids"].append(k)
    grid.tick(NOW+1)
    assert len(grid.slots())==3
    assert "C_USDT" not in grid.slots()
    grid.s["grids"].remove(SYM)
    grid.cancel(SYM,"test")
    grid.tick(NOW+2)
    assert len(grid.slots())==3 and "C_USDT" in grid.slots()
    grid.s["cash"]-=1
    grid.tick(NOW+4)
    assert grid.s["cooldown"] and grid.reserved()==0


def test_dislocation(grid):
    move(grid,95,95.1,NOW+2)
    assert not grid.s["orders"] and not grid.s["positions"]


def test_arm_on_add_and_cancel(tmp_path):
    app=create_app(tmp_path,"secret",8876,False)
    with TestClient(app,base_url="http://127.0.0.1:8876") as c:
        c.headers["x-vector"]="1"
        def post(cmd,**body):
            c.post("/api/"+cmd,json=body).raise_for_status()
        post("login",password="secret")
        post("add",symbol=SYM)
        e=app.state.engine
        market(e)
        c.portal.call(e.tick,NOW)
        assert not e.s["orders"]
        post("start")
        c.portal.call(e.tick,NOW+2)
        assert len(e.s["orders"][SYM])==4
        post("cancel",symbol=SYM)
        c.portal.call(e.tick,NOW+4)
        assert not e.s["grids"] and not e.s["orders"]
        post("remove",symbol=SYM)
        assert not e.s["watch"]


def test_profile():
    slow=profile_bars(bars(600),"Conservative")
    assert len(slow)==200 and slow[1][0]-slow[0][0]==900
    assert len(setup(slow,0,None,"Conservative")["scores"])==6
    assert rsi(list(range(15)))==100 and rsi(list(range(15))[::-1])==0
    rows=bars()
    rows[-2][4]=90
    rows[-1][4]=98
    assert setup(rows)["strategy"] in ("RSI dip","Bollinger rebound","Mean reversion")


def test_signal_replaces_untouched_grid_only_next_candle(grid,monkeypatch):
    import engine
    monkeypatch.setattr(engine,"setup",lambda *args:dict(strategy="Momentum",score=86,scores={},
        reason="",stop=99,target=102,atr=.2))
    grid.tick(NOW+2)
    assert grid.s["orders"] and not grid.s["pending"]
    grid.feed.rows[SYM].append([NOW,100,100.1,99.9,100,1])
    move(grid,99.99,100.01,NOW+302)
    assert not grid.s["orders"] and SYM in grid.s["pending"]
    grid.tick(NOW+304)
    assert grid.s["positions"][0]["strategy"]=="Momentum"
