<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ArrowUpRight,RefreshCw,FolderOpen,Database,Share2,ListChecks,Network} from 'lucide-vue-next'
import {ElDialog} from 'element-plus'
import {date,states,type Row} from './monitoring/monitor'
import Ingest from './Ingest.vue'
import Publication from './Publication.vue'
import SearchKnowledge from './SearchKnowledge.vue'
import KnowledgeGraph from './KnowledgeGraph.vue'
const props=defineProps<{sid:number,page:string,data:Row,docs:Row[],projects:Row[],request:(path:string,method?:string,body?:string)=>Promise<any>,refresh:()=>Promise<void>}>()
const route=useRoute(),router=useRouter(),base='/knowledge/'+props.sid+'/'
const items=computed<Row[]>(()=>props.data.items),entities=computed(()=>items.value.filter(x=>x.kind==='entity'))
const names=computed(()=>new Map(entities.value.map(e=>[e.object_id,e.p.name])))
const subject=(x:Row)=>names.value.get(x.p.subject_id)||'未核实主体'
function label(x:Row){
 const p=x.p
 return x.kind==='entity'?p.name:[subject(x),p.predicate,x.kind==='relation'?names.value.get(p.object_id):p.value+p.unit,p.scope,p.period].filter(Boolean).join(' · ')
}
const kinds:Row={entity:'实体',fact:'属性',relation:'关系'}
const status:Row={...states,queued:'排队',partial:'部分完成',running:'运行中',failed:'失败',cancelled:'已取消',uncertain:'需确认',published:'已入库',waiting_review:'待核验',done:'已同步',sending:'同步中',succeeded:'完成'}
const words=ref(''),kind=ref(''),category=ref(''),pageNo=ref(1),problem=ref(''),busy=ref(false)
const doc=Number(route.query.doc)
const filtered=computed(()=>items.value.filter(x=>(!doc||x.document_id===doc)&&(!kind.value||x.kind===kind.value)&&(!category.value||x.p.type===category.value)&&
 [label(x),x.p.identifier,...(x.p.aliases||[])].join(' ').toLowerCase().includes(words.value.toLowerCase())))
