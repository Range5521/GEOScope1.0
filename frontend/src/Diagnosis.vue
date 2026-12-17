<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted} from 'vue'
import {useRoute} from 'vue-router'
import {Activity,ScanLine,WandSparkles,ChartNoAxesColumn,Layers,Globe,ArrowRight,Download,CheckCheck,History} from 'lucide-vue-next'
import {api,date,states,type Row} from './monitoring/monitor'
const route=useRoute()
const verdict:Row={yes:'是',no:'否',unknown:'未知'}
const projects=ref<Row[]>([]),pid=ref(0),opts=ref<Row>({brands:[],runs:[]}),runs=ref<Row[]>([]),tasks=ref<Row[]>([])
const chosen=ref<number[]>([]),competitors=ref<number[]>([]),natural=ref(false),deep=ref(false)
const busy=ref(false),error=ref(''),preview=ref<Row>(),run=ref<Row>(),report=ref<Row>(),view=ref('new'),tab=ref(0)
const base=computed(()=>'/diagnosis/projects/'+pid.value)
const endpoint=computed(()=>'/diagnosis/runs/'+run.value?.id)
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const scope=computed(()=>({mode:deep.value?'deep':'basic',run_ids:chosen.value,natural_only:natural.value,competitor_ids:deep.value?competitors.value:[]}))
const live=computed(()=>['queued','running','cancelling'].includes(run.value?.status))
const status:Row={...states,paused:'预算暂停',skipped:'已跳过',draft:'待确认',pending:'待执行',doing:'执行中',verify:'待复测',improve:'继续优化',done:'已完成',ignored:'已忽略'}
const transitions:Row={draft:['pending','ignored'],pending:['doing'],doing:['verify'],verify:['done','improve'],improve:['doing']}
const actions:Row={pending:'确认任务',ignored:'忽略',doing:'开始执行',verify:'提交复测',done:'完成',improve:'继续优化'}
const nodes:Row={A:'数据准备',B:'品牌曝光',C:'竞品分析',D:'引用统计',E:'官网分析',F:'内容缺口',G:'策略生成',H:'证据审核',I:'报告汇总',K:'分析修订'}
const tabs=['诊断概览','品牌曝光','竞品洞察','引用来源','内容缺口','优化建议']
const metrics:Row={mention:'提及率',citation:'官网引用率',first:'首位率',rank:'平均排名'}
const label=(m:Row,k:string)=>m[k].d?m[k].value+(k==='rank'?'':'%'):'—'
let timer:number
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function list(){
 runs.value=await api(base.value+'/runs')
 tasks.value=await api(base.value+'/tasks')
}
async function load(){
 opts.value={brands:[],runs:[]};runs.value=[];tasks.value=[];view.value='new';run.value=preview.value=report.value=undefined
 chosen.value=[];competitors.value=[];deep.value=natural.value=false
 if(!pid.value)return
 opts.value=await api(base.value+'/sources')
 await list()
 const initial=opts.value.runs.find((v:Row)=>v.id===Number(route.query.batch))||opts.value.runs[0]
 if(initial)chosen.value=[initial.id]
}
async function refresh(){
 run.value=await api(endpoint.value)
 if(['succeeded','partial'].includes(run.value?.status)) report.value=await api(endpoint.value+'/report')
 if(!live.value)await list()
}
async function open(id:number){
 run.value={id};report.value=undefined;tab.value=0;view.value='report'
 await refresh()
}
async function start(){
 const result=await api(base.value+'/runs',{...scope.value,preview_hash:preview.value!.preview_hash},'POST',crypto.randomUUID())
 preview.value=undefined;await list();await open(result.id)
}
async function control(action:string){
 const extra=run.value?.status==='paused'?150000:0
 if(action==='retry'&&!confirm('恢复可能重复计费。'+(extra?'本次追加 15 万 Token 预算。':'')+'确认继续？'))return
 await api(endpoint.value+'/'+action,{version:run.value!.version,confirm:true,extra},'POST',crypto.randomUUID())
 await refresh()
}
async function update(t:Row,next:string){
 const accept=next==='pending'
 await api('/diagnosis/'+(accept?'issues/'+t.issue_id+'/tasks':'tasks/'+t.id),
 {version:t.version,status:next,action:t.action,note:t.note||''},accept?'POST':'PATCH',crypto.randomUUID())
 await list()
}
function showTasks(){view.value='tasks';act(list)}
onMounted(()=>{
 act(async()=>{
  projects.value=await api('/projects')
  pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value.find(p=>!p.archived_at)?.id||projects.value[0]?.id||0
  await load()
 })
 timer=window.setInterval(()=>{if(view.value==='report'&&live.value&&!busy.value)act(refresh)},3000)
})
onUnmounted(()=>clearInterval(timer))
</script>
<template>

