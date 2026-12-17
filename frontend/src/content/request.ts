export async function request<T>(path:string,data?:object,key?:string):Promise<T>{
 const response=await fetch('/api/content/'+path,data?{
  method:'POST',body:JSON.stringify(data),
  headers:{'Content-Type':'application/json','Idempotency-Key':key||crypto.randomUUID()}
 }:{})
 const value=await response.json().catch(()=>null)
 if(!response.ok||!value)throw Error(value?.message||value?.detail||'内容服务暂不可用')
 return value
}
