"""Money and safety rules from the approved plan."""
import asyncio
import pytest
from fastapi.testclient import TestClient
import engine
import app as service
from app import create_app
from engine import Engine,gates,initial
from market import Feed
from test_grid import market,move
from test_vector import NOW,SYM

DAY=86400
OTHERS=["A_USDT","B_USDT","C_USDT"]


@pytest.fixture
def e(tmp_path):
    x=Engine(tmp_path,Feed(tmp_path))
    market(x)
    x.s["watch"]=[SYM]
    yield x
    x.db.close()


def hold(e,**kw):
    """A 5.02 USDT position bought at 100.1 with its stop at 99."""
    p=dict(dict(symbol=SYM,qty=.05,basis=5.02,entry=100.1,stop=99,target=105,atr=1,
                strategy="Momentum",cycle=0,mark=99.99,opened=NOW),**kw)
    e.s["positions"].append(p)
    e.s["cash"]-=p["basis"]
    return p


def thin(e,bid,qty,t):
    b=e.feed.books[SYM]
    b.bids,b.asks={bid:qty},{bid+.02:100}
    b.seq+=1
    b.stamp=t
    e.tick(t)


def fresh(e,now):
    """Advance every market to a later time with complete history."""
    for sym,b in e.feed.books.items():
        b.stamp=e.feed.checked[sym]=now
        b.seq+=1
        end=int(now//300)*300
        n=len(e.feed.rows[sym])
        e.feed.rows[sym]=[[end-(n-i)*300,100,100.1,99.9,100,1] for i in range(n)]


# Restart and failure handling

def test_restart_waits_for_market_rules_before_exiting(e):
    hold(e)
    rules=e.feed.rules.pop(SYM)
    thin(e,98,1,NOW)
    assert e.s["positions"] and not e.s["emergency"]
    e.feed.rules[SYM]=rules
    thin(e,99.5,1,NOW+2)  # the triggered stop still completes after a bounce
    assert not e.s["positions"] and e.s["completed"]==1


def test_failed_tick_rolls_back_and_locks(e,tmp_path,monkeypatch):
    e.command("start")
    p=hold(e)
    e.save()
    cash=e.s["cash"]
    def broken(*_):
        e.s["cash"]=float("nan")
        p["qty"]=0
        raise RuntimeError("boom")
    monkeypatch.setattr(e,"sell",broken)
    e.feed.books[SYM].bids={98:1}
    assert e.step(NOW) is False
    assert e.s["emergency"] and not e.s["running"]
    assert e.s["cash"]==cash and e.s["positions"][0]["qty"]==.05
    restored=Engine(tmp_path,e.feed)
    assert restored.s["emergency"] and restored.s["cash"]==cash
    restored.db.close()


def test_repeated_failures_alert_once(e,monkeypatch):
    e.s["alerts"]["windows"]=True
    e.save()
    monkeypatch.setattr(e,"tick",lambda now:1/0)
    e.step(NOW)
    e.step(NOW+15)
    assert e.db.execute("SELECT count(*) FROM alerts").fetchone()[0]==1


def test_failed_tick_keeps_the_outage_alert_for_the_next_tick(e,monkeypatch):
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+21)
    save=e.save
    def broken():
        raise OSError("disk")
    monkeypatch.setattr(e,"tick",lambda now:(monkeypatch.setattr(e,"save",broken),Engine.tick(e,now)))
    monkeypatch.setattr(e,"command",lambda action:None)
    assert not e.step(NOW+41)
    monkeypatch.setattr(e,"save",save)
    Engine.tick(e,NOW+43)
    assert any("suspended" in x["message"] for x in e.s["events"])


def test_engine_retries_promptly_after_a_failed_tick(e,monkeypatch):
    waits=[]
    async def idle(symbol):
        await asyncio.Event().wait()
    for name in ("poll","stream","trade_stream"):
        monkeypatch.setattr(e.feed,name,idle)
    monkeypatch.setattr(e,"tick",lambda now:1/0)
    async def sleep(seconds):
        waits.append(seconds)
        if len(waits)==2:
            raise asyncio.CancelledError
    monkeypatch.setattr(service.asyncio,"sleep",sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.run(e))
    assert waits==[2,2]


# Emergency Stop

def test_emergency_finishes_a_stop_that_already_triggered(e):
    hold(e)
    thin(e,98,.03,NOW)
    assert e.s["positions"][0]["qty"]==pytest.approx(.02)
    e.command("emergency")
    thin(e,99.5,1,NOW+2)
    assert not e.s["positions"]


def test_emergency_does_not_force_an_untriggered_sale(e):
    p=hold(e)
    e.command("emergency")
    thin(e,106,1,NOW)
    assert e.s["positions"]==[p] and p["stop"]==99


# Daily loss pause

def test_cooldown_lasts_24_hours_across_midnight_and_restart(e,tmp_path):
    late=NOW-NOW%DAY+DAY-60
    fresh(e,late)
    e.command("start")
    e.tick(late)
    e.s["cash"]-=.79
    e.tick(late+2)
    assert not e.s["cooldown"]
    e.s["cash"]-=.01
    e.tick(late+4)
    assert e.s["cooldown"]==late+4+DAY
    again=Engine(tmp_path,e.feed)
    fresh(again,late+3+DAY)
    again.tick(late+3+DAY)
    assert again.s["cooldown"] and not again.slots()
    fresh(again,late+4+DAY)
    again.tick(late+4+DAY)
    assert not again.s["cooldown"] and again.s["running"]
    again.db.close()


