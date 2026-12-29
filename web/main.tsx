import {useState,useEffect,useRef,type FormEvent} from 'react'
import {createRoot} from 'react-dom/client'
import {LayoutDashboard, Star, ListOrdered, FlaskConical, Settings2, ChevronRight, CircleStop, Play, Pause, ShieldCheck, CircleAlert, Radio, Wallet, Banknote, Layers, ChartSpline, Plus, LockKeyhole, RotateCcw, X, type LucideIcon} from 'lucide-react'
import {Chart} from './Chart'
import {Panel,Meter,Positions,Watch,ActivityLog,Research,Settings,Orders} from './Pages'
import {BTC,fmt,price,pair,change,type State,type Action} from './model'
import '@fontsource-variable/manrope/index.css'
import '@fontsource/ibm-plex-mono/latin-500.css'
import './style.css'

const pages=['Overview','Watchlist','Activity','Research','Settings'] as const
type Page=typeof pages[number]
const icons=[LayoutDashboard,Star,ListOrdered,FlaskConical,Settings2]

function Logo(){
  return <div className="brand row"><svg viewBox="0 0 36 32" width="34" height="30" aria-hidden="true"><path fill="currentColor" d="M0 2h9l8.8 15.4L26.7 2H36L18 32z"/><path fill="currentColor" d="M13 2h9.6l-4.8 8.2z"/></svg>Vector</div>
}
function Metric({name,value,unit,Icon,tone}:{name:string;value:string;unit:string;Icon:LucideIcon;tone?:string}){
  return <div className="metric"><div className="row"><Icon/>{name}</div><div className={'value '+(tone||'')}>{value} <small>{unit}</small></div></div>
}
function Analysis({s,symbol,offline}:{s:State;symbol:string;offline:boolean}){
  const [now,setNow]=useState(()=>Math.floor(Date.now()/1000))
  useEffect(()=>{
    const id=setInterval(()=>setNow(Math.floor(Date.now()/1000)),1000)
    return ()=>clearInterval(id)
  },[])
  const m=s.markets[symbol]
  const interval=s.interval??900
  const left=interval-now%interval
  const stale=(m?.candles.at(-1)?.[0]??0)+2*interval<=now
  const clock=(v:number)=>String(v).padStart(2,'0')
  const update=m?.updated
  const f=m?.fast
  const share=(v:number|null)=>v==null?'—':fmt(v*100,1)+'%'
  return <><section className="analysis">
    <div><small>{pair(symbol)} · {m?.strategy||'Analysis'} {m?.fresh?m.score+'/100':''}</small>
      <b>{offline?'Disconnected • last known data':!s.interval?'Restart Vector to enable 5m analysis':m?.decision||'Loading market data'}</b></div>
    <div><small>Last book update</small><b>{update?new Date(update*1000).toLocaleTimeString()+' · '+Math.max(0,now-Math.floor(update))+'s ago':'Waiting'}</b></div>
    <div><small>{m?.intrabar?'Checking signals live · candle closes in':`Next ${interval/60}m evaluation`}</small><b className="positive">{offline?'Offline':stale?'Awaiting close data':clock(Math.floor(left/60))+':'+clock(left%60)}</b></div>
  </section>
  {f&&<section className="pulse">
    <div><small>Trade stream</small><b>{!offline&&f.connected?'Connected':'Offline'} · {f.last?Math.max(0,now-Math.floor(f.last))+'s ago':'Waiting'}</b></div>
    <div><small>Bid depth · top 5</small><b>{share(f.depth)}</b></div>
    <div><small>Buy volume · 5s</small><b>{share(f.flow)}</b></div>
    <div><small>1m volume vs prior 3</small><b>{f.volume==null?'—':fmt(f.volume)+'×'}</b></div>
    <div><small>Next minute</small><b>{clock(Math.floor((60-now%60)/60))}:{clock((60-now%60)%60)}</b></div>
    <p>{f.signal&&f.signal+' · '+f.score+'/100 · '}{f.reason}</p>
  </section>}</>
}
function Terminal({s,act,offline}:{s:State;act:Action;offline:boolean}){
  const [page,show]=useState<Page>('Overview')
  const [chosen,select]=useState<string>()
  const symbol=chosen&&(chosen===BTC||s.watch.includes(chosen))?chosen:s.watch[0]||BTC
  const nav=(p:Page)=>{show(p);window.scrollTo(0,0)}
  const view=(symbol:string)=>{select(symbol);nav('Overview')}
  const cooling=s.cooldown>0
  const pending=Object.keys(s.pending||{})
  const capital=Math.max(0,Math.min(s.costBase,s.cash+s.positions.reduce((v,p)=>v+p.basis,0)))
  const status=offline?'Disconnected':s.emergency?'Stopped':cooling?'Cooldown':s.running?'Running':'Paused'
  const current=s.markets[symbol]
  const tracked=[...s.watch,...s.positions.map(p=>p.symbol)]
  const online=(tracked.length?tracked:[BTC]).every(k=>s.markets[k]?.fresh)&&!offline
  return <>
    <aside>
      <Logo/>
      <div className="exchange row"><span>N</span><div>NonKYC<small>Spot exchange</small></div></div>
      <nav>{pages.map((p,i)=>{
        const Icon=icons[i]
        return <button key={p} aria-current={p===page?'page':undefined} onClick={()=>nav(p)}><Icon/>{p}</button>
      })}</nav>
      <div className="foot">
        <button className="lock" onClick={()=>nav('Research')}><LockKeyhole/>Live locked<ChevronRight/></button>
        <span className={'row '+(online?'positive':'')}><Radio/>{offline?'Server offline':online?'Feed connected':'Feed waiting'}</span>
      </div>
    </aside>
    <main><header>
      <div className="row title"><h1>{page}</h1><span className="paper">Paper</span></div>
      <div className="row controls">
        <span className={'row state '+(status==='Running'?'positive':s.emergency?'negative':'')}><i/>{status}</span>
        {s.emergency?<button disabled={offline} onClick={()=>confirm('Reset the emergency lock? Review your positions and any active cooldown first.')&&act('reset',{},'Lock reset')}><RotateCcw/>Reset lock</button>:
          <button className={s.running?'':'primary'} disabled={offline||cooling&&!s.running} onClick={()=>act(s.running?'pause':'start')}>{s.running?<><Pause/>Pause bot</>:<><Play/>Start bot</>}</button>}
        <button disabled={s.emergency} className="danger" onClick={()=>act('emergency',{},'Emergency stop requested')}><CircleStop/>Emergency stop</button>
      </div>
    </header>
    {offline&&<div role="alert" className="banner"><CircleAlert/>Server unavailable. Displayed values may be stale. Reconnecting…</div>}
    {s.emergency&&<div role="alert" className="banner"><CircleAlert/>Emergency lock active. Review order status before manually resetting.</div>}
    {cooling&&<div className="banner"><CircleAlert/>Daily loss pause until at least {new Date(s.cooldown*1000).toLocaleString()}.</div>}
    <div key={page} className="content stack">
    {page==='Overview'&&<>
      <section className="metrics">
        <Metric Icon={Wallet} name="Account equity" value={fmt(s.equity)} unit="USDT"/>
        <Metric Icon={Banknote} name="Available cash" value={fmt(s.cash-(s.reserved??0))} unit="USDT"/>
        <Metric Icon={ChartSpline} name="Daily P&L" value={change(s.daily)} unit="USDT" tone={s.daily<0?'negative':s.daily>0?'positive':''}/>
        <Metric Icon={Layers} name="Reserved profit" value={fmt(s.reserve)} unit="USDT"/>
      </section>
      <Analysis s={s} symbol={symbol} offline={offline}/>
      <div className="grid feature">
        <Chart s={s} symbol={symbol} select={select}/>
        <Panel title="Risk monitor" action={<ShieldCheck className="positive" size={19}/>}>
          <div className="pad risk">
            <Meter name="Slots in use" value={s.slots??s.positions.length+pending.length} total={3}/>
            <Meter name="Daily loss" value={Math.max(0,-s.daily)} total={(s.dayBudget??s.budget)*.02} suffix=" USDT" warn/>
            <div className="detail">
              <div>Position cap<b>{fmt(capital*.2)} USDT</b></div>
              <div>Risk per trade<b>0.5%</b></div>
              <div>Reinvestment<b>{s.reinvest}%</b></div>
            </div>
            <button className="link" onClick={()=>nav('Research')}>View validation <ChevronRight/></button>
          </div>
        </Panel>
      </div>
      {!!pending.length&&<div className="banner">Pending buys · {pending.map(pair).join(', ')}</div>}
      <Orders s={s} act={act}/>
      <Positions s={s}/>
      <div className="grid two">
        <Panel title="Watchlist" action={<button className="ghost" onClick={()=>nav('Watchlist')}><Plus/>Add pair</button>}>
          {s.watch.length?s.watch.map(k=><button className="watchrow" key={k} onClick={()=>view(k)}><b>{pair(k)}</b><span>{price(s.markets[k]?.price)}</span><ChevronRight/></button>):<div className="empty"><Star/>Add a pair to approve it for paper trading.</div>}
        </Panel>
        <Panel title="Strategy scores" action={<small>{pair(symbol)}</small>}><div className="pad">
          {Object.entries(current?.scores||{}).map(([k,v])=><Meter name={k} value={v} total={100} key={k}/>)}
          {Object.entries(current?.fast?.scores||{}).map(([k,v])=><Meter name={k} value={v} total={100} key={k}/>)}
          <p>{current?.decision||current?.reason||'Waiting for market signals.'}</p>
        </div></Panel>
      </div>
    </>}
    {page==='Watchlist'&&<Watch s={s} act={act} view={view}/>}
    {page==='Activity'&&<ActivityLog s={s}/>}
    {page==='Research'&&<Research s={s} act={act}/>}
    {page==='Settings'&&<Settings s={s} act={act}/>}
    </div>
    </main>
  </>
}

