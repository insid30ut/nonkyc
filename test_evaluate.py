import pytest
from evaluate import compare,download
from strategy import replay
from test_vector import NOW,RULE,SYM,bars


def spike(rows,i):
    rows[i][4]=rows[i][2]=104
    rows[i][5]=400


def test_costs_reconcile():
    rows=bars()
    spike(rows,-2)
    r=replay(SYM,rows,RULE,40,.002)["results"][0]
    assert r["trades"]==1 and r["costs"]>0
    assert r["gross"]-r["costs"]==pytest.approx(r["pnl"])


def test_periods_do_not_overlap():
    rows=bars(1000)
    spike(rows,300)
    parts=compare(SYM,rows,RULE,40,.002)
    assert parts["Later"]["start"]==rows[600][0]
    assert parts["Earlier"]["end"]==rows[599][0]
    assert parts["Earlier"]["results"][0]["trades"]==1
    assert parts["Later"]["results"][0]["trades"]==0
    assert parts["Later"]["holdMatched"]==pytest.approx(parts["Later"]["hold"]*.2)


def test_download_pages_without_gaps():
    calls=[]
    def get(path,params):
        if path=="info":
            return dict(RULE,symbol="BTC/USDT")
        calls.append(params)
        return dict(bars=[dict(time=t*1000,open=1,high=1,low=1,close=1,volume=1)
                          for t in range(params["from"],params["to"]+300,300)])
    d=download(SYM,40,get,NOW+100,pause=0)
    times=[r[0] for r in d["rows"]]
    assert len(calls)==3 and len(times)==40*288
    assert all(b-a==300 for a,b in zip(times,times[1:]))
    assert times[-1]+300<=NOW+100
