<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted} from 'vue'
import {ListChecks} from 'lucide-vue-next'
import {date,type Row} from './monitoring/monitor'
const props=defineProps<{job:Row,focus?:number,request:(path:string,method?:string,body?:string)=>Promise<any>}>()
const emit=defineEmits<{submitted:[]}>()
const base='/extractions/'+props.job.id+'/publication'
const tasks=ref<Row[]>([]),events=ref<Row[]>([]),detail=ref<Row>(),busy=ref(false),error=ref(''),filter=ref('')
const action=ref('accept'),reason=ref(''),patch=ref<Row>({}),target=ref<number>()
const stages:Row={queued:'排队中',checking:'重验中',resuming:'恢复中',waiting_review:'待核验',published:'已入库',failed:'失败',rejected:'已拒绝',kept:'保留原值',reextract:'待重抽',supplement:'待补资料',done:'已同步',uncertain:'需确认',sending:'向量生成中',obsolete:'已过期',withdrawn:'已撤回',superseded:'已替代'}
const choices:Row={accept:'采用新值',keep:'保留原值',edit:'修订属性',merge:'合并实体',split:'独立建实体',coexist:'分期共存',supplement:'要求补资料',reextract:'要求重抽',reject:'拒绝'}
const labels:Row={value:'值',unit:'单位',scope:'范围',period:'有效期'}
const lookup=new Map<number,Row>(props.job.items.map((x:Row)=>[x.id,x]))
function title(p:Row,chunk:number){
 const name=(id:string)=>props.job.items.find((x:Row)=>x.kind==='entity'&&x.chunk_id===chunk&&x.payload.id===id)?.payload.name||id
 return p.name?[p.name,p.type,p.identifier,...p.aliases].filter(Boolean).join(' · '):
 [name(p.subject),p.predicate,p.object?name(p.object):p.value+p.unit,p.scope,p.period].filter(Boolean).join(' · ')
}
const stage=(t:Row)=>t.version_status&&t.version_status!=='active'?t.version_status:t.status
const counts=computed(()=>tasks.value.reduce((a:Row,t)=>{const k=stage(t);a[k]=(a[k]||0)+1;return a},{}))
const shown=computed(()=>tasks.value.filter(t=>props.focus?t.id===props.focus:!filter.value||stage(t)===filter.value))
const retryable=computed(()=>counts.value.failed||events.value.some(x=>['failed','uncertain'].includes(x.status)))
const active=computed(()=>[...events.value,...tasks.value].some(x=>['queued','checking','resuming','sending'].includes(x.status)))
let timer:number
async function run(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function load(){
 const result=await props.request(base)
 tasks.value=result.tasks;events.value=result.index
 if(filter.value&&!counts.value[filter.value])filter.value=''
}
async function start(retry=false){
 if(!confirm(retry?'重新执行失败项。向量请求结果未知时可能重复计费，确认继续？':'合格知识将自动入库。允许向量化的资料会将已批准的引文发送到千问，按用量计费。确认继续？'))return
 await props.request(base+(retry?'/retry':''),'POST','{}')
 await load()
}
async function open(t:Row){
 detail.value=await props.request('/reviews/'+t.id)
 const x=detail.value!
 reason.value='';action.value='accept';target.value=x.targets[0]?.id
 patch.value=Object.fromEntries(Object.keys(labels).map(k=>[k,x.payload[k]]))
}
async function submit(){
 const x=detail.value!
 await props.request('/reviews/'+x.id+'/decision','POST',JSON.stringify({decision:action.value,
   expected_version:x.revision,reason:reason.value,baseline:x.baseline,evidence_ids:[x.chunk_id],
   target_version:action.value==='merge'?target.value:undefined,patch:['edit','coexist'].includes(action.value)?patch.value:{}}))
 detail.value=undefined
 emit('submitted')
 await load()
}
async function withdraw(t:Row){
 if(!confirm('撤回此版本后将立即停止使用，并异步删除索引。确认撤回？'))return
 await props.request('/versions/'+t.version_id+'/withdraw','POST','{}')
 detail.value=undefined
 await load()
}
async function restore(t:Row){
 if(!confirm('将此版本的原始证据送交核验。通过后写入新版本，确认继续？'))return
 await props.request('/versions/'+t.version_id+'/restore','POST','{}')
 detail.value=undefined;filter.value=''
 await load()
}
onMounted(()=>{run(async()=>{await load();if(props.focus&&shown.value.length)await open(shown.value[0])});timer=window.setInterval(()=>{if(active.value)run(load)},2500)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<section class="publish">
<header v-if="!focus"><b><ListChecks :size="18"/> 质量校验与入库</b><button :disabled="busy" @click="run(load)">刷新</button></header>
<p v-if="error" role="alert">{{error}}</p>
<template v-if="!tasks.length">
<p>逐条校验 {{job.items.length}} 条候选。评分达到 90 且无冲突的知识自动入库，其余单独核验。授权向量化的引文将同步到 Milvus。</p>
<button class="primary" :disabled="busy" @click="run(()=>start())">校验并入库</button>
</template>
<template v-else>
<template v-if="!focus"><nav><button :class="{on:!filter}" @click="filter=''">全部 {{tasks.length}}</button>
<button v-for="(n,k) in counts" :class="{on:filter===k}" @click="filter=String(k)">{{stages[k]}} {{n}}</button></nav>
<p>向量索引 · <span v-if="!events.length">暂无同步项</span><span v-for="x in events">{{stages[x.status]}} {{x.amount}} · {{x.tokens}} Tokens　</span>
<button v-if="retryable" :disabled="busy" @click="run(()=>start(true))">重试失败项</button></p></template>
<div class="records">
<article v-for="t in shown" :key="t.id">
<header><small>#{{t.candidate_id}}　{{t.quality?.score??'—'}} 分 {{t.quality?.score<70?'· 低质量':''}}</small>
<strong :class="stage(t)">{{stages[stage(t)]}} {{t.version_id?'V'+t.version_id:''}}</strong></header>
<b>{{t.restore_from?'恢复 V'+t.restore_from+' · ':''}}{{title(t.payload,t.chunk_id)}}</b>
<p v-if="t.error||t.status==='waiting_review'" class="warning">{{t.error||t.quality.issues.join('、')}}</p>
<p v-if="['supplement','reextract'].includes(t.status)">请在资料区补充原文或重新选择文本块，预览并确认抽取。</p>
<button v-if="t.quality&&(!focus||!detail)" :disabled="busy" @click="run(()=>open(t))">{{t.status==='waiting_review'?'核验此条':'查看记录'}}</button>
<button v-if="t.version_status==='active'" :disabled="busy" @click="run(()=>withdraw(t))">撤回</button>
<button v-else-if="t.version_id" :disabled="busy" @click="run(()=>restore(t))">申请恢复</button>
<div v-if="detail?.id===t.id && detail" class="panel">
<header><b>核验单 #{{detail.id}} · 第 {{detail.revision}} 版</b><button @click="detail=undefined">收起</button></header>
<p>{{job.sources[detail.chunk_id].title}} · 文档 v{{job.sources[detail.chunk_id].version}} · 块 #{{detail.chunk_id}}</p>
<div class="compare">
<div><small>当前知识 {{detail.current?'V'+detail.current.id:''}}</small><blockquote v-if="detail.current">{{detail.current.snapshot.value||detail.current.snapshot.name}} {{detail.current.snapshot.unit}}<br/>{{detail.current.snapshot.quote}}</blockquote><p v-else>暂无相同位置的在用版本</p></div>
<div><small>候选知识</small><blockquote>{{detail.payload.value||detail.payload.name}} {{detail.payload.unit}}<br/>{{detail.payload.quote}}</blockquote></div>
</div>
<p v-if="detail.quality.verification">{{detail.quality.verification.reason}}</p>
<p v-for="id in detail.resolution.related">冲突 #{{id}} · {{lookup.get(id)?.payload.quote}}</p>
<details><summary>评分与处理记录</summary>
<p v-for="(part,k) in detail.quality.parts">{{k}} {{Math.round(part.value*100)}}% · {{part.reason}}</p>
<p v-for="a in detail.audit">{{date(a.created_at)}} · {{choices[a.decision]||stages[a.action_name]||a.action_name}} {{a.reason}}</p></details>
<form v-if="detail.status==='waiting_review'" @submit.prevent="run(submit)">
<label>处理方式<select v-model="action"><option v-for="k in ['accept','keep',...(detail.kind==='fact'?['edit','coexist']:detail.kind==='entity'?['split',...(detail.targets.length?['merge']:[])]:[]),'supplement','reextract','reject']" :value="k">{{choices[k]}}</option></select></label>
<label v-if="action==='merge'">目标实体<select v-model="target" required><option v-for="x in detail.targets" :value="x.id">V{{x.id}} · {{x.snapshot.name}} {{x.snapshot.identifier}}</option></select></label>
<template v-if="['edit','coexist'].includes(action)"><label v-for="(name,k) in labels">{{name}}<input v-model="patch[k]" :required="k==='value'||(action==='coexist'&&k==='period')"/></label></template>
<label>核验理由<textarea rows="2" required maxlength="500" v-model.trim="reason" placeholder="请说明依据和处理原因"></textarea></label>
<p v-if="['supplement','reextract'].includes(action)">仅登记处理要求。新资料和付费抽取需另行提交。</p>
<button class="primary" :disabled="busy||!reason">提交核验</button>
</form>
</div>
</article></div>
</template>
</section>
</template>
<style scoped>
.publish{margin-top:18px;border-top:1px solid var(--line);padding-top:12px;overflow-wrap:anywhere}
header,nav,header b{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
header{justify-content:space-between;margin-bottom:7px}
button{color:#2456b4;background:transparent;padding:6px 9px;border-radius:6px}
button:hover,.on{background:#e0ebff}
.primary{background:var(--blue);color:white;padding:9px 15px}
button:disabled{opacity:.5}
.compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(215px,100%),1fr));gap:12px}
nav{width:100%;height:auto}.records{max-height:680px;overflow:auto}
article{background:white;padding:13px;border-bottom:1px solid var(--line)}
article>b{display:block}
small,strong{color:var(--muted)}
.published{color:#07755d}
.waiting_review,.warning{color:#955405}
.failed,[role=alert]{color:#ae321e}
.panel{background:#f4f7fc;padding:12px;border-radius:8px;margin-top:6px}
blockquote{margin:9px 0;background:white;line-height:1.7;padding:10px;border-left:3px solid #3974cd}
summary{cursor:pointer;color:#2355ae}
label{display:grid;gap:5px;margin:10px 0}
select,input,textarea{width:100%;min-width:0;max-width:100%;appearance:auto;border:1px solid var(--line);border-radius:6px;background:white;padding:8px}
</style>
