"""Shared closed-bar signals and risk rules for replay and paper trading."""
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from statistics import fmean, pstdev

NAMES = ["Momentum", "Breakout", "Mean reversion", "Trend pullback", "RSI dip", "Bollinger rebound"]
SLIP = .001  # extra execution friction per side in addition to the observed spread
BAR = 300
LOOKBACK = 14 * (3600 // BAR)  # retain fourteen hourly closes
PROFILES = {"Conservative": (75, 900), "Balanced": (65, BAR), "Active": (55, BAR)}
MIN_SCORE = PROFILES["Balanced"][0]


def profile_bars(rows, profile):
    """Only use complete UTC quarter hours for the conservative signal."""
    if profile!="Conservative":
        return rows
    out=[]
    for i in range(2,len(rows)):
        a,b,c=rows[i-2:i+1]
        if a[0]%900==0 and b[0]==a[0]+300 and c[0]==a[0]+600:
            out.append([a[0],a[1],max(a[2],b[2],c[2]),min(a[3],b[3],c[3]),c[4],a[5]+b[5]+c[5]])
    return out


def rsi(values):
    changes=[b-a for a,b in zip(values[-15:-1],values[-14:])]
    total=sum(map(abs,changes))
    return 100*sum(max(0,x) for x in changes)/total if total else 50


def setup(rows, spread=0, only=None, profile="Balanced"):
    threshold,interval=PROFILES[profile]
    data = rows[-LOOKBACK:]
    if len(data) < LOOKBACK:
        return dict(score=0, scores={}, strategy="", reason=f"Waiting for {LOOKBACK} closed candles")
    if any(r[0] % interval or r[0]-p[0]!=interval for p,r in zip(data,data[1:])):
        return dict(score=0, scores={}, strategy="", reason=f"Gap in {interval//60}m candles")
    closes = [r[4] for r in data]
    last = closes[-1]
    atr = max(last * .001, fmean(max(h, prev) - min(l, prev)
              for (_, _, h, l, _, _), prev in zip(data[-14:], closes[-15:-1])))
    mean = fmean(closes[-21:-1])
    high = max(r[2] for r in data[-21:-1])
    low = min(r[3] for r in data[-6:])
    hourly = [r[4] for r in data if (r[0]+interval) % 3600 == 0]
    trend = (fmean(hourly[-3:]) - fmean(hourly[-14:])) / atr
    impulse = (last - closes[-5]) / atr
    volume = data[-1][5] / max(1e-15, fmean(r[5] for r in data[-21:-1]))
    sigma = max(atr / 2, pstdev(closes[-21:-1]))
    bounce = last > closes[-2]
    rising = trend > .35
    previous=rsi(closes[:-1])
    current=rsi(closes)
    lower=mean-2*pstdev(closes[-21:-1])
    factors = {
        "Momentum": (rising and impulse > .8, min(1, impulse / 2)),
        "Breakout": (last > high and volume > 1.2, min(1, .6 + (last-high)/atr)),
        "Mean reversion": (abs(trend)<1.5 and bounce and last<mean-sigma, min(1, (mean-last)/(2*sigma))),
        "Trend pullback": (rising and bounce and low <= mean < last < mean+atr, 1-(last-mean)/(2*atr)),
        "RSI dip": (previous<30 and current>previous and bounce and last<mean, min(1,(50-previous)/30)),
        "Bollinger rebound": (closes[-2]<lower<last<mean, min(1,max(0,(mean-last)/sigma)))
    }
    common = 20*min(volume/2, 1) + 15*max(0, 1-spread/.015) + 10*max(0,1-atr/last/.06)
    scores = {k: round(common + (25 if valid else 0) + 30*max(0, power))
              for k,(valid,power) in factors.items()}
    candidates = [k for k in NAMES if factors[k][0] and (not only or only==k)]
    name = max(candidates or [only or max(scores,key=scores.get)], key=scores.get)
    reason = ""
    if not candidates:
        reason = "No strategy meets its entry conditions"
    elif scores[name]<threshold:
        reason = f"Score below {threshold} required for entry"
    elif set(candidates)&set(NAMES[:2]) and set(candidates)&set(NAMES[4:]+["Mean reversion"]):
        reason = "Conflicting signals"
    elif spread>.01 or atr/last>.06 or volume<.3:
        reason = "Liquidity or volatility filter"
    distance = max(1.6*atr, last-low+.2*atr)
    target = {"RSI dip":mean,"Bollinger rebound":mean,"Mean reversion":mean, "Trend pullback":max(high,last+atr),
              "Momentum":last+2*distance, "Breakout":last+1.8*distance}[name]
    return dict(score=scores[name], scores=scores, strategy=name, reason=reason,
                stop=last-distance, target=target, atr=atr, close=last)


def rounded(x, places, up=False):
    return float(Decimal(str(x)).quantize(Decimal(1).scaleb(-int(places)),
                 rounding=ROUND_UP if up else ROUND_DOWN))


def enough(qty, price, rules):
    minimum = float(rules.get("minQuote") or rules.get("minimumQuote") or 0)
    return (qty>0 and qty>=float(rules["minimumQuantity"]) and
            (not rules.get("isMinQuoteActive", True) or price*qty>=minimum))


def size(signal, price, capital, cash, fee, rules):
    """Price includes entry slippage. Fee is a fraction."""
    if signal["reason"]:
        return 0
    stop = rounded(signal["stop"], rules["priceDecimals"])
    if not 0 < stop < price < signal["target"]:
        return 0
    cost = price*(1+fee)
    loss = cost - stop*(1-SLIP)*(1-fee)
    if signal["target"]*(1-SLIP)*(1-fee) <= cost:
        return 0
    qty = rounded(min(capital*.2/cost, cash/cost, capital*.005/loss), rules["quantityDecimals"])
    return qty if enough(qty,stop*(1-SLIP),rules) and enough(qty,price,rules) else 0


def exit_now(pos, bid):
    if bid <= pos["stop"] or pos.get("closing"):
        return True
    if bid >= pos["target"]:
        if pos["strategy"] in ("Mean reversion","RSI dip","Bollinger rebound","Micro-grid","Manual limit","Manual buy","Micro scalp","Rapid dip"):
            return True
        pos["trailing"] = True
    if pos.get("trailing"):
        pos["stop"] = max(pos["stop"], bid-pos["atr"]*1.5)
    return False


def replay(symbol, bars, rules, budget, fee, profile="Balanced"):
    """Candle proxy, next open entry. Stop takes precedence on ambiguous bars."""
    bars=profile_bars(bars,profile)
    if len(bars)<=LOOKBACK:
        raise ValueError("Insufficient closed candles")
    results=[]
    for only in [None,*NAMES]:
        equity=peak=budget
        draw=trades=wins=gross=0
        pos=None
        for i in range(LOOKBACK,len(bars)):
            t,o,h,l,c,v=bars[i]
            if not pos and v and t-bars[i-1][0]==PROFILES[profile][1]:
                s=setup(bars[i-LOOKBACK:i], .002, only,profile)
                price=o*(1+SLIP+.001)
                q=rounded(min(size(s,price,min(equity,budget),equity,fee,rules),
                              bars[i-1][5]*.01),rules["quantityDecimals"])
                if q and enough(q,s["stop"]*(1-SLIP),rules):
                    pos=dict(s,qty=q,entry=price,open=o)
            if pos:
                fill=None
                if l<=pos["stop"]:
                    fill=min(o,pos["stop"])
                elif pos["strategy"] in ("Mean reversion","RSI dip","Bollinger rebound") and h>=pos["target"]:
                    fill=pos["target"]
                elif exit_now(pos,c) or i==len(bars)-1:
                    fill=c
                if fill is not None:
                    pnl=pos["qty"]*(fill*(1-SLIP-.001)*(1-fee)-pos["entry"]*(1+fee))
                    equity+=pnl
                    gross+=pos["qty"]*(fill-pos["open"])
                    trades+=1
                    wins+=pnl>0
                    pos=None
            marked=equity+(pos["qty"]*(c*(1-fee)-pos["entry"]*(1+fee)) if pos else 0)
            peak=max(peak,marked)
            draw=max(draw,100*(1-marked/peak))
        results.append(dict(name=only or "Adaptive",trades=trades,pnl=100*(equity/budget-1),
                            drawdown=draw,winrate=100*wins/max(1,trades),
                            gross=100*gross/budget,costs=100*(gross-(equity-budget))/budget))
    return dict(symbol=symbol,status="Complete",profile=profile,results=results,
                hold=100*(bars[-1][4]/bars[LOOKBACK][1]-1), start=bars[LOOKBACK][0],end=bars[-1][0])
