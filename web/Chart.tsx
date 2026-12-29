import {useState, useRef, useEffect} from 'react'
import {Activity, ChartCandlestick, ChartNoAxesCombined, ChevronDown} from 'lucide-react'
import {BTC,fmt,change,price,pair,date,type State} from './model'

export function Chart({s,symbol,select}: {s:State; symbol:string;select:(v:string)=>void}){
  const [mode,setMode]=useState(false)
  const [period,setPeriod]=useState('1D')
  const [seconds,choose]=useState(0)
  const [width,resize]=useState(660)
  const [index,hover]=useState<number>()
  const box=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const o=new ResizeObserver(([entry])=>resize(entry.contentRect.width))
    o.observe(box.current!)
    return ()=>o.disconnect()
  },[])
  const market=s.markets[symbol]
  const frame=market?.fast&&seconds?seconds:s.interval??900
  const hour=3600/frame
  const closed=(seconds&&market?.fast?market.fast.frames[String(seconds)]:market?.candles)||[]
  const source=frame===300&&market?.live?[...closed,market.live]:closed
  const times=new Map([['6H',6*hour],['12H',12*hour],['1D',24*hour],['3D',72*hour],['7D',168*hour]])
  const data=seconds?source.slice(-120):source.slice(-times.get(period)!)
  const n=data.length
  const selected=index==null?undefined:data[index]
  const last=data.at(-1)?.[4]??0
  const delta=n?(last/data[0][1]-1)*100:NaN
  const buys=s.orders?.[symbol]||[]
  const levels=buys.map(o=>o.price)
  const high=Math.max(...levels,...data.map(c=>c[2])),low=Math.min(...levels,...data.map(c=>c[3]))
  const range=(high-low)||1
  const volume=Math.max(1e-12,...data.map(c=>c[5]))
  const end=Math.max(width-(width<480?78:100),130)
  const first=data[0]?.[0]??0
  const step=end/(1+((data.at(-1)?.[0]??first)-first)/frame)
  const x=(i:number)=>(((data[i]?.[0]??first)-first)/frame+0.5)*step,y=(p:number)=>12+171*(high-p)/range
  const path=data.map((c,i)=>(i&&c[0]-data[i-1][0]===frame?'L':'M')+x(i)+','+y(c[4])).join('')
  const count=width<450?3:5
  const periods=[...times.entries()].filter(([_,size])=>size<=24*hour||size<=(market?.candles?.length||0))
  const digits=range>20?2:Math.min(10,Math.max(2,Math.ceil(-Math.log10(range))+2))
  const compact=(p:number)=>p<0.00001?p.toExponential(2):fmt(p,digits)
  return <section className="chart">
    <div className="row spread">
      <label className="choose row"><span className={'coin '+(symbol===BTC?'btc':'')}>{symbol===BTC?'₿':symbol[0]}</span>
        {pair(symbol)}
        <ChevronDown size={15}/>
        <select aria-label="Chart market" value={symbol} onChange={e=>select(e.target.value)}>{[...new Set([BTC,...s.watch,symbol])].map(k=><option key={k} value={k}>{pair(k)}</option>)}</select>
      </label>
      <div className="row tabs small">{!seconds&&periods.map(([t])=><button key={t} aria-pressed={period===t} onClick={()=>setPeriod(t)}>{t}</button>)}
        <button aria-label={mode?'Use line chart':'Use candlestick chart'} title={mode?'Line':'Candlesticks'} onClick={()=>setMode(!mode)}>{mode?<ChartNoAxesCombined/>:<ChartCandlestick/>}</button>
      </div>
    </div>
    {market?.fast&&<div className="row tabs small frames" aria-label="Candle interval">
      {['Base','5s','15s','30s','1m','5m','15m','1h'].map((t,i)=>{
        const sec=[0,5,15,30,60,300,900,3600][i]
        return <button key={t} aria-pressed={seconds===sec} onClick={()=>{choose(sec);hover(undefined)}}>{t}</button>
      })}
    </div>}
    <div className="row quote">
      <strong>{price(last||market?.price)}</strong>
      {n>1&&<span className={delta<0?'down':'up'}>{change(delta)}%</span>}
      <small>{frame<60?frame+'s':frame===3600?'1h':frame/60+'m'} {market?.fresh&&(frame>=300||market.fast?.connected)?(frame===300&&market.live?'live':'close'):'delayed'} · {n} bars</small>
    </div>
    <div className="plot" ref={box}>
      {n<2?<div className="empty"><Activity/><div>Waiting for {pair(symbol)} market data</div></div>:
      <svg width="100%" height="248" role="img" aria-label={pair(symbol)+' price and volume chart'} onPointerMove={e=>{
        const px=e.clientX-e.currentTarget.getBoundingClientRect().x
        const i=data.findIndex((_,j)=>Math.abs(x(j)-px)<=step/2)
        hover(i<0?undefined:i)
      }} onPointerLeave={()=>hover(undefined)}>
        <defs><linearGradient id="fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#40e5b0" stopOpacity=".3"/><stop offset="1" stopColor="#40e5b0" stopOpacity="0"/></linearGradient></defs>
        {[0,1,2,3,4].map(i=><g key={i}><path stroke="var(--line)" strokeDasharray="3 4" d={'M0,'+(12+171*i/4)+'H'+end}/>
          {Math.abs(y(last)-(12+171*i/4))>14&&<text x={width-2} y={16+171*i/4} textAnchor="end">{compact(high-range*i/4)}</text>}</g>)}
        {Array.from({length:count},(_,i)=>{
          const j=Math.round(i*(n-1)/(count-1)),dt=new Date(data[j][0]*1000)
          dt.setTime(1000*(first+(data[n-1][0]-first)*i/(count-1)))
          return <text key={i} x={i*end/(count-1)} y={244} textAnchor={i===0?'start':i===count-1?'end':'middle'}>{n>24*hour?dt.toLocaleDateString('en-US',{month:'short',day:'numeric'}):dt.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:frame<60?'2-digit':undefined})}</text>
        })}
        {!mode&&<>{!path.includes('M',1)&&<path d={path+' L'+x(n-1)+',220 L'+x(0)+',220 Z'} fill="url(#fill)"/>}<path fill="none" stroke="var(--mint)" strokeLinejoin="round" strokeWidth="2" d={path}/></>}
        {data.map((c,i)=>{
          const color=c[1]>c[4]?'var(--red)':'var(--mint)',w=Math.max(.6,step*.68)
          return <g key={i} fill={color}>
            {!mode&&seconds>0&&<circle cx={x(i)} cy={y(c[4])} r="2"/>}
            <rect x={x(i)-w/2} width={w} height={Math.max(1,c[5]/volume*32)} opacity=".34" y={220-Math.max(1,c[5]/volume*32)}/>
            {mode&&<><path d={'M'+x(i)+','+y(c[2])+'V'+y(c[3])} stroke={color}/>
            <rect x={x(i)-w/2} width={w} y={y(Math.max(c[1],c[4]))} height={Math.max(1,Math.abs(y(c[1])-y(c[4])))}/></>}
          </g>
        })}
        {buys.map((o,i)=><g key={o.id}>
          <title>{'Limit '+price(o.price)+' × '+o.qty}</title>
          <path stroke="#f7b858" strokeDasharray="6 4" d={'M0,'+y(o.price)+'H'+end}/>
          <rect x={i*end/4} y={y(o.price)-8} width={38} height="16" rx="3" fill="#382b16"/>
          <text x={i*end/4+4} y={y(o.price)+4} style={{fill:'#ffce77'}}>B{i+1}</text>
        </g>)}
        <path d={'M0,'+y(last)+'H'+end} stroke="var(--mint)" opacity=".5" strokeDasharray="4 5"/>
        <circle cx={x(n-1)} cy={y(last)} r="3" fill="var(--mint)"/>
        <rect x={end+3} y={y(last)-10} width={width-end-3} height={20} fill="var(--mint)" rx={4}/>
        <text x={(end+width+3)/2} y={y(last)+4} textAnchor="middle" style={{fill:'#041b15',fontWeight:600}}>{compact(last)}</text>
        {selected&&<g><path d={'M'+x(index!)+',0V222'} stroke="white" opacity=".6" strokeDasharray="3 3"/><circle cx={x(index!)} cy={y(selected[4])} r={4} fill="white"/></g>}
      </svg>}
      {selected&&<div className="tooltip" style={index!<n/2?{right:0}:{left:0}}>{date(selected[0])}<br/>O {price(selected[1])} · H {price(selected[2])}<br/>L {price(selected[3])} · C {price(selected[4])}<br/>Vol {fmt(selected[5],4)}</div>}
    </div>
    {frame<300&&<small>Closed trades only · gaps indicate no recorded trades · {n?'last close '+date(data[n-1][0]+frame):'collecting trades'}</small>}
    {!!buys.length&&<div className="levelkey">{buys.map((o,i)=><span key={o.id}>B{i+1} · {price(o.price)} × {o.qty}</span>)}</div>}
  </section>
}
