export interface Platform {id:string;label:string;models:{id:string;label:string;region:string;search_mode:string}[]}
export interface Answer {model_id:string;text:string;search_status:string;finish:string;source_status:string;sources:{id:string;url:string;title:string;cited:boolean;start?:number;end?:number;marker?:string}[]}
export interface Report {knowledge?:{version_id:number;text:string;comparison:string;source:string}[];knowledge_unavailable?:boolean;prompted:boolean;mention:string;citation:string;observations:string[];hypotheses:string[];actions:string[];evidence:{quote?:string;paragraph?:number;source_id?:string}[]}
export async function detect(payload:object,key:string,signal:AbortSignal,receive:(event:string,data:any)=>void){
  const headers=new Headers({'Content-Type':'application/json'})
  if(key) headers.set('Authorization','Bearer '+key)
  const res=await fetch('/api/v1/detections',{method:'POST',headers,body:JSON.stringify(payload),signal})
  if(!res.ok)throw Error((await res.json()).message)
  const reader=res.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer=''
  while(true){
    const {done,value}=await reader.read()
    if(done)throw Error('连接中断，检测未完成')
    buffer+=value
    const packets=buffer.split(/\r?\n\r?\n/)
    buffer=packets.pop()!
    for(const packet of packets){
      const line=packet.split('\n').find(s=>s.startsWith('data:'))
      if(!line)continue
      const data=JSON.parse(line.slice(5))
      if(data.event==='done')return
      receive(data.event,data)
    }
  }
}
