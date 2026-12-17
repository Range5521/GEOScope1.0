<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElDialog} from 'element-plus'
import {Plus,ArrowLeft,ArrowRight,Activity,FolderOpen,ChartNoAxesColumn,ScanLine,Settings2,Play,Archive,Globe2,MessagesSquare,UsersRound,History,LayoutDashboard,RefreshCw,ChevronRight,BookOpen} from 'lucide-vue-next'
import {api,date,aliases,states,type Row} from './monitor'
import Report from './Report.vue'
import './monitor.css'
import {WandSparkles} from 'lucide-vue-next'
const route=useRoute(),router=useRouter()
const pid=computed(()=>Number(route.params.id)||0)
const base=computed(()=>'/projects/'+pid.value)
const tabs=['监测概览','问题库','竞品库','任务记录']
const icons=[LayoutDashboard,MessagesSquare,UsersRound,History]
const projects=ref<Row[]>([]),project=ref<Row>(),caps=ref<Row>({models:[]})
const loading=ref(true),busy=ref(false),error=ref(''),dialog=ref(''),tab=ref(0),archived=ref(false)
const form=ref<Row>({}),lines=ref(''),preview=ref<Row>(),run=ref(0),sample=ref<Row>(),sampleList=ref<Row[]>([])
const selection=ref<Row>({}),target=ref(0),batchKey=ref(''),statement=ref(''),confirmAction=ref<()=>Promise<void>>()
const listed=computed(()=>projects.value.filter(p=>!!p.archived_at===archived.value))
const competitors=computed<Row[]>(()=>project.value?.brands.filter((b:Row)=>b.role==='competitor'&&b.status!=='merged')||[])
const active=computed(()=>project.value?.runs.find((r:Row)=>r.id===project.value?.active_run_id))
const readOnly=computed(()=>!!project.value?.archived_at)
const enabled=computed<Row[]>(()=>project.value?.questions.filter((q:Row)=>q.enabled)||[])
const title=computed(()=>dialog.value)
function tri(v:string){return v==='yes'?'是':v==='no'?'否':'未知'}
let timer:number,version=0
function notify(e:unknown){error.value=e instanceof Error?e.message:String(e)}
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 error.value='';busy.value=true
 try{await fn()}catch(e){notify(e)}finally{busy.value=false}
}
async function load(initial=false){
 const n=++version
 const [config,data]=await Promise.all([api('/capabilities'),api(pid.value?base.value:'/projects')])
 if(n!==version)return
 caps.value=config
 if(pid.value){
   const previous=project.value?.active_run_id
   project.value=data
   if(initial||!run.value||previous&&!data.active_run_id){
     run.value=data.runs.find((r:Row)=>['partial','succeeded'].includes(r.status))?.id||0
   }
   if(initial&&(route.query.questions==='1'||(!data.questions.length&&!data.archived_at)))tab.value=1
 }else projects.value=data
}
async function init(){
 loading.value=true;error.value='';dialog.value='';tab.value=0;project.value=undefined;run.value=0
 try{await load(true)}catch(e){notify(e)}finally{loading.value=false}
}
watch(pid,init,{immediate:true})
onMounted(()=>{
 document.title='品牌监测 · GEO Scope'
 timer=window.setInterval(async()=>{
 if(document.hidden||busy.value||loading.value)return
 try{
 if(active.value||(!pid.value&&projects.value.some(x=>x.active_run_id)))await load()
 else if(!caps.value.worker)caps.value=await api('/capabilities')
 }catch(e){notify(e)}
 },2200)
})
onBeforeUnmount(()=>{clearInterval(timer);document.title='AI 可见性检测 · GEO Scope'})
function open(name:string){error.value='';preview.value=undefined;dialog.value=name}
async function saved(){dialog.value='';await load()}
function editProject(){
 const p=project.value,b=p?.brands[0]
 form.value=p?{name:p.name,category:p.category,brand:b.name,domain:b.domain,aliases:b.aliases.join('，'),models:p.models.map((m:Row)=>m.model_id),revision:p.revision}:
 {name:'',brand:'',domain:'',aliases:'',category:'',models:caps.value.models.filter((m:Row)=>m.available).slice(0,1).map((m:Row)=>m.model_id)}
 open(p?'编辑项目':'新建项目')
}
function saveProject(){act(async()=>{
 const out=await api(pid.value?base.value:'/projects',{...form.value,aliases:aliases(form.value.aliases)},pid.value?'PATCH':'POST')
 if(pid.value)await saved()
 else await router.push('/monitoring/'+out.id)
})}
function ask(text:string,fn:()=>Promise<void>){statement.value=text;confirmAction.value=fn;open('确认操作')}
function archive(){ask('归档后只能查看历史记录，不能再执行任务。',async()=>{await api(base.value+'/archive',{});await router.push('/monitoring')})}
function bulk(dry:boolean){act(async()=>{
 const data=await api(base.value+'/questions/import',{lines:lines.value.split(/\r?\n/),dry_run:dry})
 if(dry)preview.value=data
 else {lines.value='';await saved()}
})}
function question(q:Row){act(async()=>{await api(base.value+'/questions/'+q.id,{body:q.body,enabled:!!q.enabled},'PATCH');await saved()})}
function editBrand(b:Row){form.value={...b,aliases:b.aliases.join('，')};target.value=0;open('管理竞品')}
function saveBrand(){act(async()=>{
 const b=form.value
 await api(base.value+'/brands/'+b.id,{name:b.name,domain:b.domain||'',aliases:aliases(b.aliases),status:b.status},'PATCH')
 await saved()
})}
function merge(){
 const id=form.value.id,t=target.value
 ask('合并后名称将成为目标品牌的别名，历史报告保持原样。此操作无法撤销。',async()=>{await api(base.value+'/brands/'+id+'/merge',{target_id:t});await saved()})
}
function newRun(){
 selection.value={revision:project.value!.revision,question_ids:enabled.value.map(q=>q.id),model_config_ids:project.value!.models.map((m:Row)=>m.id)}
 batchKey.value=crypto.randomUUID();open('新建检测')
}
function start(){act(async()=>{
 if(!preview.value){preview.value=await api(base.value+'/runs/preview',selection.value);return}
 await api(base.value+'/runs',selection.value,'POST',batchKey.value);tab.value=3;await saved()
})}
function cancel(id:number){ask('停止后续步骤，已发出的请求可能产生费用，已保存的回答将保留。',async()=>{await api('/runs/'+id+'/cancel',{});await saved()})}
function retry(r:Row){
 const key=crypto.randomUUID()
 ask('将创建修复批次，仅重新调用缺失步骤，可能再次计费。待核实 '+r.uncertain+' 项，已发出但无返回的调用也将重试。',async()=>{await api('/runs/'+r.id+'/retry',{},'POST',key);await saved()})
}
function inspect(i:number){act(async()=>{sample.value=await api('/items/'+i);open('样本详情')})}
function list(r:number){act(async()=>{sampleList.value=(await api('/runs/'+r+'/report')).items;open('批次样本')})}
function view(id:number){run.value=id;tab.value=0}
function gotoTab(n:number){tab.value=n;error.value=''}
</script>
<template>
<button class="help route-help" @click="open('使用指南')"><BookOpen/>使用指南</button>
<main class="monitor">
<div v-if="loading" class="empty">正在加载监测项目…</div>
<div class="error" v-if="error&&!dialog">{{error}} <button @click="init">重新加载</button></div>
<template v-if="!loading&&!pid">
<div class="heading"><div><h1>品牌监测</h1><p>跟踪品牌在 AI 回答中的曝光表现，与同类品牌对比。</p></div>
<button class="blue" @click="editProject"><Plus/>新建项目</button></div>
<div class="tools"><button v-for="(name,i) in ['监测项目','已归档']" :key="name" :class="{selected:archived===!!i}" @click="archived=!!i">{{name}} · {{projects.filter(p=>!!p.archived_at===!!i).length}}</button>
<span class="pulse" :class="{off:!caps.worker}">{{caps.worker?'后台在线':'后台离线'}}</span></div>
<div v-if="listed.length" class="projects">
<section v-for="p in listed" :key="p.id" class="project" @click="router.push('/monitoring/'+p.id)">
<div class="row"><strong class="initial">{{p.brand.slice(0,1)}}</strong><div><h3>{{p.name}}</h3><p>{{p.brand}} · {{p.domain}}</p></div><ChevronRight/></div>
<div class="tags"><em v-for="m in p.models?.split(',')" :key="m">{{m}}</em></div>
<div class="row"><span>{{p.question_count}} 个问题</span><span>{{states[p.last_status]||'尚未检测'}}</span></div>
<div class="row"><small>{{p.last_run?date(p.last_run):'创建于 '+date(p.created_at)}}</small><button>进入项目 <ArrowRight/></button></div>
</section></div>
<section v-else class="empty">
<div class="art"><ChartNoAxesColumn/><Activity/></div>
<h3>{{archived?'暂无归档项目':'建立你的第一个品牌监测项目'}}</h3>
<p v-if="!archived">配置品牌和模型，导入问题后批量检测。AI 会从回答中发现竞品。</p>
<button v-if="!archived" class="blue" @click="editProject"><Plus/>新建项目</button></section>
</template>
<template v-else-if="project">
<div class="crumb"><RouterLink to="/monitoring"><ArrowLeft/>监测项目</RouterLink><span class="pulse" :class="{off:!caps.worker}">{{caps.worker?'后台在线':'后台离线'}}</span></div>
<div class="heading"><div><h1>{{project.name}} <em v-if="readOnly">已归档</em></h1><p>{{project.brands[0].name}} · {{project.brands[0].domain}} · {{enabled.length}} 个启用问题 · {{project.models.length}} 个模型</p></div>
<div v-if="!readOnly" class="actions"><button title="归档项目" :disabled="!!active" @click="archive"><Archive/></button>
<button :disabled="!!active" @click="editProject"><Settings2/>编辑项目</button><button class="blue" :disabled="!!active||!enabled.length" @click="newRun"><Play/>新建检测</button></div></div>
<div v-if="!caps.worker" class="warn">后台进程离线，提交的任务将等待进程启动。</div>
<div v-if="active" class="live"><Activity/>批次 #{{active.id}} · {{states[active.status]}} · {{active.completed}} / {{active.total}} 已结束
<progress :value="active.completed" :max="active.total"/><button @click="tab=3">查看进度</button></div>
<div class="tabs"><button v-for="(t,i) in tabs" :key="t" :class="{selected:tab===i}" @click="gotoTab(i)"><component :is="icons[i]"/>{{t}}</button></div>
<template v-if="tab===0">
<RouterLink v-if="run" class="monNav" :to="'/diagnosis?project='+pid+'&batch='+run"><Activity/>诊断当前批次</RouterLink>
<Report v-if="run" :run="run" :project="project" @run="view" @inspect="inspect" @error="notify"/>
<section class="empty" v-else><ChartNoAxesColumn/><h3>{{active?'监测正在进行':'暂无监测报告'}}</h3><p>批次完成后将在这里展示品牌对比和趋势。</p>
<button v-if="!enabled.length" class="blue" @click="tab=1">前往问题库</button></section>
</template>
<section v-if="tab===1"><h2>问题库 · {{project.questions.length}} <button v-if="!readOnly" class="blue" @click="open('批量导入')"><Plus/>导入问题</button></h2>
<RouterLink v-if="!readOnly" class="monNav" :to="'/keywords?project='+pid"><WandSparkles/>挖掘新问题</RouterLink>
<div class="empty" v-if="!project.questions.length"><MessagesSquare/><h3>从用户可能提出的问题开始</h3><p>可一次粘贴多行，系统会检查重复内容和品牌词。</p><button v-if="!readOnly" class="blue" @click="open('批量导入')">批量导入</button></div>
<div v-else class="scroll"><table><thead><tr><th>检测问题</th><th>状态</th><th v-if="!readOnly">操作</th></tr></thead><tbody>
<tr v-for="q in project.questions" :key="q.id"><td class="wrap">{{q.body}}</td><td>{{q.enabled?'启用':'停用'}}</td><td v-if="!readOnly"><button @click="form={...q};open('编辑问题')">编辑</button><button @click="question({...q,enabled:!q.enabled})">{{q.enabled?'停用':'启用'}}</button></td></tr></tbody></table></div></section>
<section v-if="tab===2"><h2>自动发现的竞品 · {{competitors.length}}</h2><p>Agent 1002 根据原文自动加入同类品牌。补录官网、排除或合并将在下一批生效。</p>
<div v-if="!competitors.length" class="empty"><UsersRound/><h3>暂未发现竞品</h3></div>
<div v-else class="scroll"><table><thead><tr><th>竞品</th><th>官网</th><th>首次发现</th><th>状态</th><th>操作</th></tr></thead><tbody>
<tr v-for="b in competitors" :key="b.id"><td>{{b.name}}<small>{{b.aliases.join(' · ')}}</small></td><td>{{b.domain||'待补录'}}</td><td>{{date(b.created_at)}}</td><td>{{b.status==='active'?'监测中':'已排除'}}</td><td><button @click="inspect(b.first_item_id)">来源</button><button v-if="!readOnly" :disabled="!!active" @click="editBrand(b)">管理</button></td></tr></tbody></table></div></section>
<section v-if="tab===3"><h2>任务记录 · {{project.runs.length}} <button @click="act(()=>load())"><RefreshCw/>刷新</button></h2>
<div v-if="!project.runs.length" class="empty"><History/><h3>暂无任务</h3></div>
<div v-else class="scroll"><table><thead><tr><th>批次</th><th>提交时间</th><th>状态</th><th>进度</th><th>回答 / 异常</th><th>操作</th></tr></thead><tbody>
<tr v-for="r in project.runs" :key="r.id"><td>#{{r.id}}<small v-if="r.parent_run_id">修复 #{{r.parent_run_id}}</small></td><td>{{date(r.created_at)}}</td><td><em :class="r.status">{{states[r.status]}}</em></td><td>{{r.completed}} / {{r.total}}<small v-if="r.status==='running'">待采样 {{r.sampling}} · 待分析 {{r.total-r.completed-r.sampling}}</small></td><td>{{r.answered}} / {{r.failed}}</td>
<td><button @click="list(r.id)">样本</button><button v-if="['succeeded','partial'].includes(r.status)" @click="view(r.id)">报告</button>
<button v-if="['partial','failed'].includes(r.status)&&!readOnly" :disabled="!!active" @click="retry(r)">重试</button>
<button v-if="['queued','running'].includes(r.status)" @click="cancel(r.id)">取消</button></td></tr></tbody></table></div></section>
</template>
<ElDialog :model-value="!!dialog" @update:model-value="v=>{if(!v){dialog='';error=''}}" :title="title" width="min(610px,94vw)" :close-on-click-modal="false" destroy-on-close>
<div class="sheet">
<form v-if="['新建项目','编辑项目'].includes(dialog)" @submit.prevent="saveProject">
<label>项目名称<input required v-model.trim="form.name" maxlength="150" placeholder="例如：飞书品牌监测"></label>
<div class="fields"><label>主品牌<input required v-model.trim="form.brand" maxlength="100" placeholder="飞书"></label><label>业务品类（可选）<input v-model="form.category" placeholder="在线协作工具"></label></div>
<label>官网域名<input required v-model.trim="form.domain" placeholder="feishu.cn"></label>
<label>别名（可选）<input v-model="form.aliases" placeholder="多个别名用逗号分隔"></label>
<b>监测模型</b>
<div class="choices"><label v-for="m in caps.models" :key="m.model_id"><input type="checkbox" :value="m.model_id" :disabled="!m.available" v-model="form.models">{{m.label}} <small v-if="!m.available">未配密钥</small></label></div>
<button class="blue" :disabled="busy||!form.models.length">{{pid?'保存更改':'创建项目'}}</button>
</form>
<template v-if="dialog==='批量导入'">
<textarea rows="7" v-model="lines" @input="preview=undefined" placeholder="每行一个问题，最多 1000 行"></textarea>
<template v-if="preview"><p>可导入 {{preview.count}} 条，跳过 {{preview.rows.length-preview.count}} 条</p>
<div class="clip"><p v-for="(x,i) in preview.rows" :key="i"><em>{{x.reason||(x.prompted?'含品牌词':'可导入')}}</em> {{x.body}}</p></div></template>
<button class="blue" :disabled="busy||!lines.trim()||preview?.count===0" @click="bulk(!preview)">{{preview?'确认导入':'预览并去重'}}</button>
</template>
<template v-if="dialog==='编辑问题'"><textarea maxlength="4000" v-model="form.body"></textarea><button class="blue" @click="question(form)">保存问题</button></template>
<template v-if="dialog==='管理竞品'">
<label>竞品名称<input v-model="form.name"></label><label>官网域名<input v-model="form.domain" placeholder="未配置时不统计官网引用率"></label>
<label>别名<input v-model="form.aliases"></label><label>监测状态<select v-model="form.status"><option value="active">监测中</option><option value="excluded">排除</option></select></label>
<button class="blue" @click="saveBrand">保存竞品</button><hr>
<label>合并到<select v-model="target"><option :value="0">选择目标品牌</option><template v-for="b in project?.brands" :key="b.id"><option v-if="b.id!==form.id&&b.status==='active'" :value="b.id">{{b.name}}</option></template></select></label><button :disabled="!target" @click="merge">合并重复品牌</button></template>
<template v-if="dialog==='新建检测'">
<div v-if="!preview">
<b>选择模型</b><div class="choices"><label v-for="m in project?.models" :key="m.id"><input type="checkbox" v-model="selection.model_config_ids" :value="m.id">{{m.model_id}}</label></div>
<div class="row"><b>问题 · {{selection.question_ids.length}} / {{enabled.length}}</b><button @click="selection.question_ids=selection.question_ids.length?[]:enabled.map(q=>q.id)">{{selection.question_ids.length?'清空选择':'全部选中'}}</button></div>
<div class="clip"><label class="check" v-for="q in enabled" :key="q.id"><input type="checkbox" v-model="selection.question_ids" :value="q.id">{{q.body}}</label></div>
</div>
<div v-else><h3>{{preview.total}} 份回答 · 预计 {{preview.estimated_model_calls}} 次模型请求</h3>
<p>包含 {{preview.total}} 次平台采样及最多 {{preview.total*2}} 次 DeepSeek 分析。可能另计联网搜索费用。</p>
<p>问题发送到所选平台，品牌信息与回答发送到 DeepSeek。任务在后台执行，关闭页面不会取消。</p>
<button @click="preview=undefined">返回修改</button></div>
<p v-if="!caps.worker" class="warn">后台离线，任务将排队等待。</p>
<button class="blue" :disabled="busy||!selection.question_ids.length||!selection.model_config_ids.length" @click="start">{{preview?'确认并开始检测':'预览调用量'}}</button></template>
<template v-if="dialog==='确认操作'"><p>{{statement}}</p><button class="blue" :disabled="busy" @click="act(confirmAction!)">确认</button></template>
<div v-if="dialog==='批次样本'" class="clip"><button class="sampleRow" v-for="i in sampleList" :key="i.id" @click="inspect(i.id)">{{i.question}} · {{i.model}} · {{states[i.status]}} <ChevronRight/></button></div>
<div v-if="dialog==='样本详情'&&sample" class="proof">
<b>{{sample.question}}</b><p>{{sample.model.model_id}} · {{states[sample.status]}} · {{sample.answer?.search_status==='executed'?'已联网':'未确认联网'}}</p>
<details open><summary>原始回答</summary><article>{{sample.answer?.text||'暂无原始回答'}}</article></details>
<details><summary>来源与引用</summary><a v-for="s in sample.answer?.sources" :key="s.id" :href="s.url" target="_blank" rel="noreferrer">{{s.cited?'引用':'检索'}} · {{s.title}} · {{s.url}}</a></details>
<details v-for="(f,i) in sample.facts" :key="f.brand_id"><summary>{{sample.brands.find((b:Row)=>b.id===f.brand_id)?.name}} · 提及 {{tri(f.mention)}} · 引用 {{tri(f.citation)}} · {{f.rank_no?'第 '+f.rank_no+' 名':'无排名'}}</summary>
<p v-if="!f.evidence.length">未发现直接证据</p><template v-for="e in f.evidence" :key="e.id"><p v-if="e.quote">段落 {{e.paragraph}} · {{e.quote}}</p><a v-else :href="sample.answer.sources.find((s:Row)=>s.id===e.source_id)?.url" target="_blank" rel="noreferrer">官网来源 {{e.source_id}}</a></template></details>
<details v-if="sample.outputs['1001']" open><summary>Agent 1001 · 主品牌分析</summary><template v-for="(label,k) in {observations:'观察',hypotheses:'可能原因',actions:'验证建议'}" :key="k"><p v-for="v in sample.outputs['1001'][k]" :key="v">{{label}} · {{v}}</p></template></details>
<details open v-if="sample.outputs['1001']?.knowledge?.length"><summary>采样后知识对照 · 独立于曝光指标</summary><p v-for="v in sample.outputs['1001'].knowledge">{{v.text}} · {{v.comparison}} · {{v.source}} V{{v.version_id}}</p></details>
<details v-if="sample.outputs['1002']" open><summary>Agent 1002 · 竞品识别</summary><p v-for="e in sample.outputs['1002'].entities" :key="e.name">{{e.name}} · 第 {{e.paragraph}} 段 · {{e.quote}} {{e.alias_version?'· 已核验主品牌别名 V'+e.alias_version:''}}</p></details>
<p v-for="a in sample.attempts" :key="a.id">{{a.stage}} · {{a.error_code|| (a.ended_at?'成功':'处理中')}}</p></div>
<div v-if="dialog==='使用指南'"><h3>从问题到品牌表现</h3><p>新建项目，配置主品牌、官网和监测模型。密钥由本机后端提供。</p><p>在问题库按行粘贴问题，预览并导入。新建检测后先确认调用量，再开始任务。</p><p>1001 分析主品牌，1002 自动提取同类竞品。可在竞品库补录官网或排除误识别。已完成的报告保留原配置。</p><p>报告仅统计确认联网的对应有效样本。点击指标查看证据。关闭浏览器不影响执行，电脑和后台进程需保持运行。</p></div>
<div class="error" v-if="error">{{error}}</div>
</div>
</ElDialog>
</main>
</template>
