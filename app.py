import asyncio
import contextlib
import hmac
import math
import os
from pathlib import Path
import re
import secrets
import time
import webbrowser

import uvicorn
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from engine import Engine, PREVIEW, WAIVERS
from market import Feed
from strategy import replay, LOOKBACK, PROFILES, profile_bars
import notifications

BASE=Path(__file__).resolve().parent


@contextlib.contextmanager
def exclusive(folder):
    with (folder/"engine.lock").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


async def run(e):
    tasks={}
    try:
        while True:
            desired=e.symbols()|{PREVIEW}
            for sym in tasks.keys()-desired:
                for task in tasks.pop(sym):
                    task.cancel()
            for sym in sorted(desired-tasks.keys()):
                tasks[sym]=[asyncio.create_task(fn(sym)) for fn in (e.feed.poll,e.feed.stream,e.feed.trade_stream)]
            e.step(time.time())  # after an error, keep checking stops at the usual pace
            await asyncio.sleep(2)
    finally:
        for pair in tasks.values():
            for task in pair:
                task.cancel()


async def research(e,symbol):
    s=e.s
    report=dict(symbol=symbol,status="Running",results=[],hold=0)
    s.update(report=report,backtested=False)
    e.save()
    try:
        result=await asyncio.to_thread(replay,symbol,e.feed.rows[symbol],e.feed.rules[symbol],
                                       s["budget"],s["fee"]/100,s["profile"])
        if s["report"] is report:
            s.update(report=result,backtested=True)
            e.log("Historical replay completed • "+symbol,False)
    except Exception:
        report["status"]="Failed"
        e.log("Replay failed • check candle history",False)
    e.save()


def number(body,name,low,high):
    value=body.get(name)
    if type(value) not in (int,float) or not low<=value<=high or not math.isfinite(value):
        raise ValueError(f"{name} must be between {low} and {high}")
    return float(value)


def configure(e,b):
    s=e.s
    budget=number(b,"budget",1,49.99)
    fee=number(b,"fee",.001,5)
    reinvest=number(b,"reinvest",0,100)
    profile=b.get("profile",s["profile"])
    auto=b.get("autoGrid",s["autoGrid"])
    if profile not in tuple(PROFILES) or type(auto)!=bool:
        raise ValueError("Invalid activity profile")
    if budget!=s["budget"] and s["trades"]:
        raise ValueError("The starting allocation is locked after the first paper fill.")
    if (budget,fee,reinvest,profile,auto)!=(s["budget"],s["fee"],s["reinvest"],s["profile"],s["autoGrid"]):
        if s["running"] or s["positions"] or s["pending"]:
            raise ValueError("Pause with no open positions before changing rules.")
        if budget!=s["budget"]:
            s.update(budget=budget,costBase=budget,cash=budget,equity=budget,baseline=budget,
                     dayBudget=budget,equityBeforeTick=budget)
        s.update(reinvest=reinvest,fee=fee,profile=profile,autoGrid=auto)
        e.analyzed.clear()
        e.invalidate()