watch([words,kind,category],()=>pageNo.value=1)
const shown=computed(()=>filtered.value.slice((pageNo.value-1)*20,pageNo.value*20))
const metrics=computed(()=>[
 {label:'原始资料',count:props.docs.length,icon:FolderOpen,path:'documents'},
 {label:'正式实体',count:entities.value.length,icon:Database,path:'entities'},
 {label:'属性 / 关系',count:['fact','relation'].map(k=>items.value.filter(x=>x.kind===k).length).join(' / '),icon:Share2,path:'graph'},
 {label:'待人工审核',count:props.data.waiting.length,icon:ListChecks,path:'reviews'}
])
const indices=computed(()=>{
 const a=items.value.flatMap(x=>x.index)
 const total=a.reduce((n,x)=>n+x.amount,0)
 const synced=a.reduce((n,x)=>n+(x.status==='done'?x.amount:0),0)
 return {total,synced,percent:total?Math.round(synced*100/total)+'%':'暂无授权索引'}
})
const grades=computed(()=>['90–100','70–89','低于 70'].map((name,i)=>({name,n:items.value.filter(x=>(x.score>=90?0:x.score>=70?1:2)===i).length})))
const detail=ref<Row>(),job=ref<Row>(),focus=ref<number>()
const currentRun=ref(Number(route.query.run)||0),stages=ref<Row[]>([]),node=ref(''),raw=ref<Row>()
async function act(fn:()=>Promise<any>){
 if(busy.value)return
 busy.value=true;problem.value=''
 try{await fn()}catch(e){problem.value=(e as Error).message}finally{busy.value=false}
}
async function view(v:number){
 detail.value=await props.request('/spaces/'+props.sid+'/versions/'+v)
}
const related=computed(()=>items.value.filter(x=>detail.value?.kind==='entity'&&[x.p.subject_id,x.p.object_id].includes(detail.value.object_id)))
async function change(action:string){
 const v=detail.value!.id
 if(!confirm(action==='withdraw'?'确认撤回当前版本及索引？':'将原始证据送交人工核验，确认继续？'))return
 const r=await props.request('/versions/'+v+'/'+action,'POST','{}')
 detail.value=undefined
 await props.refresh()
 if(action!=='withdraw')router.push(base+'reviews?task='+r.id)
}
function pick(n:Row){
 if(n.review)router.push(base+'reviews?task='+n.review)
 else if(n.version)act(()=>view(n.version))
}
async function review(t:Row){
 const res=await props.request('/extractions/'+t.extraction_id)
 job.value=res;focus.value=t.id
}
const target=Number(route.query.task)
async function sync(){
 await props.refresh()
 if(props.page==='runs'&&run.value)stages.value=await props.request('/runs/'+currentRun.value+'/nodes')
 if(props.page==='reviews'&&target&&!focus.value){
  const t=props.data.waiting.find((v:Row)=>v.id===target)
  if(t)await review(t)
 }
}
async function chooseRun(r:Row){
 currentRun.value=r.id;raw.value=undefined;node.value=''
 stages.value=await props.request('/runs/'+r.id+'/nodes')
}
const run=computed(()=>props.data.runs.find((r:Row)=>r.id===currentRun.value))
const flow=['A 采集','B 清洗','C 识别','D 融合','E 校验','F 入库','G 核验']
function progress(r:Row,i:number){
 const j=r.jobs[0],c=j?.counts||{}
 if(i<2){
  if(r.id!==currentRun.value)return status[r.status]||r.status
  const n=stages.value.filter(s=>s.stage===flow[i][0])
  return n.filter(s=>['succeeded','partial'].includes(s.status)).length+'/'+n.length
 }
 if(!j)return '未抽取' 
 if(i===2)return (j.usage_data.done?.length||0)+'/'+(j.snapshot.input?.chunk_ids?.length||0)
 if(i===3)return j.stage==='D'?status[j.status]||j.status:'等待'
 if(i===4)return Object.keys(c).length?(c.queued?'处理中':c.failed?'有异常':'已分流'):'未提交'
 return i===5?(c.published||0)+' 条':(c.waiting_review||0)+' 待审'
}
async function drill(r:Row,i:number){
 if(currentRun.value!==r.id)await chooseRun(r)
 node.value=flow[i]
 const j=r.jobs[0]
 if(i<2)raw.value={nodes:stages.value.filter(x=>x.stage===flow[i][0])}
 else if(j){
  if(i<4){
   const out=await props.request('/extractions/'+j.id)
   raw.value={input:j.snapshot.input,usage:out.usage_data,items:out.items.map((x:Row)=>i===2?x.payload:x.resolution)}
  }else raw.value=await props.request('/extractions/'+j.id+'/publication')
 }else raw.value={message:'尚未抽取'}
}
let timer:number
onMounted(()=>{
 if(props.page==='runs'&&!currentRun.value)currentRun.value=props.data.runs[0]?.id||0
 if(props.page==='runs'&&!run.value)currentRun.value=props.data.runs[0]?.id||0
 if(currentRun.value||target)act(sync)
 if(['runs','reviews','overview'].includes(props.page))timer=window.setInterval(()=>{if(!busy.value&&!problem.value)act(sync)},6000)
})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<div class="desk">
<SearchKnowledge v-if="page==='search'" :sid="sid" :request="request" @open="v=>act(()=>view(v))"/>
<div v-else class="tools"><RouterLink :to="base+'search'">检索与问答</RouterLink><RouterLink :to="base+'documents'">添加资料 <ArrowUpRight/></RouterLink><button :disabled="busy" @click="act(sync)"><RefreshCw/>刷新</button></div>
<p v-if="problem" role="alert">{{problem}}</p>
<template v-if="page==='overview'">
<div class="metrics"><RouterLink v-for="m in metrics" :to="base+m.path"><component :is="m.icon"/>{{m.label}}<strong>{{m.count}}</strong></RouterLink></div>
<div class="panes"><section><h2>知识版本增长 <small>最近 14 个有更新的日期</small></h2>
<div class="body"><div v-if="data.trend.length" class="bars">
<div v-for="t in data.trend" :title="t.day+' 新增 '+t.amount+' 版'"><b>{{t.amount}}</b><i :style="{height:115*t.amount/Math.max(...data.trend.map((v:Row)=>v.amount))+'px'}"></i><small>{{t.day.slice(5)}}</small></div></div>
<p v-else>首条知识发布后，这里会显示每日新增版本。</p>
<div class="line">累计在用 {{items.length}} 条 <RouterLink :to="base+'entities'">查看知识 →</RouterLink></div></div></section>
<section><h2>质量与索引</h2><div class="body">
<div class="line" v-for="g in grades"><span>{{g.name}} 分</span><progress :value="g.n" :max="items.length||1"></progress>{{g.n}} 条</div>
<div class="line">向量同步 {{indices.synced}} / {{indices.total}} <b>{{indices.percent}}</b></div>
<RouterLink v-if="indices.total>indices.synced" :to="base+'runs'">检查待同步项 →</RouterLink></div></section>
<section><h2>最近发布</h2><div class="body">
<button class="line" v-for="x in items.slice(0,5)" @click="act(()=>view(x.id))">{{label(x)}} <small>V{{x.id}}</small></button>
<p v-if="!items.length">尚未发布知识。添加资料后即可发起构建。</p></div></section>
<section><h2>实体分布与关联项目</h2><div class="body">
<div class="line" v-for="(n,k) in data.types">{{k}} <b>{{n}}</b></div>
<p v-if="!entities.length">暂无正式实体</p>
<p>关联项目 · {{projects.map(p=>p.name).join('、')||'暂无'}}</p>
<RouterLink :to="base+'documents'">管理关联 →</RouterLink></div></section></div>
<section><h2>最近构建</h2><div class="body">
<RouterLink class="line" v-for="r in data.runs.slice(0,4)" :to="base+'runs?run='+r.id">#{{r.id}} · {{r.snapshot.documents.map((d:Row)=>d.title).join('、')}}<small>采集 {{status[r.status]}} · {{progress(r,5)}}入库 · {{progress(r,6)}}</small></RouterLink>
<p v-if="!data.runs.length">尚未发起构建</p></div></section>
</template>
<template v-if="page==='entities'">
<section><div class="body">
<div class="filters"><input v-model.trim="words" placeholder="搜索名称、别名、属性值" aria-label="搜索知识"/>
<select aria-label="知识类型" v-model="kind" @change="category=''"><option value="">全部知识</option><option v-for="(v,k) in kinds" :value="k">{{v}}</option></select>
<select v-model="category" aria-label="实体分类" v-if="!kind||kind==='entity'"><option value="">全部实体类型</option><option v-for="(_,k) in data.types" :value="k">{{k}}</option></select>
<RouterLink v-if="doc" :to="base+'entities'">清除资料筛选 #{{doc}}</RouterLink></div>
<button class="record" v-for="x in shown" @click="act(()=>view(x.id))"><span class="tag">{{x.p.type||kinds[x.kind]}}</span>
<b>{{label(x)}}<small>{{x.p.aliases?.join('、')}}</small></b>
<span>{{x.score}} 分</span><small>{{x.index.map((a:Row)=>status[a.status]||a.status).join(' / ')||'无授权索引'}} · V{{x.id}}</small><ArrowUpRight/></button>
<p v-if="!shown.length">没有匹配的在用知识。可调整筛选，或前往构建任务查看历史。</p>
<div class="line"><span>共 {{filtered.length}} 条</span><button :disabled="pageNo<=1" @click="pageNo--">上一页</button>{{pageNo}}<button :disabled="pageNo*20>=filtered.length" @click="pageNo++">下一页</button></div>
</div></section></template>
<KnowledgeGraph v-if="page==='graph'" :entities="entities" :sid="sid" :request="request" @pick="pick"/>
<template v-if="page==='reviews'">
<div class="review-layout">
<section><h2>待核验 · {{data.waiting.length}}</h2>
<button v-for="t in data.waiting" :class="['issue',{chosen:focus===t.id}]" @click="act(()=>review(t))">
<small>#{{t.id}} · {{t.quality.score}} 分 · {{t.title}} v{{t.version}}</small>
<b>{{t.payload.name||t.payload.predicate}} {{t.payload.value}} {{t.payload.unit}}</b>
<span>{{t.quality.issues.join('、')}}</span></button>
<p class="body" v-if="!data.waiting.length">没有待核验的知识。</p></section>
<section class="body"><p v-if="!job">选择核验单，对照在用值和候选原文。处理历史保存在构建任务中。</p>
<Publication v-else :job="job" :key="focus" :focus="focus" :request="request" @submitted="act(sync)"/></section></div></template>
<template v-if="page==='runs'">
<section v-if="!data.runs.length" class="body">暂无任务，请先到资料管理选择资料。</section>
<section class="run" v-for="r in data.runs" :key="r.id">
<div class="body">
<div class="line"><b>#{{r.id}}　{{r.snapshot.documents.map((x:Row)=>x.title).join('、')}}</b><small>{{date(r.created_at)}}  · {{r.snapshot.automation?'自动':'手动'}} · 采集{{status[r.status]||r.status}}</small>
<button @click="act(()=>chooseRun(r))">任务详情</button></div>
<div class="flow"><button v-for="(stage,i) in flow" :class="{picked:run?.id===r.id&&node===stage}" @click="act(()=>drill(r,i))">{{stage}}<b>{{progress(r,i)}}</b></button></div>
<div v-if="run?.id===r.id">
<p>流程显示最新抽取。点击步骤查看数据，下方可切换历史批次。</p>
<p v-for="s in stages">{{s.stage}} · 资料 #{{s.document_id}} · {{status[s.status]||s.status}}　{{s.finished_at&&s.started_at?(Date.parse(s.finished_at)-Date.parse(s.started_at))+' ms':''}} {{s.result.error}}</p>
<p v-for="j in r.jobs">抽取 #{{j.id}} · 第 {{j.usage_data.attempts||1}} 次 · {{j.snapshot.model}} · {{j.usage_data.deepseek}} Tokens　千问匹配 {{j.usage_data.qwen}} Tokens　{{Object.entries(j.usage_data.elapsed_ms||{}).map(([k,v])=>k+' '+v+' ms').join(' / ')}}　{{j.error}} {{j.usage_data.verification_error?'语义核验未完成，保留人工核验 · '+j.usage_data.verification_error:''}}</p>
<RouterLink v-if="r.jobs.some((j:Row)=>j.counts.waiting_review)" :to="base+'reviews'">前往审核中心 →</RouterLink>
<div v-if="raw"><button @click="raw=undefined">{{node}} · 收起数据</button><pre>{{JSON.stringify(raw,null,2)}}</pre></div>
</div></div>
<Ingest v-if="run?.id===r.id" :key="r.id" :run="r.id" :docs="docs" :sid="sid" :ids="[]" :request="request"/>
</section></template>
<ElDialog :model-value="!!detail" @close="detail=undefined" width="min(690px,94vw)" title="知识详情与证据" append-to-body>
<div class="detail" v-if="detail">
<p v-if="problem" role="alert">{{problem}}</p>
<h3>{{detail.snapshot.subject_id?names.get(detail.snapshot.subject_id)+' · ':''}}{{detail.snapshot.name||detail.snapshot.predicate}} {{names.get(detail.snapshot.object_id)}} {{detail.snapshot.value}} {{detail.snapshot.unit}} {{detail.snapshot.scope}} {{detail.snapshot.period}}</h3>
<p>V{{detail.id}} · {{detail.status==='active'?'在用':detail.status==='withdrawn'?'已撤回':'已替代'}} · {{detail.visibility==='public'?'公开资料':'企业内部'}} · {{date(detail.created_at)}}</p>
<p v-if="detail.kind==='entity'">{{detail.snapshot.type}}　{{detail.snapshot.identifier}}　{{detail.snapshot.aliases.join('、')}}</p>
<RouterLink v-if="detail.kind==='entity'&&detail.status==='active'" :to="base+'graph?root='+detail.object_id">查看关联图谱 →</RouterLink>
<button class="line" v-for="x in related" @click="act(()=>view(x.id))">{{label(x)}} <ArrowUpRight/></button>
<h4>原文证据</h4>
<div v-for="s in detail.sources">
<b>{{s.title}} · v{{s.version}} · 块 #{{s.chunk_id}}</b>
<blockquote>{{s.quote}}</blockquote>
<p>{{s.locations.filter((l:Row)=>l.start<s.start_pos+s.quote.length&&l.end>s.start_pos).map((l:Row)=>l.label).join('、')}}</p>
<a v-if="s.locator" :href="s.locator" target="_blank" rel="noopener noreferrer">访问来源网页 ↗</a>
<a v-else :href="'/api/v1/knowledge/documents/'+s.document_id+'/original'">下载原件</a>
</div>
<h4>版本历史</h4><button v-for="v in detail.history" class="line" @click="act(()=>view(v.id))">V{{v.id}} · {{v.snapshot.name||v.snapshot.value||v.snapshot.predicate}} {{v.snapshot.unit}} <small>{{date(v.created_at)}}</small></button>
<div class="line"><template v-if="detail.status==='active'"><button v-if="detail.kind==='fact'" :disabled="busy" @click="act(()=>change('revise'))">申请修订属性</button><button :disabled="busy" @click="act(()=>change('withdraw'))">撤回此版本</button></template>
<button v-else :disabled="busy" @click="act(()=>change('restore'))">申请恢复</button></div>
</div>
</ElDialog>
</div>
</template>
<style scoped>
.desk,.detail{overflow-wrap:anywhere;line-height:1.65}
.desk a,.detail a,.desk button,.detail button{color:#2357c5;text-decoration:none}
button:disabled{opacity:.45;cursor:default}
.tools,.filters,.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.tools{justify-content:flex-end;margin:0 0 14px}.tools a{background:var(--blue);padding:7px 13px;color:white;border-radius:7px;display:flex;align-items:center;gap:8px}
.metrics,.panes,.review-layout{display:grid;gap:16px;margin-bottom:16px}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr))}
.metrics a{background:white;border:1px solid var(--line);border-radius:12px;padding:18px;color:#52647c}
.metrics a:hover{border-color:#99b6ff}.metrics svg{vertical-align:middle;margin-right:8px;color:#255ff5}
.metrics strong{display:block;color:#152e54;font-size:29px;margin-top:9px;font-variant-numeric:tabular-nums}
.metrics a:last-child strong,.issue span{color:#9a570e}
.panes{grid-template-columns:1.25fr 1fr}
.body{padding:16px 22px}
.line{justify-content:space-between;width:100%;padding:11px 0;text-align:left;border-bottom:1px solid #edf1f6}
small{color:#61738c;font-size:12px;font-weight:400}h2 small{margin-left:auto}
progress{height:9px;accent-color:#386de6;width:42%}
.bars{display:flex;align-items:flex-end;gap:7px;overflow:auto;height:170px}
.bars div{display:grid;min-width:39px;justify-items:center;font-size:12px;gap:3px}
.bars i{width:25px;border-radius:4px 4px 0 0;background:#4274ee}
.filters{margin-bottom:15px}.filters input{max-width:300px}.filters select{width:auto;appearance:auto;max-width:100%}
.record{width:100%;display:grid;grid-template-columns:125px minmax(0,1fr) 72px 155px 20px;border-bottom:1px solid var(--line);text-align:left;padding:16px 5px}
.record b,.issue b{color:#192e50}.record b small,.issue b{display:block}
.tag{background:#ecf4ff;padding:3px 8px;border-radius:5px;width:fit-content;font-size:12px}
.review-layout{grid-template-columns:minmax(230px,32%) minmax(0,1fr);align-items:start}
.issue{display:block;text-align:left;padding:15px 20px;width:100%;border-bottom:1px solid var(--line)}
.issue span{font-size:12px}.issue b{margin:5px 0}.issue:hover,.chosen,.record:hover{background:#f2f7ff}
.run{margin-bottom:14px}.flow{display:grid;grid-template-columns:repeat(7,1fr);gap:7px;margin-top:15px}
.flow button{background:#eff5ff;flex-direction:column;border-radius:8px;padding:10px 4px;font-size:13px}
.flow b{font-weight:500;color:#365071}.flow .picked{outline:2px solid #3167ed}
pre{white-space:pre-wrap;max-height:270px;overflow:auto;background:#f3f6fb;padding:14px}
[role=alert]{color:#a52c18}blockquote{background:#f4f7ff;padding:12px;border-left:3px solid #3168e8;margin:9px 0;white-space:pre-wrap}
@media(max-width:800px){.panes,.review-layout{display:block}.panes section,.review-layout section{margin-bottom:13px}.metrics{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.metrics a{padding:13px}.flow{grid-template-columns:repeat(3,1fr)}.record{grid-template-columns:1fr 2fr}.record svg{display:none}.body{padding:14px}.review-layout section:first-child{max-height:300px;overflow:auto}}
</style>
