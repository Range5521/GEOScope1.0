<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {GitMerge} from 'lucide-vue-next'
import Publication from './Publication.vue'
import {date,states,type Row} from './monitoring/monitor'
const props=defineProps<{run:number,chunks:Row[],request:(path:string,method?:string,body?:string)=>Promise<any>}>()
const base='/runs/'+props.run+'/extractions'
const history=ref<Row[]>([]),job=ref<Row>(),busy=ref(false),error=ref(''),confirming=ref(false)
const verify=ref(false)
const ids=ref<number[]>([]),semantic=ref(false),filter=ref('all')
const selected=computed(()=>props.chunks.filter(c=>ids.value.includes(c.id)))
const canEmbed=computed(()=>selected.value.length>0&&selected.value.every(c=>c.allow_embedding))
const labels:Row={...states,succeeded:'完成',new:'新增',merge:'建议合并',review:'待核对',conflict:'冲突',unknown:'待匹配',uncertain:'中断待确认'}
const types:Row={entity:'实体',fact:'属性',relation:'关系'}
const opinions:Row={same:'可能相同',different:'可能不同',unclear:'无法确定'}
const running=computed(()=>['queued','running','cancelling'].includes(job.value?.status))
const items=computed<Row[]>(()=>job.value?.items.filter((i:Row)=>filter.value==='all'||i.kind===filter.value||i.resolution?.status===filter.value)||[])
const tokenCount=computed(()=>selected.value.reduce((sum,c)=>sum+c.tokens,0))
let timer:number
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function open(id:number){
 job.value=await props.request('/extractions/'+id)
 const h=history.value.find(v=>v.id===id)
 if(h)h.status=job.value!.status
}
async function load(){
 history.value=await props.request(base)
 if(history.value.length)await open(history.value[0].id)
}
async function start(){
 const r=await props.request(base,'POST',JSON.stringify({chunk_ids:ids.value,semantic:semantic.value&&canEmbed.value,verify:verify.value,confirm:true}))
 ids.value=[];semantic.value=false;confirming.value=false;filter.value='all'
 await load()
 if(job.value?.id!==r.id)await open(r.id)
}
async function control(action:string){
 const rec=job.value!
 if(action==='retry'&&!confirm('已完成的文本块会复用。未完成请求和向量匹配可能重复计费，确认重试？'))return
 await props.request('/extractions/'+rec.id+'/'+action,'POST',JSON.stringify(rec.snapshot.input))
 await open(rec.id)
}
function name(row:Row,k:string){
 return job.value!.items.find((v:Row)=>v.kind==='entity'&&v.chunk_id===row.chunk_id&&v.payload.id===k)?.payload.name||k
}
function locations(row:Row){
 return job.value!.sources[row.chunk_id].locations.filter((v:Row)=>v.start<row.payload.end&&v.end>row.payload.start).map((v:Row)=>v.label).join('、')
}
onMounted(()=>{
 act(load)
 timer=window.setInterval(()=>{if(running.value&&!busy.value)act(()=>open(job.value!.id))},3500)
})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="extract">
<div class="row"><b><GitMerge/> 实体识别与融合</b><button class="link" :disabled="busy" @click="act(load)">刷新</button></div>
<p role="alert" v-if="error">{{error}}</p>
<details :open="!history.length||confirming">
<summary>选择抽取范围 · 已选 {{ids.length}} / 10 块</summary>
<p>仅列出已加载的清洗块。如需更多，请在清洗结果底部加载。未授权 DeepSeek 的资料需另存授权版本并重新清洗。</p>
<fieldset :disabled="busy||confirming">
<div class="scroll"><label v-for="c in chunks" :key="c.id" :class="{off:!c.allow_llm}">
<input type="checkbox" v-model="ids" :value="c.id" :disabled="!c.allow_llm||ids.length>=10&&!ids.includes(c.id)" @change="semantic=false"/>
<span>#{{c.id}} · {{c.allow_llm?c.tokens+' Tokens':'未授权'}} · {{c.body.slice(0,58)}}{{c.body.length>58?'…':''}}<em v-if="c.flags.length"> {{c.flags.join('、')}}</em></span></label></div>
<label><input v-model="semantic" type="checkbox" :disabled="!canEmbed"/>启用千问向量与 Milvus 语义匹配</label>
<label><input type="checkbox" v-model="verify"/>DeepSeek 核验同义谓词（最多追加 1 次请求）</label>
<small v-if="!canEmbed">需选中已同时授权两项服务的文本块</small>
</fieldset>
<div v-if="confirming" class="confirm">
<p>将向 DeepSeek 发送 {{ids.length}} 个文本块（正文约 {{tokenCount}} Tokens），用于实体抽取和歧义复核。{{semantic?'千问将接收候选实体的名称、类型、别名及编号。':'未启用向量匹配。'}}{{verify?"将追加核验最多 12 条歧义引文。":""}}按实际用量计费，结果保留为未发布候选。</p>
<p v-for="v in selected">#{{v.id}} · {{v.body.slice(0,90)}} {{v.flags.join('、')}}</p>
<div class="row"><button :disabled="busy" @click="confirming=false">修改范围</button><button class="go" :disabled="busy" @click="act(start)">确认并开始抽取</button></div>
</div>
<div class="row" v-else><span>本次仅匹配所选文本块</span><button class="go" :disabled="!ids.length||busy||history.some(v=>['running','queued','cancelling'].includes(v.status))" @click="confirming=true">预览抽取</button></div>
</details>
<template v-if="job">
<div class="row"><select aria-label="抽取历史" :value="job.id" :disabled="busy" @change="act(()=>open(Number(($event.target as HTMLSelectElement).value)))"><option v-for="h in history" :value="h.id">#{{h.id}} · {{date(h.created_at)}} · {{labels[h.status]}}</option></select>
<button v-if="running&&job.status!=='cancelling'" class="link" @click="act(()=>control('cancel'))">取消抽取</button>
<button v-if="['failed','cancelled','uncertain'].includes(job.status)" class="link" @click="act(()=>control('retry'))">重试未完成项</button></div>
<p>C 识别 {{job.usage_data.done.length}} / {{job.snapshot.input.chunk_ids.length}} 块 · D 融合 {{job.stage==='D'?labels[job.status]:'等待中'}}</p>
<p>DeepSeek {{job.usage_data.deepseek}} Tokens · 千问 {{job.usage_data.qwen}} Tokens · 向量召回 {{job.usage_data.vector_hits||0}} 对</p>
<p v-if="job.error" role="alert">{{job.error}} · 请检查模型配置、Milvus 连接和资料格式。</p>
<details v-if="job.usage_data.rejected.length"><summary>已拦截 {{job.usage_data.rejected.length}} 条无效结果</summary><p v-for="v in job.usage_data.rejected">#{{v.chunk_id}} · {{v.reason}}</p></details>
<div class="row"><b>候选知识 · {{job.items.length}}</b>
<select aria-label="筛选候选" v-model="filter"><option value="all">全部</option><option v-for="(v,k) in types" :value="k">{{v}}</option><option v-for="(n,k) in job.usage_data.counts" :value="k">{{labels[k]}} ({{n}})</option></select></div>
<div class="list"><div v-for="v in items" class="item" :key="v.id">
<div class="row"><small>#{{v.id}} · {{types[v.kind]}}</small><strong :class="v.resolution?.status">{{labels[v.resolution?.status||'unknown']}}</strong></div>
<b v-if="v.kind==='entity'">{{v.payload.name}} · {{v.payload.type}}</b>
<b v-else>{{name(v,v.payload.subject)}} · {{v.payload.predicate}} · {{v.kind==='relation'?name(v,v.payload.object):v.payload.value+v.payload.unit}}</b>
<p>{{v.payload.identifier}} {{v.payload.aliases?.join('、')}} {{v.payload.scope}} {{v.payload.period}}</p>
<p v-if="v.resolution?.fusion">融合组 #{{v.resolution.fusion.members.join('、#')}} · {{v.resolution.fusion.aliases.join('、')}} {{v.resolution.fusion.identifiers.join('、')}}</p>
<p v-if="v.payload.original_type">模型原分类 {{v.payload.original_type}}，按版本名称归一</p>
<p v-if="v.resolution">{{v.resolution.reason}} {{v.resolution.matched?'· 匹配 #'+v.resolution.matched:''}} {{v.resolution.target&&v.resolution.target!==v.id?'· 目标 #'+v.resolution.target:''}} {{v.resolution.related?'· 关联 #'+v.resolution.related.join('、#'):''}} {{v.resolution.score!=null?'· 匹配度 '+Math.round(v.resolution.score*100)+'%':''}}</p>
<p v-if="v.resolution?.opinion">模型复核 · {{opinions[v.resolution.opinion.match]}} · {{v.resolution.opinion.reason}}</p>
<p v-if="v.resolution?.verification">语义核验 · {{v.resolution.verification.equivalent?'一致':'保留疑问'}} · {{v.resolution.verification.reason}}</p>
<details><summary>证据 · {{job.sources[v.chunk_id].title}} v{{job.sources[v.chunk_id].version}} · 块 #{{v.chunk_id}}</summary>
<p>{{job.sources[v.chunk_id].locator}} {{locations(v)}}</p>
<div class="quote">{{job.sources[v.chunk_id].body.slice(0,v.payload.start)}}<mark>{{v.payload.quote}}</mark>{{job.sources[v.chunk_id].body.slice(v.payload.end)}}</div>
</details></div></div>
<Publication v-if="job.status==='succeeded'&&job.items.length" :key="job.id" :job="job" :request="request"/>
</template>
</div>
</template>
<style scoped>
.extract{margin-top:12px;padding-top:8px;border-top:1px solid #dbe2ed}
.row,label,.row b{display:flex;align-items:center;gap:8px}
.row{justify-content:space-between;flex-wrap:wrap;margin:10px 0}
label{justify-content:flex-start;margin:0;font-weight:400;padding:8px 3px;cursor:pointer}
label:hover{background:#eef3ff}
input{appearance:auto;width:16px;height:16px;flex:none;accent-color:var(--blue)}
.scroll,.list{max-height:290px;overflow:auto}
.list{max-height:540px}
.off,small{color:var(--muted)}
summary{cursor:pointer;color:#2158c9;padding:6px 0}
select{max-width:100%;width:auto;appearance:auto;height:34px}
.go{color:white;background:var(--blue);padding:9px 14px;border-radius:7px}
button:disabled{opacity:.5;cursor:default}
.confirm,.item{padding:12px;background:white;border:1px solid var(--line);border-radius:9px;margin:8px 0}
strong{color:#097561}
.conflict,[role=alert]{color:#b63519}
.review,em{color:#a36310}
.quote{white-space:pre-wrap;line-height:1.75}
</style>