def create_app(folder,password,port,online=True,launch=False):
    folder=Path(folder)
    folder.mkdir(exist_ok=True,parents=True)
    token=secrets.token_urlsafe(36)
    host=f"127.0.0.1:{port}"
    jobs=set()

    @contextlib.asynccontextmanager
    async def lifespan(app):
        with exclusive(folder):
            e=app.state.engine=Engine(folder,Feed(folder))
            if online:
                jobs.update([asyncio.create_task(run(e)),asyncio.create_task(notifications.worker(e))])
            if launch:
                asyncio.get_running_loop().call_later(1,webbrowser.open,"http://"+host)
            try:
                yield
            finally:
                pending=list(jobs)
                for t in pending:
                    t.cancel()
                await asyncio.gather(*pending,return_exceptions=True)
                e.save()
                e.db.close()

    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

    @app.middleware("http")
    async def guard(req:Request,next_handler):
        if req.headers.get("host")!=host or req.headers.get("origin","http://"+host)!="http://"+host:
            return JSONResponse({"detail":"Local access only"},403)
        if req.method=="POST" and req.headers.get("x-vector")!="1":
            return JSONResponse({"detail":"Request rejected"},403)
        if req.url.path.startswith("/api/") and req.url.path!="/api/login":
            if not hmac.compare_digest(req.cookies.get("vector","").encode(),token.encode()):
                return JSONResponse({"detail":"Sign in with the code in the Vector terminal."},401)
        resp=await next_handler(req)
        resp.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
            "Content-Security-Policy":"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"})
        return resp

    @app.post("/api/login")
    async def login(body:dict):
        if not hmac.compare_digest(str(body.get("password","")).encode(),password.encode()):
            await asyncio.sleep(1)
            raise HTTPException(401,"Incorrect sign-in code")
        resp=JSONResponse({"ok":True})
        resp.set_cookie("vector",token,httponly=True,samesite="strict")
        return resp

    @app.get("/api/state")
    async def state():
        return app.state.engine.view()

    @app.post("/api/{action}")
    async def command(action:str,body:dict):
        e=app.state.engine
        s=e.s
        symbol=str(body.get("symbol","")).upper().replace("/","_")
        try:
            if action in ("start","pause","emergency","reset"):
                e.command(action)
            elif action=="add":
                if not re.fullmatch("[A-Z0-9.-]{1,24}_USDT",symbol):
                    raise ValueError("Use a USDT pair such as BTC_USDT.")
                if symbol not in s["watch"]:
                    s["watch"].append(symbol)
                    if s["autoGrid"]:
                        s["grids"].append(symbol)
                    e.log("Watchlist added • "+symbol,False)
            elif action=="remove":
                if symbol in s["watch"]:
                    s["watch"].remove(symbol)
                    e.cancel(symbol,"watchlist removal")
                    if symbol in s["grids"]:
                        s["grids"].remove(symbol)
                    s["entered"].pop(symbol,None)
                    s["pending"].pop(symbol,None)
                    e.log("Removed • existing holdings exit only • "+symbol,False)
            elif action in ("grid","limit","buy"):
                amount=number(body,"amount",.01,50) if action!="grid" else None
                limit=number(body,"price",1e-18,1e12) if action=="limit" else None
                e.manual(symbol,time.time(),action,amount,limit)
            elif action=="cancel":
                if symbol not in s["watch"]:
                    raise ValueError("Unknown pair")
                if symbol in s["grids"]:
                    s["grids"].remove(symbol)
                e.cancel(symbol,"user request")
                s["pending"].pop(symbol,None)
                if e.markets.get(symbol,{}).get("candles"):
                    s["entered"][symbol]=int(time.time()//60-1)*60
            elif action=="settings":
                configure(e,body)
            elif action=="alerts":
                for key in s["alerts"]:
                    s["alerts"][key]=body.get(key) is True
                    if not s["alerts"][key]:
                        e.db.execute("DELETE FROM alerts WHERE channel=?",(key,))
                e.log("Notification preferences saved",False)
            elif action=="override" and body.get("confirm") is True:
                targets=body.get("targets",list(WAIVERS))
                if not isinstance(targets,list) or not targets or any(t not in WAIVERS for t in targets):
                    raise ValueError("Choose the time minimum, the trade minimum or both.")
                s["waived"].update(dict.fromkeys(targets,True))
                e.log(f"Paper minimum waived ({' and '.join(targets)}) at {s['hours']:.2f} hours and {s['completed']} closes. Live remains locked.",False)
            elif action=="backtest":
                if len(profile_bars(e.feed.rows.get(symbol,[]),s["profile"]))<=LOOKBACK or symbol not in e.symbols()|{PREVIEW}:
                    raise ValueError(f"Wait for at least {LOOKBACK+1} closed candles on a tracked pair.")
                if s["report"] and s["report"]["status"]=="Running":
                    raise ValueError("A replay is in progress.")
                job=asyncio.create_task(research(e,symbol))
                jobs.add(job)
                job.add_done_callback(jobs.discard)
                await asyncio.sleep(0)
            else:
                raise ValueError("Action unavailable. Live trading is locked.")
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc
        e.save()
        return {"ok":True}

    if (BASE/"web/dist").exists():
        app.mount("/",StaticFiles(directory=BASE/"web/dist",html=True))
    return app


if __name__=="__main__":
    code=secrets.token_urlsafe(12)
    print("Vector • http://127.0.0.1:8876 • Paper only\nSign-in code:",code,flush=True)
    uvicorn.run(create_app(BASE/"data",code,8876,launch=True),host="127.0.0.1",port=8876,access_log=False)
