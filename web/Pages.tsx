import {useState,type ReactNode,type FormEvent} from 'react'
import {Check, LockKeyhole, Clock3, Plus, Trash2, ClipboardList, Bell, ArrowUpRight, Radio, Download} from 'lucide-react'
import {BTC,price,pair,fmt,date,change,type State,type Action,type Channel} from './model'

type Props={s:State;act:Action}
export function Panel({title,action,children}:{title:ReactNode;action?:ReactNode;children:ReactNode}){
  return <section><div className="row spread heading"><h2>{title}</h2>{action}</div>{children}</section>
}
function Grid({labels,children,empty}:{labels:string;children:ReactNode[];empty:string}){
  return <div className="scroller"><table><thead><tr>{labels.split('|').map(v=><th key={v}>{v}</th>)}</tr></thead>
    <tbody>{children}</tbody></table>
    {!children.length&&<div className="empty"><ClipboardList/>{empty}</div>}</div>
}
export function Meter({name,value,total,suffix='',warn=false}:{name:string;value:number;total:number;suffix?:string;warn?:boolean}){
  return <div className="meter"><div className="row spread"><span>{name}</span><b>{+value.toFixed(2)} <small>/ {+total.toFixed(2)}{suffix}</small></b></div>
    <div className={'bar '+(warn?'warn':'')}><div style={{width:Math.max(0,Math.min(100,value/total*100||0))+'%'}}/></div></div>
}
export function Positions({s}:{s:State}){
  return <Panel title={<>Open positions <span className="number">{s.positions.length}</span></>} action={<small>3 slots max</small>}>
    <Grid labels="Market|Strategy|Quantity|Entry|Mark|Stop|Target|Open P&L" empty="No open positions">{s.positions.map(p=>{
      const now=s.markets[p.symbol]?.price,pnl=(now-p.entry)*p.qty
      return <tr key={p.symbol}><td>{pair(p.symbol)} {!s.watch.includes(p.symbol)&&<small>Exit only</small>}</td><td>{p.strategy}</td><td>{p.qty}</td><td>{price(p.entry)}</td><td>{price(now)}</td><td>{price(p.stop)}</td><td>{price(p.target)}</td><td className={pnl<0?'negative':'positive'}>{now?change(pnl):'—'}</td></tr>
    })}</Grid></Panel>
}

export function Orders({s,act}:Props){
  if(!s.orders)return null
  const rows=Object.values(s.orders).flat()
  return <Panel title={<>Open paper orders <span className="number">{rows.length}</span></>} action={<small>{fmt(s.reserved??0)} USDT held for buys</small>}>
    <Grid labels="Market|Entry|Buy limit|From mid|Quantity|Cost incl. fee|Stop|Expires|Action" empty="No resting limit buys">{rows.map(o=>{
      const mid=s.markets[o.symbol]?.price
      return <tr key={o.id}><td>{pair(o.symbol)}</td><td>{o.strategy}</td><td className="positive">{price(o.price)}</td>
        <td>{mid&&s.markets[o.symbol].fresh?change((o.price/mid-1)*100)+'%':'—'}</td><td>{o.qty}</td><td>{fmt(o.cost,4)}</td>
        <td>{price(o.stop)}</td><td>{date(o.expires)}</td><td><button onClick={()=>confirm('Cancel all buys and turn off the grid for '+pair(o.symbol)+'?')&&act('cancel',{symbol:o.symbol},'Buys cancelled')}>Cancel pair</button></td></tr>
    })}</Grid>
  </Panel>
}

function Ticket({s,act,symbol}:{symbol:string}&Props){
  const grid=s.grids?.includes(symbol)
  const [amount,setAmount]=useState('2')
  const [limit,setLimit]=useState('')
  const open=s.orders?.[symbol]?.length||0
  const locked=!s.running||s.emergency||!!s.cooldown||!s.markets[symbol]?.fresh||s.positions.some(p=>p.symbol===symbol)
  const submit=(action:string)=>{
    const msg=action==='buy'?'Buy now up to '+amount+' USDT':action==='grid'?'Place an automatic ladder':'Set a limit of '+limit+' for up to '+amount+' USDT'
    if(confirm(msg+' on '+pair(symbol)+' in paper mode? This replaces any resting buys on this pair. Manual orders disable its grid.'))
      act(action,{symbol,amount:Number(amount),price:Number(limit)},'Paper request accepted')
  }
  return <div className="ticket">
    <small>{grid?'Automatic grid enabled':'Signal entries only unless a manual order is open'} · {open} resting</small>
    <div className="ticketline">
      <label>Max USDT<input type="number" min=".01" step="any" value={amount} onChange={e=>setAmount(e.target.value)}/></label>
      <button disabled={locked||!(+amount>0)} onClick={()=>submit('buy')}>Buy now</button>
      <label>Limit price<input type="number" min="0" step="any" placeholder="Below midpoint" value={limit} onChange={e=>setLimit(e.target.value)}/></label>
      <button disabled={locked||!(+limit>0&&+amount>0)} onClick={()=>submit('limit')}>Set limit buy</button>
      <button disabled={locked} onClick={()=>submit('grid')}>Auto-place buys</button>
      {(grid||open>0)&&<button onClick={()=>act('cancel',{symbol},'Grid disabled and paper buys cancelled')}>Cancel buys</button>}
    </div>
  </div>
}

