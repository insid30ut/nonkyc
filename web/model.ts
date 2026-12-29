export type Market = {
  fast?:{frames:Record<string,number[][]>;last:number;connected:boolean;depth:number|null;flow:number|null;volume:number|null;reason:string;signal:string;score:number;scores:Record<string,number>};
  live?:number[]|null;intrabar?:boolean;updated?:number;decision?:string;
  price:number;change:number;fresh:boolean;reason:string;strategy:string;score:number;
  scores:Record<string,number>;candles:number[][];
}
export type Channel = 'windows'|'discord'|'email'
export type State = {
  profile?:string;autoGrid?:boolean;grids?:string[];slots?:number;reserved?:number;
  orders?:Record<string,{id:string;symbol:string;strategy:string;price:number;qty:number;cost:number;expires:number;stop:number}[]>;
  interval?:number;
  running:boolean;emergency:boolean;cooldown:number;budget:number;cash:number;equity:number;
  reserve:number;reinvest:number;daily:number;hours:number;completed:number;backtested:boolean;
  protected:boolean;early:boolean;watch:string[];markets:Record<string,Market>;
  positions:{symbol:string;qty:number;entry:number;stop:number;target:number;strategy:string;basis:number}[];
  dayBudget?:number;costBase:number;pending:Record<string,{qty:number;strategy:string}>;
  events:{time:number;message:string}[];
  trades:{time:number;symbol:string;side:string;price:number;qty:number;fee:number;pnl:number;strategy:string}[];
  alerts:Record<Channel,boolean>;fee:number;
  report:null|{symbol:string;status:string;results:{name:string;trades:number;pnl:number;drawdown:number;winrate:number}[];hold:number};
}
export type Action = (path:string,data?:Record<string,unknown>,message?:string)=>Promise<boolean>
export const fmt=(n:number,d=2)=>Number.isFinite(n)?n.toLocaleString('en-US',{maximumFractionDigits:d,minimumFractionDigits:d}):'—'
export const price=(n:number)=>n>0?fmt(n,n>=100?2:Math.max(2,Math.min(14,4-Math.floor(Math.log10(n))))):'—'
export const change=(n:number)=>(n>0?'+':'')+fmt(n)
export const pair=(sym:string)=>sym.replace('_','/')
export const date=(time:number)=>new Date(time*1000).toLocaleString('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit'})
export const BTC='BTC_USDT'
