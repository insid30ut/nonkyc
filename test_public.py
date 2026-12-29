"""Opt-in public network smoke test. Never uses a private exchange endpoint."""
import os
import time
import pytest
from fastapi.testclient import TestClient
from app import create_app
from replay_books import replay_depth


@pytest.mark.skipif(os.getenv("VECTOR_CHECK_PUBLIC")!="1",reason="Public data test is opt-in")
def test_feed(tmp_path):
    with TestClient(create_app(tmp_path,"test",8879),base_url="http://127.0.0.1:8879") as c:
        c.headers["X-Vector"]="1"
        def post(cmd,**kwargs):
            c.post("/api/"+cmd,json=kwargs).raise_for_status()
        post("login",password="test")
        post("add",symbol="BTC_USDT")
        post("start")
        for i in range(30):
            time.sleep(1)
            s=c.get("/api/state").json()
            if s["hours"]>0:
                break
        candles=s["markets"]["BTC_USDT"]["candles"]
        assert s["hours"]>0 and len(candles)==2016 and candles[-1][0]-candles[-2][0]==300
        post("backtest",symbol="BTC_USDT")
        for _ in range(20):
            time.sleep(.5)
            report=c.get("/api/state").json()["report"]
            if report["status"]!="Running":
                break
        assert report["status"]=="Complete" and len(report["results"])==7
        post("emergency")
        assert c.get("/api/state").json()["emergency"]
    assert replay_depth(tmp_path,"BTC_USDT",40,.2)["samples"]>0
