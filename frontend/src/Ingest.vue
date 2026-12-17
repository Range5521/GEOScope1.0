<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {Layers,RefreshCw,Play} from 'lucide-vue-next'
import {type Row,states,date} from './monitoring/monitor'
import Extract from './Extract.vue'
const props=defineProps<{sid:number,ids:number[],docs:Row[],run?:number,request:(path:string,method?:string,body?:string)=>Promise<any>}>()
const auto=ref(false),cap=ref(3),budget=ref(3600),verify=ref(true)
const emit=defineEmits<{clear:[]}>()
const base='/spaces/'+props.sid+'/runs'
const limit=ref(5),busy=ref(false),error=ref(''),preview=ref<Row>(),current=ref<Row>()
const history=ref<Row[]>([]),chunks=ref<Row[]>([]),more=ref(false)
const labels:Row={...states,partial:'部分完成',skipped:'已跳过',running:'处理中'}
const live=computed(()=>['queued','running','cancelling'].includes(current.value?.status))
const title=(id:number)=>current.value?.snapshot.documents.find((d:Row)=>d.id===id)?.title
const total=computed(()=>current.value?.nodes.filter((v:Row)=>v.stage==='B').reduce((s:number,v:Row)=>s+(v.result.count||0),0))
let timer:number
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function page(){
 const result=await props.request('/runs/'+current.value!.id+'/chunks?after='+(chunks.value.at(-1)?.id||0))
 chunks.value.push(...result.rows);more.value=result.more
}
async function open(id:number){
 const row=await props.request('/runs/'+id)
 current.value=row
 const entry=history.value.find(v=>v.id===id)
 if(entry)entry.status=row.status
 chunks.value=[];more.value=false
 if(!live.value&&total.value)await page()
}
async function load(){
 history.value=await props.request(base)
 if(history.value.length)await open(props.run||history.value[0].id)
}
async function plan(){
 preview.value=await props.request(base+'/preview','POST',JSON.stringify({document_ids:props.ids,page_limit:limit.value,automation:auto.value?{max_chunks:cap.value,max_tokens:budget.value,verify:verify.value}:undefined}))
}
async function start(){
 const plan=preview.value!
 await props.request(base,'POST',JSON.stringify({document_ids:plan.documents.map((d:Row)=>d.id),page_limit:plan.page_limit,automation:plan.automation,preview_hash:plan.preview_hash}))
 preview.value=undefined;emit('clear');await load()
}
async function control(action:string){
 const id=current.value!.id
 await props.request('/runs/'+id+'/'+action,'POST','{}')
 await open(id)
}
onMounted(()=>{
 act(load)
 timer=window.setInterval(()=>{if(live.value&&!busy.value)act(()=>open(current.value!.id))},3000)
})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="ingest">
<div class="line"><b><Layers/> 采集与清洗</b><button class="link" @click="act(load)" :disabled="busy"><RefreshCw/>刷新</button></div>
<p v-if="error" role="alert">{{error}}</p>
<template v-if="!run">
<div class="line" v-if="!preview">
<label><input type="checkbox" v-model="auto"/>一键自动构建</label>
<template v-if="auto"><label>最多文本块<input type="number" min="1" max="10" v-model="cap"/></label>
<label>正文 Tokens 上限<input type="number" min="200" max="12000" v-model="budget" style="width:92px"/></label>
<label><input type="checkbox" v-model="verify"/>DeepSeek 语义核验</label></template>
</div>
<div v-if="!preview" class="line">
<span>已选 {{ids.length}} 份</span>
<label>每个官网最多<input type="number" v-model="limit" min="1" max="20"/>页</label>
<button class="go" :disabled="busy||!ids.length||ids.length>30||!Number.isInteger(limit)||limit<1||limit>20||history.some(r=>['queued','running','cancelling'].includes(r.status))" @click="act(plan)">{{auto?'预览自动构建':'预览任务'}}</button>
</div>
<div v-else class="plan"><b>确认处理这 {{preview.documents.length}} 份资料</b>
<p v-for="d in preview.documents">{{d.title}} · v{{d.version}} {{d.locator}}</p>
<template v-if="preview.automation"><p>最多采集 {{preview.pages}} 页，按顺序跳过重复及标记风险的块。向 DeepSeek 发送最多 {{preview.automation.max_chunks}} 块（正文估算不超过 {{preview.automation.max_tokens}} Tokens），含实体复核共最多 {{preview.automation.max_chunks+(preview.automation.verify?2:1)}} 次 DeepSeek 请求。提示词、输出及向量另计。</p>
<p>合格知识自动入库，千问仅接收允许向量化资料的已批准引文。关闭页面仍继续，未选中的块可手动补抽。</p>
<p v-for="d in preview.documents">{{d.title}} · {{docs.find(x=>x.id===d.id)?.allow_embedding?'允许向量化':'不发送千问'}}</p></template>
<p v-else>最多采集 {{preview.pages}} 个网页。文件在本机解析，不调用模型。请确认有权访问所选页面。</p>
<div class="line"><button :disabled="busy" @click="preview=undefined">返回修改</button><button class="go" :disabled="busy" @click="act(start)"><Play/>{{preview.automation?'确认并自动构建':'开始处理'}}</button></div></div></template>
<template v-if="current">
<p v-if="current.snapshot.automation&&!live">自动构建 · {{current.snapshot.selected?.length?'已选 '+current.snapshot.selected.length+' 块 · '+current.snapshot.input_tokens+' Tokens':'未选中可用块，请检查风险标记或预算，手动抽取'}} {{current.snapshot.automation_error}}</p>
<div class="line"><select aria-label="采集历史" :value="current.id" :disabled="busy||!!run" @change="act(()=>open(Number(($event.target as HTMLSelectElement).value)))">
<option v-for="h in history" :value="h.id">#{{h.id}} · {{date(h.created_at)}} · {{labels[h.status]}}</option></select>
<button class="link" v-if="live&&current.status!=='cancelling'" @click="act(()=>control('cancel'))">取消任务</button>
<button class="link" v-if="!live&&current.nodes.some((n:Row)=>['failed','cancelled'].includes(n.status))" @click="act(()=>control('retry'))">重试未完成项</button></div>
<p v-if="live">后台处理中，关闭页面后可在采集历史中查看结果。</p>
<details :open="live||['partial','failed'].includes(current.status)"><summary>节点详情 · {{current.captures.length}} 份快照 · {{total}} 个文本块</summary>
<div v-for="node in current.nodes" class="unit"><b>{{node.stage==='A'?'A 采集':'B 清洗'}} · {{title(node.document_id)}}</b>　{{labels[node.status]}}
<p v-if="node.result.error" role="alert">{{node.result.error}}</p>
<p v-for="w in node.result.warnings">{{w}}</p>
<p v-if="node.result.tokens">{{node.result.characters}} 字符 · {{node.result.tokens}} Tokens · 去重 {{node.result.duplicates}} 次</p></div>
</details>
<details v-if="chunks.length" class="resultsPanel"><summary>查看清洗结果与来源（{{total}}）</summary>
<div class="unit" v-for="v in chunks" :key="v.id"><b>{{title(v.document_id)}} · 块 {{v.seq}} · {{v.tokens}} Tokens</b>
<p>{{v.section}} {{v.locator}} {{v.flags.join(' · ')}}</p>
<pre>{{v.body}}</pre>
<details><summary>原文位置</summary>
<p v-for="l in v.locations">{{l.label}} · 清洗块字符 {{l.start}}–{{l.end}}</p>
<a v-if="!v.locator" :href="'/api/v1/knowledge/documents/'+v.document_id+'/original'">下载原件</a>
</details></div>
<button v-if="more" :disabled="busy" class="link" @click="act(page)">加载更多</button>
</details>
<Extract v-if="chunks.length&&['succeeded','partial'].includes(current.status)" :key="current.id" :run="current.id" :chunks="chunks" :request="request"/>
</template></div></template>
<style scoped>
.ingest{padding:12px 22px 18px;background:#f7faff;border-bottom:1px solid var(--line);font-size:13px}
.line,.line b,label{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.line{justify-content:space-between;margin:10px 0}
label{margin:0;font-weight:400}
input{width:66px;height:32px}
input[type=checkbox]{width:16px;height:16px;appearance:auto;accent-color:var(--blue)}select{appearance:auto;max-width:min(310px,100%);height:34px}
.go{color:white;background:var(--blue);border-radius:7px;padding:9px 14px}
button:disabled{opacity:.55;cursor:default}
summary{cursor:pointer;color:#2654bd;padding:6px 0}
.unit,.plan{padding:12px;background:white;border:1px solid var(--line);border-radius:8px;margin:8px 0}
.resultsPanel{max-height:540px;overflow:auto}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.8}
[role=alert]{color:#ab3e24}
</style>
