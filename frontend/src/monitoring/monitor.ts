export type Row=Record<string,any>
export type Metric='mention'|'citation'|'first'|'rank'
export const metrics:Record<Metric,string>={mention:'品牌提及率',citation:'官网引用率',first:'首位推荐率',rank:'平均推荐排名'}
export const keys=Object.keys(metrics) as Metric[]
export const states:Record<string,string>={queued:'排队中',running:'执行中',aggregating:'汇总中',succeeded:'已完成',success:'成功',partial:'部分成功',failed:'失败',cancelled:'已取消',cancelling:'取消中',uncertain:'待核实',ready:'待执行',leased:'处理中'}
export function date(v:string){return v?new Date(v+'Z').toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'—'}
export function value(m:Row,k:Metric){const n=m.metrics[k].value;return n==null?'—':n+(k==='rank'?' 名':'%')}
export function aliases(text:string){return text.split(/[,，]/).map(x=>x.trim()).filter(Boolean)}
export async function api(path:string,body?:Row,method=body?'POST':'GET',key?:string){
  const headers=new Headers({'Content-Type':'application/json'})
  if(key)headers.set('Idempotency-Key',key)
  const res=await fetch('/api/v1'+(/^\/(keywords|diagnosis)\//.test(path)?'':'/monitoring')+path,{method,headers,body:body?JSON.stringify(body):undefined})
  if(!res.headers.get('content-type')?.includes('json'))throw Error('无法连接监测服务')
  const data=await res.json()
  if(!res.ok)throw Error(data.detail||data.message||'请求失败')
  return data
}
