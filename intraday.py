"""Local trade-time candles and paper-only short-horizon signal checks."""
import math
from statistics import fmean

FRAMES=(5,15,30,60)
FAST_NAMES=("Book pressure","Micro scalp","Volume surge","Rapid dip")


class Tape:
    def __init__(self):
        self.trades={}
        self.sequence=None
        self.connected=False
        self.error="Connecting"
        self.start=0
        self.revision=0
        self.cached=None
        self.fives=None

    def apply(self,frame,now):
        p=frame["params"]
        snapshot=frame["method"]=="snapshotTrades"
        seq=int(p["sequence"])
        batch={}
        for r in reversed(p["data"]):
            ts=int(r["timestampms"])
            price,qty=float(r["price"]),float(r["quantity"])
            if (ts<=0 or ts>now*1000+3000 or not math.isfinite(price*qty)
                    or min(price,qty)<=0 or r["side"] not in ("buy","sell")):
                raise ValueError("Invalid trade")
            batch[str(r["id"])]=(ts,price,qty,r["side"])
        if snapshot:
            if not self.trades.keys() & batch.keys():
                self.trades.clear()
                # The earliest snapshot bucket may begin before our history.
                self.start=min((t[0]/1000 for t in batch.values()),default=now)
            self.connected=True
            self.error=""
        else:
            if not self.connected:
                raise ValueError("Trade snapshot required")
            if batch.keys()<=self.trades.keys():
                return
            if seq!=self.sequence+1:
                self.connected=False
                raise ValueError("Trade sequence gap")
        self.sequence=seq
        self.trades.update(batch)
        if len(self.trades)>12000:
            latest=sorted(self.trades.items(),key=lambda item:item[1][0])[-10000:]
            self.trades=dict(latest)
            self.start=latest[0][1][0]/1000
        self.revision+=1

    def bar(self,start,previous):
        """The 5m candle from confirmed trades. None if its trades are incomplete."""
        if start<self.start:
            return None
        if not self.fives or self.fives[0]!=self.revision:
            bars={}
            for ts,px,qty,_ in sorted(self.trades.values(),key=lambda trade:trade[0]):
                t=ts//300000*300
                b=bars.setdefault(t,[t,px,px,px,px,0.])
                b[2]=max(b[2],px)
                b[3]=min(b[3],px)
                b[4]=px
                b[5]+=qty
            self.fives=(self.revision,bars)
        # The sequenced stream proves that nothing traded, so the price is unchanged.
        return list(self.fives[1].get(start) or [start,*[previous]*4,0.])

    def candles(self,now):
        key=(int(now)//5,self.revision)
        if self.cached and self.cached[0]==key:
            return self.cached[1]
        groups={sec:{} for sec in FRAMES}
        for ts,px,qty,side in sorted(self.trades.values(),key=lambda trade:trade[0]):
            for sec,rows in groups.items():
                start=ts//(sec*1000)*sec
                if start<self.start or start+sec>now or start<now-181*sec:
                    continue
                bar=rows.setdefault(start,[start,px,px,px,px,0.,0.])
                bar[2]=max(bar[2],px)
                bar[3]=min(bar[3],px)
                bar[4]=px
                bar[5]+=qty
                if side=="buy":
                    bar[6]+=qty
        result={str(sec):list(rows.values())[-180:] for sec,rows in groups.items()}
        self.cached=(key,result)
        return result


def fill_quiet(rows):
    """NonKYC omits a candle when nothing trades. Restore up to three in a row.

    A longer hole could be an outage, so it stays a gap and blocks entries."""
    out=[]
    for row in rows:
        if out and row[0]-out[-1][0]<=1200:
            close=out[-1][4]
            out+=[[t,*[close]*4,0.] for t in range(out[-1][0]+300,row[0],300)]
        out.append(row)
    return out


def rolling(rows,live,now):
    """Closed candles plus the forming one, with volume over the last five minutes."""
    if not live or not rows:
        return rows
    left=max(0,1-(now-live[0])/300)
    return [*rows,[*live[:5],live[5]+rows[-1][5]*left]]


def aggregate(rows,seconds):
    n=seconds//300
    result=[]
    for i in range(n-1,len(rows)):
        if (rows[i][0]+300)%seconds:
            continue
        part=rows[i-n+1:i+1]
        if any(row[0]!=part[0][0]+j*300 for j,row in enumerate(part)):
            continue
        result.append([part[0][0],part[0][1],max(x[2] for x in part),min(x[3] for x in part),
                       part[-1][4],sum(x[5] for x in part)])
    return result


def pressure(book,now):
    if not book or not book.valid(now):
        return None
    bid=sum(p*book.bids[p] for p in sorted(book.bids,reverse=True)[:5])
    ask=sum(p*book.asks[p] for p in sorted(book.asks)[:5])
    return bid/(bid+ask)


def analyze(tape,book,rows,now,profile,fee,base):
    frames=tape.candles(now)
    frames=dict(frames)
    for sec in (900,3600):
        frames[str(sec)]=aggregate(rows[-2160:],sec)[-180:]
    frames["300"]=rows[-180:]
    depth=pressure(book,now)
    last=max((t[0] for t in tape.trades.values()),default=0)/1000
    info=dict(frames=frames,last=last,connected=tape.connected,depth=depth,reason=tape.error,
              scores={},signal="",score=0,flow=None,volume=None)
    def skip(reason):
        info["reason"]=reason
        return info,None
    if not tape.connected:
        return info,None
    five,short,half,minutes=[frames[str(k)] for k in FRAMES]
    def latest(bars,period):
        return bars and bars[-1][0]==int(now//period-1)*period
    if five and latest(five,5):
        info["flow"]=five[-1][6]/five[-1][5]
    if not latest(minutes,60):
        return skip("Waiting for a completed minute with trades")
    minute=minutes[-1]
    if len(minutes)<4 or minutes[-4][0]!=minute[0]-180:
        return skip("Need four consecutive traded minutes")
    ratio=minute[5]/fmean(b[5] for b in minutes[-4:-1])
    info["volume"]=ratio
    if not latest(short,15) or not latest(half,30) or now-last>20:
        return skip("Waiting for recent 15s and 30s trades")
    if depth is None or not base.get("atr") or not rows:
        return skip("Waiting for confirmed market data")
    quarter,hour=frames["900"],frames["3600"]
    if not all(latest(bars,sec) for bars,sec in ((rows,300),(quarter,900),(hour,3600))):
        return skip("Waiting for trend confirmation")
    bid,ask=max(book.bids),min(book.asks)
    spread=(ask-bid)/ask
    flow=info["flow"] if info["flow"] is not None else half[-1][6]/half[-1][5]
    last_close=minute[4]
    rising=last_close>minutes[-2][4]
    momentum=short[-1][4]>=short[-1][1] and half[-1][4]>=half[-1][1]
    dip=minute[3]<=minutes[-2][4]*.995 and last_close>minute[3]*1.003
    strength=round(25*depth+25*flow+15*min(1,ratio/2)+10*momentum)
    candidates={
        "Book pressure": depth>=.65 and flow>=.6 and rising,
        "Micro scalp": momentum and rising and flow>.55 and spread<.002,
        "Volume surge": ratio>=2 and rising and flow>.5,
        "Rapid dip": dip and flow>.55 and momentum,
    }
    info["scores"]={k:strength+25*bool(v) for k,v in candidates.items()}
    if profile=="Conservative":
        return skip("Conservative profile monitors short frames only")
    if base["reason"] in ("Liquidity or volatility filter","Conflicting signals"):
        return skip("Base strategy safety filter")
    if (spread>.01 or base["atr"]/ask>.06 or abs(ask/last_close-1)>.015
            or bid<max(rows[-4][4],rows[-1][1])*.97):
        return skip("Spread, volatility or price drift too high")
    if rows[-1][4]<rows[-1][1] or quarter[-1][4]<quarter[-1][1] or hour[-1][4]<hour[-1][1]:
        return skip("Waiting for 5m, 15m and 1h trend agreement")
    name=next((k for k,v in candidates.items() if v),None)
    if not name or strength+25 < (55 if profile=="Active" else 65):
        return skip("No qualifying short-term signal")
    atr=base["atr"]
    target=last_close+max(atr*(1.2 if name=="Micro scalp" else 1.8),last_close*.004)
    if target*(1-fee)*.999<=ask*(1+fee)*1.001:
        return skip("Target does not cover simulated costs")
    info.update(signal=name,score=strength+25,reason="Short-term setup confirmed")
    return info,dict(strategy=name,score=strength+25,stop=min(minute[3]-.2*atr,ask-1.6*atr),
                     atr=atr,target=target,reason="",fastEntry=True)
