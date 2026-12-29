import asyncio
import json
import time

import pytest

from engine import Engine
from intraday import Tape, fill_quiet, rolling
from market import Feed
from test_grid import market
from test_vector import NOW, SYM


def trade(i,ts,price,qty=1,side="buy"):
    return dict(id=i,timestampms=int(ts*1000),price=str(price),quantity=str(qty),side=side)


def snapshot(tape,trades,now,seq=1):
    tape.apply(dict(method="snapshotTrades",params=dict(sequence=seq,data=trades[::-1])),now)


def update(tape,t,now):
    tape.apply(dict(method="updateTrades",params=dict(sequence=tape.sequence+1,data=[t])),now)


@pytest.fixture
def e(tmp_path):
    """NOW is a 5m boundary. REST history ends with the bar opened at NOW-300."""
    engine=Engine(tmp_path,Feed(tmp_path))
    market(engine)
    f=engine.feed
    f.confirmed[SYM]=NOW-300
    f.tapes[SYM]=Tape()
    snapshot(f.tapes[SYM],[trade("a",NOW-400,100)],NOW)
    engine.s["watch"]=[SYM]
    yield engine
    engine.db.close()


def fresh_book(e,now):
    b=e.feed.books[SYM]
    b.stamp=e.feed.checked[SYM]=now
    b.seq+=1


def test_trades_build_the_forming_candle(e):
    tape=e.feed.tapes[SYM]
    for i,p in enumerate((101,99,100.5)):
        update(tape,trade(f"n{i}",NOW+10+i,p,2),NOW+20)
    assert e.feed.live(SYM,NOW+20)==[NOW,101,101,99,100.5,6]


def test_closed_candle_is_available_at_the_boundary_without_rest(e):
    tape=e.feed.tapes[SYM]
    update(tape,trade("n",NOW+10,101,2),NOW+20)
    fresh_book(e,NOW+300)
    assert e.feed.issue(SYM,NOW+300)==""
    assert e.feed.rows[SYM][-1]==[NOW,101,101,101,101,2]


def test_late_trade_corrects_a_closed_candle(e):
    tape=e.feed.tapes[SYM]
    update(tape,trade("n",NOW+10,101,2),NOW+20)
    e.feed.sync(SYM,NOW+300)
    update(tape,trade("late",NOW+299,103,1),NOW+301)
    e.feed.sync(SYM,NOW+301)
    assert e.feed.rows[SYM][-1]==[NOW,101,103,101,103,3]


def test_quiet_market_stays_live_with_flat_candles(e):
    fresh_book(e,NOW+610)
    assert e.feed.issue(SYM,NOW+610)==""
    assert [r[4:] for r in e.feed.rows[SYM][-2:]]==[[100,0],[100,0]]
    assert e.feed.live(SYM,NOW+610)==[NOW+600,100,100,100,100,0]


def test_disconnected_trades_never_invent_candles(e):
    e.feed.tapes[SYM].connected=False
    fresh_book(e,NOW+610)
    assert "latest 5m" in e.feed.issue(SYM,NOW+610)
    assert e.feed.live(SYM,NOW+610) is None


def test_trade_history_starting_mid_candle_is_not_used(e):
    tape=e.feed.tapes[SYM]=Tape()
    snapshot(tape,[trade("x",NOW+100,100)],NOW+110)
    assert e.feed.live(SYM,NOW+110) is None


def test_rest_history_replaces_local_candle(e,monkeypatch):
    update(e.feed.tapes[SYM],trade("n",NOW+10,101,2),NOW+20)
    e.feed.sync(SYM,NOW+300)
    calls=[]
    async def get(path,**params):
        calls.append((path,params))
        if path=="info":
            return dict(e.feed.rules[SYM],symbol="BTC/USDT")
        return dict(bars=[dict(time=NOW*1000,open=1,high=2,low=1,close=2,volume=9)])
    monkeypatch.setattr(e.feed,"get",get)
    monkeypatch.setattr(time,"time",lambda:NOW+303)
    before=len(e.feed.rows[SYM])
    asyncio.run(e.feed.refresh(SYM))
    assert e.feed.rows[SYM][-1]==[NOW,1,2,1,2,9]
    assert len(e.feed.rows[SYM])==before and e.feed.confirmed[SYM]==NOW
    assert calls[1][1]["countBack"]<=50


def test_rolling_volume_covers_five_minutes():
    rows=[[NOW-300,100,100,100,100,10]]
    live=[NOW,100,101,100,101,4]
    assert rolling(rows,live,NOW+60)[-1]==[NOW,100,101,100,101,12]
    assert rolling(rows,None,NOW+60) is rows


def signal(rows,*args):
    hit=rows[-1][4]>100.5
    return dict(strategy="Momentum",reason="" if hit else "No setup",score=90,scores={},stop=99,target=105,atr=1)


def test_entry_happens_inside_the_five_minute_candle(e,monkeypatch):
    import engine
    monkeypatch.setattr(engine,"setup",signal)
    e.command("start")
    e.tick(NOW+60)
    assert not e.s["pending"]
    update(e.feed.tapes[SYM],trade("n",NOW+61,101,2),NOW+62)
    for t in range(62,72,2):
        fresh_book(e,NOW+t)
        e.tick(NOW+t)
        assert not e.s["pending"]          # must hold for ten seconds
    fresh_book(e,NOW+72)
    e.tick(NOW+72)
    assert SYM in e.s["pending"]
    fresh_book(e,NOW+74)
    e.tick(NOW+74)
    assert e.s["positions"][0]["strategy"]=="Momentum"