export function Watch({s,act,view}:{view:(symbol:string)=>void}&Props){
  const [input,setInput]=useState('')
  const add=async(e:FormEvent)=>{
    e.preventDefault()
    let symbol=input.trim().toUpperCase().replace(/[/-]/,'_')
    if(!symbol.includes('_'))symbol+='_USDT'
    if(await act('add',{symbol},pair(symbol)+' added'))setInput('')
  }
  return <>
    <Panel title="Approved pairs">
      <form onSubmit={add} className="pad row add"><input placeholder="BTC_USDT" aria-label="Trading pair" required maxLength={40} value={input} onChange={e=>setInput(e.target.value)}/><button className="primary"><Plus/> Add pair</button></form>
      <p className="pad">{!s.orders?'Restart Vector for order controls.':s.autoGrid?'New pairs queue automatic paper buys below the midpoint when running. Each pair uses one slot.':'New pairs wait for qualifying signals.'}</p>
      <Grid labels="Market|Price|Feed|Top strategy|Score|Action" empty="Add a USDT pair to start monitoring.">{s.watch.map(symbol=>{
        const m=s.markets[symbol]
        return <tr key={symbol}><td><button className="subtle" onClick={()=>view(symbol)}>{pair(symbol)}<ArrowUpRight/></button></td><td>{price(m?.price)}</td><td>{m?.fresh?'Current':'Waiting'}</td><td>{m?.strategy||'—'}</td><td>{fmt(m?.score,0)}</td><td><button aria-label={'Remove '+symbol} className="ghost negative" onClick={()=>confirm('Remove '+pair(symbol)+'? Existing holdings will move to exit only.')&&act('remove',{symbol},'Pair removed')}><Trash2/></button></td></tr>
      })}</Grid>
    </Panel>
    {s.watch.map(symbol=>{
      const m=s.markets[symbol]
      return <Panel key={symbol} title={pair(symbol)} action={<small>Signal quality</small>}><div className="pad">
        <div className="grid two">{Object.entries(m?.scores||{}).map(([k,v])=><Meter key={k} name={k} value={v} total={100}/>)}</div>
        <p>{m?.decision||m?.reason||'Waiting for signal data.'}</p>
        <small>Last book update · {m?.updated?date(m.updated):'Waiting'}</small>
        {s.orders&&<Ticket symbol={symbol} s={s} act={act}/>}</div></Panel>
    })}
    <Orders s={s} act={act}/>
  </>
}

