from app import create_app
from fastapi.testclient import TestClient
from engine import Engine
from market import Feed, Book
from test_vector import bars, NOW, RULE, SYM
import engine
import notifications
import asyncio


def test_concurrent_cap(tmp_path,monkeypatch):
    f=Feed(tmp_path)
    e=Engine(tmp_path,f)
    s=e.s
    for sym in ["A_USDT","B_USDT","C_USDT",SYM]:
        s["watch"].append(sym)
        b=f.books[sym]=Book()
        b.bids={100:5}
        b.asks={100.05:5}
        b.seq=1
        b.stamp=f.checked[sym]=NOW
        f.rules[sym]=RULE
        f.rows[sym]=bars()
    monkeypatch.setattr(engine,"setup",lambda *args:dict(strategy="Momentum",reason="",score=88,
        stop=99,target=105,atr=1,scores={}))
    e.command("start")
    e.tick(NOW)
    assert len(s["pending"])==3
    e.tick(NOW+2)
    assert len(s["positions"])==3 and s["cash"]>=16
    s["watch"].remove("B_USDT")
    e.tick(NOW+4)
    assert not s["pending"]
    s["cash"]-=1
    e.tick(NOW+6)
    assert s["cooldown"]==NOW+86406
    later=NOW+86407
    for sym,b in f.books.items():
        b.stamp=f.checked[sym]=later
        f.rows[sym]=[[r[0]+86400,*r[1:]] for r in bars()]
    e.tick(later)
    assert not s["cooldown"] and s["running"]
    e.db.close()


def test_first_snapshot(tmp_path):
    from replay_books import replay_depth
    f=Feed(tmp_path)
    e=Engine(tmp_path,f)
    e.tick(NOW)
    b=f.books[SYM]=Book()
    b.bids={100:5}
    b.asks={100.05:5}
    b.seq=1
    b.stamp=f.checked[SYM]=NOW
    f.rules[SYM]=RULE
    f.rows[SYM]=bars()
    e.s["watch"]=[SYM]
    e.tick(NOW+2)
    assert replay_depth(tmp_path,SYM,40,.2)["samples"]==1
    e.db.close()


def test_notifications(tmp_path,monkeypatch):
    received=[]
    monkeypatch.setattr(notifications,"deliver",lambda channel,text:received.append((channel,text)))
    async def exercise():
        e=Engine(tmp_path,Feed(tmp_path))
        e.s["alerts"]["discord"]=True
        e.command("emergency")
        task=asyncio.create_task(notifications.worker(e))
        try:
            for _ in range(30):
                await asyncio.sleep(.05)
                if received:
                    break
            assert received==[("discord","Paper engine • emergency")]
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            e.db.close()
    asyncio.run(exercise())


def test_ui_and_settings(tmp_path):
    with TestClient(create_app(tmp_path,"secret",8876,False),base_url="http://127.0.0.1:8876") as c:
        assert c.get("/").status_code==200
        c.headers["X-Vector"]="1"
        c.post("/api/login",json={"password":"secret"}).raise_for_status()
        for invalid in ["BTC_EUR",".../A_USDT","A\\B_USDT"]:
            assert c.post("/api/add",json={"symbol":invalid}).status_code==400
        assert c.post("/api/settings",json={"budget":300,"reinvest":0,"fee":.2}).status_code==400
        assert c.post("/api/add",json={"symbol":"BTC/USDT"}).is_success
        assert c.post("/api/start",json={}).is_success
        assert c.post("/api/settings",json={"budget":20,"reinvest":0,"fee":.2}).status_code==400