def test_conservative_profile_waits_for_closed_candles(e,monkeypatch):
    import engine
    monkeypatch.setattr(engine,"setup",signal)
    e.s["profile"]="Conservative"
    e.command("start")
    update(e.feed.tapes[SYM],trade("n",NOW+1,101,2),NOW+2)
    for t in range(2,30,2):
        fresh_book(e,NOW+t)
        e.tick(NOW+t)
    assert not e.s["pending"] and not e.s["positions"]


def test_losing_exit_waits_for_the_next_candle(e,monkeypatch):
    import engine
    monkeypatch.setattr(engine,"setup",signal)
    update(e.feed.tapes[SYM],trade("n",NOW+1,101,2),NOW+2)
    e.command("start")
    e.s["positions"]=[dict(symbol=SYM,qty=.05,basis=5.5,entry=110,strategy="Momentum",cycle=0,
                           stop=105,target=120,atr=1,mark=100,opened=NOW)]
    e.s["cash"]=34.5
    for t in range(20,300,20):
        fresh_book(e,NOW+t)
        e.tick(NOW+t)
        assert not e.s["pending"] and not e.s["positions"]
    fresh_book(e,NOW+300)
    e.tick(NOW+300)
    assert SYM in e.s["pending"]


def test_idle_trade_stream_resubscribes_without_dropping(tmp_path):
    f=Feed(tmp_path)
    class Socket:
        sent=0
        answered=0
        async def send(self,raw):
            assert json.loads(raw)["method"]=="subscribeTrades"
            self.sent+=1
        async def recv(self):
            if self.answered==self.sent:
                raise asyncio.TimeoutError
            if self.sent==3:
                raise EOFError
            self.answered+=1
            assert self.sent==1 or f.tapes[SYM].connected
            return json.dumps(dict(id=self.sent,method="snapshotTrades",params=dict(
                symbol="BTC/USDT",sequence=1,data=[trade("a",time.time()-5,100)])))
    ws=Socket()
    tape=f.tapes[SYM]=Tape()
    with pytest.raises(EOFError):
        asyncio.run(f.read_trades(ws,SYM,tape))
    assert ws.sent==3


def test_recording_replays_the_live_candle(e,tmp_path,monkeypatch):
    import replay_books
    update(e.feed.tapes[SYM],trade("n",NOW+1,101,2),NOW+2)
    e.tick(NOW+2)
    seen=[]
    tick=Engine.tick
    def spy(self,now):
        seen.append(self.feed.live(SYM,now))
        tick(self,now)
    monkeypatch.setattr(Engine,"tick",spy)
    replay_books.replay_depth(tmp_path,SYM,40,.2)
    assert seen==[[NOW,101,101,101,101,2]]


def pair_with_gap(e):
    market(e,"XMR_USDT")
    e.feed.rows["XMR_USDT"].pop(-3)
    e.s["watch"].append("XMR_USDT")


def test_unhealthy_pair_does_not_block_the_others(e,monkeypatch):
    pair_with_gap(e)
    e.s["grids"]=[SYM,"XMR_USDT"]
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+2)
    assert "Gap" in e.markets["XMR_USDT"]["decision"]
    assert set(e.s["orders"])=={SYM} and e.s["hours"]>0


def test_unhealthy_held_pair_still_blocks_entries(e):
    pair_with_gap(e)
    e.s["grids"]=[SYM]
    e.s["positions"]=[dict(symbol="XMR_USDT",qty=.05,basis=5.02,entry=100,strategy="Momentum",cycle=0,
                           stop=90,target=120,atr=1,mark=100,opened=NOW)]
    e.s["cash"]=34.98
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+2)
    assert not e.s["orders"] and e.s["hours"]==0
    assert "waiting for XMR_USDT" in e.markets[SYM]["decision"]
    e.s["cooldown"]=NOW+3
    e.tick(NOW+4)
    assert e.s["cooldown"]


def test_no_entry_or_hours_without_any_healthy_pair(e):
    e.feed.rows[SYM].pop(-3)
    e.command("start")
    e.tick(NOW)
    e.tick(NOW+2)
    assert e.s["hours"]==0 and not e.s["orders"]


def test_short_quiet_gap_in_history_is_filled():
    rows=[[NOW,1,2,1,2,5],[NOW+900,3,4,3,4,6]]
    assert fill_quiet(rows)==[rows[0],[NOW+300,2,2,2,2,0.],[NOW+600,2,2,2,2,0.],rows[1]]


def test_long_gap_in_history_stays_a_gap():
    rows=[[NOW,1,2,1,2,5],[NOW+1500,3,4,3,4,6]]
    assert fill_quiet(rows)==rows


def test_pair_with_a_skipped_exchange_candle_is_usable(e,monkeypatch):
    raw=[r for r in e.feed.rows[SYM] if r[0]!=NOW-3000]
    async def get(path,**params):
        if path=="info":
            return dict(e.feed.rules[SYM],symbol="BTC/USDT")
        return dict(bars=[dict(time=r[0]*1000,open=r[1],high=r[2],low=r[3],close=r[4],volume=r[5]) for r in raw])
    monkeypatch.setattr(e.feed,"get",get)
    monkeypatch.setattr(time,"time",lambda:NOW+3)
    e.feed.confirmed.clear()
    asyncio.run(e.feed.refresh(SYM))
    e.tick(NOW+3)
    assert e.markets[SYM]["fresh"]