async function request(path:string,data?:Record<string,unknown>){
  const res=await fetch('/api/'+path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json','X-Vector':'1'},body:data&&JSON.stringify(data),cache:'no-store',signal:AbortSignal.timeout(data?30000:6500)})
  if(res.status===401)throw new Error(path==='login'?'Login failed':'Unauthorized')
  const body=await res.json()
  if(!res.ok)throw new Error(typeof body.detail==='string'?body.detail:'Request rejected')
  return body
}
function App(){
  const [state,update]=useState<State>()
  const [locked,lock]=useState(false)
  const [offline,disconnect]=useState(false)
  const [note,notify]=useState('')
  const seq=useRef(0)
  const pending=useRef(new Set<string>())
  async function load(){
    const id=++seq.current
    try{
      const next=await request('state')
      if(id===seq.current){update(next);lock(false);disconnect(false)}
    }catch(err){
      if(id!==seq.current)return
      if((err as Error).message==='Unauthorized'){lock(true);update(undefined)}else disconnect(true)
    }
  }
  useEffect(()=>{
    if(locked)return
    let active=true,timer:number
    async function poll(){await load();if(active)timer=window.setTimeout(poll,3000)}
    poll()
    return ()=>{active=false;clearTimeout(timer)}
  },[locked])
  useEffect(()=>{if(!note)return;const timer=setTimeout(()=>notify(''),6000);return ()=>clearTimeout(timer)},[note])
  const act:Action=async(path,data={},message)=>{
    if(pending.current.has(path))return false
    pending.current.add(path)
    try{
      await request(path,data)
      if(message)notify(message)
      await load()
      return true
    }catch(err){
      notify((err as Error).message)
      await load()
      return false
    }finally{pending.current.delete(path)}
  }
  function login(e:FormEvent<HTMLFormElement>){e.preventDefault();act('login',{password:new FormData(e.currentTarget).get('password')})}
  return <>
    {state?<Terminal s={state} act={act} offline={offline}/>:
      <div className="center"><section className="pad stack">
        <Logo/>
        {locked?<form className="stack" onSubmit={login}>
          <h2>Unlock local dashboard</h2>
          <p>Enter the password printed in the Vector console when you started the local engine.</p>
          <input name="password" aria-label="Password" autoComplete="current-password" placeholder="Password" type="password" required/>
          <button className="primary">Sign in</button>
        </form>:<p>{offline?'Waiting for the local service…':'Connecting to the local engine…'}</p>}
      </section></div>}
    {note&&<div className="toast row" role="alert">{note}<button className="ghost" aria-label="Dismiss" onClick={()=>notify('')}><X/></button></div>}
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)