<main class="dx"><div class="heading"><div><h1>智能诊断中心</h1><p>对照模型原文与引用证据，确定下一步优化方向</p></div>
<select aria-label="项目" v-model="pid" @change="act(load)" :disabled="busy"><option v-for="p in projects" :value="p.id">{{p.name}} {{p.archived_at?' · 已归档':''}}</option></select></div>
<div v-if="error" role="alert">{{error}} <button @click="act(load)">重新加载</button></div>
<div class="grid"><aside>
<section><button class="menu" :class="{on:view==='new'}" @click="view='new';preview=undefined"><Activity/>发起诊断</button>
<button class="menu" :class="{on:view==='tasks'}" @click="showTasks"><CheckCheck/>优化任务 <small>{{tasks.length}}</small></button></section>
<section><h2><History/>诊断历史<button class="link" @click="act(list)" :disabled="!pid">刷新</button></h2>
<p v-if="!runs.length" class="pad">暂无历史报告</p>
<button class="history" v-for="r in runs" :disabled="busy" :class="{on:run?.id===r.id&&view==='report'}" @click="act(()=>open(r.id))"><b>#{{r.id}} · {{r.mode==='deep'?'深度':'基础'}}</b><span>{{status[r.status]}}</span><small>{{date(r.created_at)}}</small></button></section>
</aside>
<section v-if="view==='new'"><h2><Layers/>诊断配置 <small>Agent 1005</small></h2>
<div class="pad" v-if="!opts.runs.length||project?.archived_at"><h3>{{project?.archived_at?'已归档项目仅支持查看历史':'还没有可诊断的监测批次'}}</h3><p>请选择包含已联网回答的已完成批次。</p><RouterLink :to="pid?'/monitoring/'+pid:'/monitoring'">前往品牌监测 →</RouterLink></div>
<div v-else class="pad">
<fieldset :disabled="busy||!!preview">
<h3>选择诊断模式</h3>
<div class="modes"><button :class="{picked:!deep}" @click="deep=false;competitors=[]"><Layers/><b>基础诊断</b><p>分析历史回答、品牌表现和引用来源</p></button>
<button :class="{picked:deep}" @click="deep=true"><Globe/><b>深度诊断</b><p>增加官网采集和页面内容对照</p></button></div>
<div v-if="deep" class="box">主站 {{project?.domain}} · 最多 20 页
<details><summary>可选竞品官网 · 已选 {{competitors.length}} / 5</summary>
<p>仅采集勾选的站点，共最多 20 页。缺少官网时请先在竞品库补充。</p>
<label v-for="b in opts.brands.filter((b:Row)=>b.role!=='primary')"><input type="checkbox" :disabled="!b.domain||competitors.length>=5&&!competitors.includes(b.id)" v-model="competitors" :value="b.id"/>{{b.name}} · {{b.domain||'未配置'}}</label></details></div>
<div class="bar"><h3>监测批次</h3><label><input type="checkbox" v-model="natural"/>仅自然问题</label></div>
<div class="batch"><label v-for="r in opts.runs"><input type="checkbox" :value="r.id" v-model="chosen"/><b>#{{r.id}}</b> {{date(r.finished_at)}}<small>{{r.valid}} 条联网回答</small></label></div>
</fieldset>
<div class="box" v-if="preview"><b>{{preview.valid}} 条有效回答 · 去重 {{preview.duplicates}} 条 · 排除 {{preview.excluded}} 条</b>
<p v-for="s in preview.sites">将访问 {{s.name}} · {{s.domain}}</p><p v-for="w in preview.changed">{{w}}</p>
<p>问题、回答、品牌及选定网站的公开内容将交给 DeepSeek 分析。预计 5 至 13 次推理，按实际用量计费，初始预算 15 万 Tokens。</p></div>
<div class="bar"><button v-if="preview" @click="preview=undefined">修改设置</button><p v-else>已选 {{chosen.length}} 个批次 · 上限 100 条有效回答</p>
<button class="go" :disabled="busy||!chosen.length" @click="preview?act(start):act(async()=>{preview=await api(base+'/preview',scope)})">{{preview?'确认并开始诊断':'预览诊断范围'}}<ArrowRight/></button></div>
</div></section>
<section v-else-if="view==='tasks'"><h2><CheckCheck/>优化任务</h2><p class="pad" v-if="!tasks.length">完成诊断后，可在这里查看和确认优化草案。</p>
<div v-for="t in tasks" class="pad block"><div class="bar"><b>{{t.priority}} · {{t.title}}</b><button class="link" @click="act(()=>open(t.diagnosis_id))">报告 #{{t.diagnosis_id}} →</button></div>
<p>{{status[t.status]}} · {{t.verify}}</p>
<fieldset :disabled="busy||!!project?.archived_at||!transitions[t.status]"><textarea v-model="t.action" aria-label="任务内容"/><input v-if="transitions[t.status]" v-model="t.note" placeholder="执行备注或复测结果（可选）"/>
<div class="buttons"><button class="go" v-for="n in transitions[t.status]" @click="act(()=>update(t,n))">{{actions[n]}}</button></div></fieldset>
<details v-if="t.history.length"><summary>变更记录</summary><p v-for="h in t.history">{{status[h.request.status]}} · {{h.request.note||h.request.action}}</p></details></div></section>