function csv(s:State){
  const file=['Time (UTC),Pair,Side,Strategy,Price,Quantity,Fee,PnL',...s.trades.map(t=>[new Date(t.time*1000).toISOString(),t.symbol,t.side,t.strategy,t.price,t.qty,t.fee,t.pnl].map(v=>'"'+(typeof v==='string'&&/^[=+@-]/.test(v)?"'":"")+String(v).replaceAll('"','""')+'"').join(','))]
  const link=document.createElement('a')
  link.href=URL.createObjectURL(new Blob([file.join('\r\n')],{type:'text/csv'}))
  link.download='vector-recent-trades.csv';link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),5000)
}
export function ActivityLog({s}:{s:State}){
  return <>
    <Positions s={s}/>
    <Panel title="Recent trades" action={<button className="ghost" disabled={!s.trades.length} onClick={()=>csv(s)}><Download/> CSV</button>}>
      <Grid labels="Time|Pair|Side|Strategy|Price|Quantity|Fee|P&L" empty="No recent trades">{s.trades.map((t,i)=><tr key={i}><td>{date(t.time)}</td><td>{pair(t.symbol)}</td><td>{t.side}</td><td>{t.strategy}</td><td>{price(t.price)}</td><td>{t.qty}</td><td>{fmt(t.fee,6)}</td><td>{fmt(t.pnl,4)}</td></tr>)}</Grid>
    </Panel>
    <Events s={s}/>
  </>
}
export function Events({s}:{s:State}){
  return <Panel title="Event log" action={<Radio size={17}/>}>
    {s.events.length?s.events.map((e,i)=><div className="event" key={i}><small>{date(e.time)}</small><span>{e.message}</span></div>):<div className="empty"><Bell/>No events yet</div>}
  </Panel>
}
export function Research({s,act}:Props){
  const [symbol,choose]=useState(s.watch[0]||BTC)
  const r=s.report
  return <>
    <Panel title="Historical backtest" action={<small>{(s.interval??900)/60}m candles</small>}>
      <div className="pad">
        <div className="row add"><select aria-label="Backtest market" value={symbol} onChange={e=>choose(e.target.value)}>{[...new Set([BTC,...s.watch,symbol])].map(k=><option key={k} value={k}>{pair(k)}</option>)}</select>
        <button className="primary" disabled={r?.status?.toLowerCase()==='running'} onClick={()=>act('backtest',{symbol},'Backtest submitted')}>Run backtest</button></div>
        <p>Signal replay only. Excludes grids and manual orders. Includes estimated fees and 0.2% friction per side.</p>
        {r&&<div className="row spread"><b>{pair(r.symbol)} · {r.status}</b>{Number.isFinite(r.hold)&&<span>Hold {change(r.hold)}%</span>}</div>}
      </div>
      {!!r?.results?.length&&<Grid labels="Strategy|Trades|Net return|Drawdown|Win rate" empty="No results">{r.results.map(row=><tr key={row.name}><td>{row.name}</td><td>{row.trades}</td><td>{change(row.pnl)}%</td><td>{fmt(row.drawdown)}%</td><td>{fmt(row.winrate)}%</td></tr>)}</Grid>}
    </Panel>
    <Panel title="Live readiness" action={<span className="status"><LockKeyhole/>Live locked</span>}><div className="pad">
      <div className="grid two"><Meter name="Connected hours" value={s.hours} total={336}/><Meter name="Closed positions" value={s.completed} total={50}/></div>
      {[[s.backtested,'Historical backtest complete'],[s.protected,'Exchange-hosted stops verified'],[false,'Manual live activation']].map(([ok,name])=><p key={String(name)} className="row">{ok?<Check className="positive"/>:<Clock3/>}{name}</p>)}
      <p>Live orders remain disabled until exchange-hosted protection is verified. A waiver only skips the two paper targets and never starts live trading.</p>
      <div className="row">{([['time','336-hour',s.hours>=336,fmt(s.hours)+' of 336 hours'],['trades','50-position',s.completed>=50,s.completed+' of 50 closed positions']] as const).map(([key,name,met,progress])=>
        <button key={key} disabled={met||s.waived?.[key]} onClick={()=>confirm('Waive the '+name+' paper minimum? Progress is '+progress+'. This records your choice without enabling live trading.')&&act('override',{confirm:true,targets:[key]},'Waiver recorded')}>{met?name+' minimum met':s.waived?.[key]?name+' waiver recorded':'Waive '+name+' minimum'}</button>)}</div>
    </div></Panel>
  </>
}
export function Settings({s,act}:Props){
  const channels:Channel[]=['windows','discord','email']
  return <div className="grid two">
    <Panel title="Paper account">
      <form className="pad stack" key={[s.budget,s.reinvest,s.fee,s.profile,s.autoGrid].join(':')} onSubmit={e=>{
        e.preventDefault()
        const fd=new FormData(e.currentTarget)
        act('settings',{budget:Number(fd.get('budget')),reinvest:Number(fd.get('reinvest')),fee:Number(fd.get('fee')),profile:fd.get('profile'),autoGrid:fd.has('autoGrid')},'Settings saved')
      }}>
        <label>Trading budget (USDT)<input type="number" name="budget" required min="1" max="49.99" step=".01" readOnly={!!s.trades.length} defaultValue={s.budget}/></label>
        <label>Reinvestment (%)<input type="number" name="reinvest" min={0} max={100} step=".01" required defaultValue={s.reinvest}/></label>
        <label>Fee per fill (%)<input type="number" name="fee" min=".001" max={5} step="any" required defaultValue={s.fee}/></label>
        {s.profile&&<><label>Activity profile <select name="profile" defaultValue={s.profile}>
          <option value="Conservative">Conservative · 75 · 15m</option><option value="Balanced">Balanced · 65 · 5m</option><option value="Active">Active · 55 · 5m</option>
        </select></label><label className="row"><input type="checkbox" name="autoGrid" defaultChecked={s.autoGrid}/>Auto-place limit buys for newly added pairs</label></>}
        <p>Pause with no positions to change settings. Changes restart paper validation. Existing grids are managed on Watchlist.</p>
        <button className="primary">Save settings</button>
      </form>
    </Panel>
    <Panel title="Notifications">
      <form className="pad stack" key={JSON.stringify(s.alerts)} onSubmit={e=>{
        e.preventDefault()
        const fd=new FormData(e.currentTarget)
        act('alerts',Object.fromEntries(channels.map(c=>[c,fd.has(c)])),'Alert channels saved')
      }}>
        <label className="row"><input type="checkbox" checked disabled/>Dashboard</label>
        {channels.map(k=><label key={k} className="row"><input type="checkbox" name={k} defaultChecked={s.alerts[k]}/>{k[0].toUpperCase()+k.slice(1)}</label>)}
        <p>Configure Discord and email credentials using the setup instructions in README before enabling these channels.</p>
        <button>Save notifications</button>
      </form>
    </Panel>
  </div>
}