def test_cooldown_stays_when_a_market_is_stale(e):
    e.tick(NOW)
    e.s["cooldown"]=NOW+1
    e.tick(NOW+25)
    assert e.s["cooldown"]


def test_reported_remainder_does_not_block_recovery(e):
    hold(e)
    thin(e,98,.045,NOW)
    thin(e,98,1,NOW+2)
    assert e.s["positions"][0]["dust"]
    e.s["cooldown"]=NOW+3
    thin(e,98,1,NOW+4)
    assert not e.s["cooldown"]
    assert e.slots()=={SYM}


# Allocation, slots and exit-only pairs

def test_partly_filled_ladder_keeps_one_slot_within_20_percent(e):
    for sym in OTHERS:
        market(e,sym)
    e.s.update(watch=[SYM,*OTHERS],grids=[SYM,*OTHERS])
    e.command("start")
    e.tick(NOW)
    assert len(e.slots())==3 and SYM in e.slots() and "C_USDT" not in e.slots()
    move(e,99.4,99.48,NOW+2)
    p=next(p for p in e.s["positions"] if p["symbol"]==SYM)
    rest=e.s["orders"][SYM]
    assert rest and len(e.slots())==3
    assert p["basis"]+sum(o["cost"] for o in rest)<=8
    with pytest.raises(ValueError,match="slot"):
        e.manual("C_USDT",NOW+2,"buy",2)


def test_removed_pair_is_exit_only_and_keeps_its_slot(tmp_path):
    app=create_app(tmp_path,"secret",8876,False)
    with TestClient(app,base_url="http://127.0.0.1:8876") as c:
        c.headers["x-vector"]="1"
        c.post("/api/login",json={"password":"secret"})
        e=app.state.engine
        market(e)
        e.s.update(watch=[SYM],grids=[SYM])
        c.post("/api/start",json={})
        c.portal.call(e.tick,NOW)
        c.portal.call(move,e,99.4,99.48,NOW+2)
        assert e.s["positions"] and e.s["orders"]
        assert c.post("/api/remove",json={"symbol":SYM}).is_success
        assert not e.s["orders"] and e.slots()=={SYM}
        for action in ("buy","limit","grid"):
            assert c.post("/api/"+action,json={"symbol":SYM,"amount":2,"price":98}).status_code==400
        c.portal.call(move,e,93,93.1,NOW+4)
        assert not e.slots() and e.s["completed"]==1


# Profit reserve

def test_losses_are_recovered_before_reserving_and_never_from_reserves(e):
    def close(bid):
        p=hold(e)
        e.feed.books[SYM].bids={bid:1}
        e.feed.books[SYM].seq+=1
        e.sell(p,e.feed.books[SYM])
        return e.s["trades"][0]["pnl"]
    first=close(120)
    assert e.s["reserve"]==pytest.approx(first) and e.s["cash"]==pytest.approx(40)
    loss=close(90)
    assert e.s["reserve"]==pytest.approx(first)
    assert e.capital()==pytest.approx(40+loss)
    gain=close(120)
    assert e.s["cash"]==pytest.approx(40)
    assert e.s["reserve"]==pytest.approx(first+loss+gain)


# Paper validation

@pytest.mark.parametrize("hours,n,time,trades",[(335,50,False,True),(336,49,True,False),
    (336,50,True,True),(0,0,False,False)])
def test_each_waiver_covers_only_its_own_minimum(hours,n,time,trades):
    def check(**waived):
        g=gates(dict(initial(),hours=hours,completed=n,waived=dict(dict(time=False,trades=False),**waived)))
        assert not (g["backtest"] or g["protection"] or g["manualActivation"])
        return g["time"],g["trades"]
    assert check()==(time,trades)
    assert check(time=True)==(True,trades)
    assert check(trades=True)==(time,True)
    assert check(time=True,trades=True)==(True,True)


def test_waiver_api_and_reset_on_configuration_change(tmp_path):
    with TestClient(create_app(tmp_path,"secret",8876,False),base_url="http://127.0.0.1:8876") as c:
        c.headers["x-vector"]="1"
        c.post("/api/login",json={"password":"secret"})
        def state():
            return c.get("/api/state").json()
        for bad in ([],["protection"],"time"):
            assert c.post("/api/override",json={"confirm":True,"targets":bad}).status_code==400
        assert c.post("/api/override",json={"targets":["time"]}).status_code==400
        assert c.post("/api/override",json={"confirm":True,"targets":["time"]}).is_success
        assert state()["waived"]==dict(time=True,trades=False) and state()["hours"]==0
        assert c.post("/api/settings",json={"budget":20,"reinvest":0,"fee":.2}).is_success
        assert state()["waived"]==dict(time=False,trades=False)


@pytest.mark.parametrize("early",[True,False])
def test_saved_combined_waiver_migrates(tmp_path,early):
    x=Engine(tmp_path,Feed(tmp_path))
    x.s.pop("waived",None)
    x.s.update(early=early,hours=12.)
    x.save()
    x.db.close()
    y=Engine(tmp_path,Feed(tmp_path))
    assert y.s["waived"]==dict(time=early,trades=early) and y.s["hours"]==12
    y.db.close()