<section v-else-if="run"><h2><Activity/>诊断 #{{run.id}} · {{status[run.status]}} <a v-if="report" class="link" :href="'/api/v1'+endpoint+'/report.pdf'"><Download/>导出 PDF</a></h2>
<div class="pad" v-if="run.state"><b>{{run.snapshot.mode==='deep'?'深度':'基础'}}诊断 · {{run.snapshot.valid}} 条回答 · {{run.state.used}} Tokens</b>
<details :open="!report"><summary>执行详情 · {{run.state.model}}</summary>
<div v-for="n in run.nodes" class="bar"><span>{{n.node}} · {{nodes[n.node[0]]}}</span><small>{{n.tokens}} Tokens · {{n.elapsed_ms==null?'…':n.elapsed_ms/1000+'s'}} · {{status[n.status]}}</small></div>
<p v-if="live">后台处理中，关闭页面后仍会继续。</p></details>
<p v-for="e in run.state.errors">{{e}}</p>
<div class="buttons"><button class="reset" v-if="['paused','running','queued','uncertain'].includes(run.status)" @click="act(()=>control('cancel'))">取消诊断</button><button class="go" v-if="['paused','failed','uncertain'].includes(run.status)" @click="act(()=>control('retry'))">恢复诊断</button></div>
<template v-if="report">
<details v-if="report.knowledge?.length" class="block"><summary>诊断时的知识对照 · 不计入历史引用</summary>
<p v-for="v in report.knowledge">{{v.text}} · {{v.source}} V{{v.version_id}} · {{v.period||'未标有效期'}} · 发布于 {{date(v.published_at)}} · 相关样本 {{v.related_samples.join('、')}}</p></details>
<div class="buttons tabs"><button v-for="(name,i) in tabs" @click="tab=i" :class="{on:tab===i}">{{name}}</button></div>
<p v-if="report.manual.length">{{report.manual.length}} 条建议待人工复核，未加入任务列表。</p>
<template v-if="tab===0||tab===2">
<div class="block" v-for="g in report.groups"><p>口径 {{g.signature.slice(0,8)}} · {{g.count}} 个样本 {{g.count<10?'· 样本较少，仅供参考':''}}</p>
<template v-for="b in g.brands"><div v-if="tab===2||b.role==='primary'" class="box"><b>{{b.name}} · 综合分 {{b.metrics.score??'—'}}</b>
<div v-for="(name,k) in metrics" class="bar"><span>{{name}}</span><progress v-if="k!=='rank'&&b.metrics[k].d" :value="b.metrics[k].value" max="100"/><span>{{label(b.metrics,String(k))}} <small>({{b.metrics[k].n}}/{{b.metrics[k].d}})</small></span></div>
<p v-if="b.role!=='primary'">领先主品牌 {{b.lead[0]}} / {{b.lead[1]}} 个可比样本</p>
<small>有效权重 · 提及 {{b.metrics.weights.mention||0}} / 引用 {{b.metrics.weights.citation||0}} / 首位 {{b.metrics.weights.first||0}} / 倒数排名 {{b.metrics.weights.rr||0}}</small>
</div></template>
<p v-for="(m,k) in g.models">{{k}} · 提及 {{label(m,'mention')}} · 引用 {{label(m,'citation')}}</p></div>
</template>
<div v-if="tab===3"><p v-if="!report.domains.length">没有可统计的来源</p>
<details v-for="d in report.domains"><summary>{{d.domain}} · {{d.channel||'其他'}} · 引用 {{d.cited.length}} · 仅检索 {{d.retrieved.length}} · 覆盖问题 {{d.questions}}</summary>
<p>引用样本 {{d.cited.map((id:number)=>'s'+id).join('、')||'—'}}</p>
<p v-for="(count,u) in d.urls">{{count}} 次 · {{u}}</p></details></div>
<div v-if="tab===4"><p v-if="!report.website.pages.length">无官网页面证据，仅列待核验主题。</p><p v-for="v in report.website.pages">p{{v.id}} · {{v.brand}} · {{v.status==='ok'?'已采集':'无法判断'}} · {{v.url}}</p></div>
<div v-if="[1,2,4].includes(tab)" class="box"><b>AI 研判 · 请结合原文核实</b><p v-for="v in report[['','exposure','competition','','gaps'][tab]]">{{v}}</p></div>
<template v-if="tab===0||tab===5"><div class="bar"><h3>优化建议 · {{report.issues.length}}</h3><button class="link" @click="showTasks">查看优化任务 →</button></div>
<div class="block" v-for="i in report.issues"><b>{{i.priority}} · {{i.title}}</b><p>可能原因 · {{i.hypothesis}}</p><p>建议 · {{i.action}}</p><p>复测 · {{i.verify}}</p>
<details><summary>审核依据</summary><p>{{i.review}}</p><p v-for="ev in i.evidence">{{ev.ref}} · {{ev.quote}}</p></details></div>
<p v-for="v in report.manual">待复核 · {{v.title}} · {{v.reason}}</p></template>
<h3>样本原文</h3>
<details v-for="s in report.samples"><summary>s{{s.id}} · {{s.model}} · {{s.question}}</summary>
<p v-for="f in s.facts">{{run.snapshot.groups[s.signature].find((b:Row)=>b.id===f.brand_id)?.name}} · 提及 {{verdict[f.mention]}} · 引用 {{verdict[f.citation]}} · 排名 {{f.rank_no??'—'}}</p>
<p style="white-space:pre-wrap">{{s.text}}</p><p v-for="src in s.sources">{{src.cited?'引用':'检索'}} · {{src.url}}</p></details>
</template></div></section>
</div></main></template>
<style scoped>
.navitem{margin-left:24px}
.dx{padding-bottom:60px;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:250px minmax(0,1fr);gap:22px;align-items:start}
aside section{padding:9px;margin-bottom:16px;max-height:520px;overflow:auto}
.menu,.history{padding:15px;width:100%;justify-content:flex-start;border-radius:9px;font-weight:600}
.history{display:grid;grid-template-columns:1fr auto;text-align:left;font-weight:400;font-size:13px}
.history small{grid-column:span 2}
.menu:hover,.history:hover,.box{background:#f6f9ff}
.on{background:#edf3ff;color:var(--blue)}
aside h2{height:44px;padding:0 12px;font-size:15px}
h2 .link,h2 small,.menu small,label small{margin-left:auto}
.pad{padding:24px}
h3{font-size:15px;margin:12px 0}
.modes{display:grid;grid-template-columns:1fr 1fr;gap:15px;margin:14px 0 24px}
.modes button{display:grid;justify-content:start;text-align:left;border:1px solid var(--line);padding:20px;border-radius:12px}
.modes svg{width:24px;height:24px;margin-bottom:6px}
.modes .picked{border-color:var(--blue);background:#f4f8ff;color:var(--blue);box-shadow:inset 0 0 0 .5px var(--blue)}
p,small{font-size:13px;color:#65748b}
.bar,.buttons{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:12px 0}
.buttons{justify-content:flex-start}
.tabs button{padding:9px;border-radius:7px}
select{width:220px;appearance:auto}
label{display:flex;gap:9px;justify-content:flex-start;margin:0;font-weight:400;padding:10px 0;cursor:pointer}
input[type=checkbox]{width:16px;height:16px;appearance:auto;accent-color:var(--blue);flex-shrink:0}
.batch{max-height:270px;overflow:auto}
.batch label,.block{border-top:1px solid var(--line);padding-top:16px;margin-top:8px}
.box,[role=alert]{padding:16px;border-radius:10px;margin:15px 0}
[role=alert]{background:#fff2ea;color:#ac411f}
.go{background:var(--blue);color:white;padding:11px 17px;border-radius:8px}
.go:disabled{opacity:.5}
textarea{margin:10px 0}
details{margin:12px 0}
summary{cursor:pointer;color:#2756bf;line-height:1.7}
progress{accent-color:var(--blue);width:40%}
@media(max-width:850px){.grid{display:block}.modes{grid-template-columns:1fr}.pad{padding:15px}.heading{flex-wrap:wrap;gap:12px}aside section{max-height:185px}}
</style>
