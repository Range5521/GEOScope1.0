<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted} from 'vue'
import {useRoute} from 'vue-router'
import {ScanLine,ChartNoAxesColumn,WandSparkles,SlidersHorizontal,ListChecks,Import,Search,History} from 'lucide-vue-next'
import {api,date,states,type Row} from './monitoring/monitor'
const route=useRoute()
const projects=ref<Row[]>([]),runs=ref<Row[]>([]),run=ref<Row>(),pid=ref(0),rid=ref(0)
const category=ref(''),seeds=ref(''),mode=ref('natural'),count=ref(10)
const selected=ref<string[]>([]),edit=ref<Row>(),preview=ref<Row>(),error=ref(''),notice=ref(''),busy=ref(false),online=ref(false)
const base=computed(()=>'/keywords/projects/'+pid.value+'/runs')
const state=computed(()=>run.value?.state)
const active=computed(()=>['queued','running'].includes(run.value?.status))
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const labels:Row={...states,completed:'已完成',needs_review:'待复核'}
const intents:Row={explore:'需求探索',selection:'方案选型',comparison:'产品比较',purchase:'购买决策',usage:'使用场景'}
const rows=computed<Row[]>(()=>['accepted','review'].flatMap(group=>Object.entries<Row>(state.value?.[group]||{}).map(([id,v])=>({...v,id,group}))))
const available=computed(()=>rows.value.filter(x=>x.group==='accepted'&&!x.question_id).map(x=>x.id))
let timer:number
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value='';notice.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function refresh(){
 online.value=(await api('/capabilities')).worker
 if(rid.value){
  const data=await api(base.value+'/'+rid.value)
  run.value=data
  const old=runs.value.find(r=>r.id===rid.value)
  if(old)old.status=data.status
 }
}
async function openRun(id:number){
 run.value=undefined;rid.value=id;selected.value=[];edit.value=preview.value=undefined
 await refresh()
}
async function history(id=0){
 runs.value=await api(base.value)
 await openRun(id||runs.value[0]?.id||0)
}
async function change(){
 category.value=project.value?.category||'';seeds.value='';runs.value=[];run.value=undefined
 if(pid.value)await history()
}
onMounted(()=>{
 act(async()=>{
  projects.value=await api('/projects')
  pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value.find(p=>!p.archived_at)?.id||projects.value[0]?.id||0
  await change()
 })
 timer=window.setInterval(()=>{if(active.value&&!busy.value)act(refresh)},3500)
})
onUnmounted(()=>clearInterval(timer))
async function start(){
 const res=await api(base.value,{category:category.value,seeds:seeds.value,mode:mode.value,count:count.value},'POST',crypto.randomUUID())
 await history(res.id)
}
async function save(){
 const {id,keyword,question}=edit.value!
 await api(base.value+'/'+rid.value+'/items/'+id,{keyword,question,version:run.value!.version},'PATCH')
 await openRun(rid.value)
 notice.value='修改已保存，请重新勾选要导入的问题。'
}
async function transfer(dry:boolean){
 const res=await api(base.value+'/'+rid.value+'/import',{ids:selected.value,version:run.value!.version,dry_run:dry})
 if(dry)preview.value=res
 else{await openRun(rid.value);notice.value='已新增 '+res.count+' 个监测问题，尚未启动检测。'}
}
</script>
<template>

<main>
<div class="heading"><div><h1>智能关键词挖掘</h1><p>从品牌和竞品出发，发现用户会向 AI 提出的真实需求</p></div>
<RouterLink class="reset" :to="pid?'/monitoring/'+pid+'?questions=1':'/monitoring'">{{pid?'查看问题库':'创建监测项目'}} →</RouterLink></div>
<div v-if="error" role="alert">{{error}} <button @click="act(()=>history(rid))">刷新</button></div>
<div class="layout">
<section>
<h2><SlidersHorizontal/>挖掘配置</h2>
<form @submit.prevent="act(start)">
<label for="project">监测项目</label>
<select id="project" v-model="pid" :disabled="busy" @change="act(change)"><option v-for="p in projects" :value="p.id">{{p.name}} {{p.archived_at?'· 已归档':''}}</option></select>
<p v-if="project">{{project.brand}} · {{project.domain}}</p><p v-else>请先创建监测项目</p>
<fieldset :disabled="busy||!pid||!!project?.archived_at">
<label for="cat">业务品类</label><input id="cat" v-model.trim="category" required maxlength="150" placeholder="例如，企业协作文档"/>
<label for="seeds">种子词 <small>可选</small></label><textarea id="seeds" v-model="seeds" maxlength="500" placeholder="输入关键词，用逗号或换行分隔"/>
<label>问题类型</label><div class="platforms"><button type="button" :aria-pressed="mode==='natural'" @click="mode='natural'">自然曝光</button><button type="button" :aria-pressed="mode==='targeted'" @click="mode='targeted'">品牌定向</button></div>
<label for="count">生成数量 <small>每词一问 · 1 至 30 组</small></label><input id="count" type="number" v-model="count" min="1" max="30" required/>
<button class="primary" :disabled="runs.some(r=>['queued','running'].includes(r.status))"><WandSparkles/>开始挖掘</button>
<p>DeepSeek 按用量计费，最多 3 轮、6 次调用。提交后可关闭页面。</p>
</fieldset>
</form>
</section>
<section class="results">
<h2><ListChecks/>挖掘结果 <History style="margin-left:auto" v-if="runs.length"/><select aria-label="生成历史" v-if="runs.length" v-model="rid" :disabled="busy" @change="act(()=>openRun(rid))"><option v-for="r in runs" :value="r.id">{{date(r.created_at)}} · {{labels[r.status]}}</option></select></h2>
<div v-if="!state" class="empty"><Search/><h3>等待挖掘</h3><p>选择项目并提交后，在这里审核问题、编辑并批量导入。</p></div>
<div v-else class="body">
<strong>{{labels[run!.status]}} · {{state.context.category}} · {{state.context.mode==='natural'?'自然曝光':'品牌定向'}}</strong>
<p>第 {{state.round}} 轮 · 通过 {{Object.keys(state.accepted).length}} / {{state.context.count}} · {{state.tokens}} Tokens</p>
<details v-if="state.context.knowledge?.topics?.length"><summary>本次参考的已核验场景与功能</summary><p v-for="topic in state.context.knowledge.topics">{{topic}}</p></details>
<p>种子词：{{state.context.seeds||'未指定'}}　月搜索量：暂无数据</p>
<p v-if="active">{{online?'后台处理中，结果将自动更新…':'后台 Worker 离线，请启动项目服务。'}}</p>
<p v-if="state.error" role="alert">{{state.error}}</p>
<details v-if="state.history.length"><summary>查看逐轮审核记录</summary><div v-for="(h,i) of state.history"><b>第 {{Number(i)+1}} 轮</b><p v-for="(d,k) in h.decisions">{{k}} · {{h.items[k]?.keyword}} · {{({accept:'通过',review:'待复核',revise:'修订',replace:'重写'} as Row)[d.decision]}} · {{d.action}}</p></div></details>
<p class="ready" v-if="notice">{{notice}}</p>
<fieldset :disabled="busy||active||!!project?.archived_at">
<div class="tools" v-if="available.length&&!edit&&!preview">
<button @click="selected=selected.length===available.length?[]:[...available]">{{selected.length===available.length?'取消全选':'全选可导入项'}}</button>
<button class="primary" :disabled="!selected.length" @click="act(()=>transfer(true))"><Import/>预览导入 ({{selected.length}})</button></div>
<div v-if="preview" class="preview"><b>预计新增 {{preview.count}} 条</b><p v-for="x of preview.rows">{{x.reason||'新增'}} · {{x.prompted?'含品牌 · ':''}}{{x.body}}</p>
<div class="tools"><button @click="preview=undefined">返回</button><button class="primary" :disabled="!preview.count" @click="act(()=>transfer(false))">确认导入</button></div></div>
<article v-else v-for="x in rows" :key="x.id">
<template v-if="edit?.id===x.id"><input aria-label="关键词" maxlength="80" v-model="edit!.keyword"/><textarea aria-label="问题" maxlength="300" v-model="edit!.question"/><div class="tools"><button @click="edit=undefined">取消</button><button class="primary" @click="act(save)">人工确认并保存</button></div></template>
<template v-else><div class="bar"><input type="checkbox" :aria-label="x.keyword||x.id" v-model="selected" :disabled="!available.includes(x.id)" :value="x.id"/><strong>{{x.keyword||'缺失内容'}}</strong><small>{{intents[x.intent]}}</small><span>{{x.question_id?'已导入':x.group==='review'?'待复核':x.edited?'已编辑':x.score+' 分'}}</span><button v-if="!x.question_id&&!edit" class="link" @click="edit={keyword:'',question:'',...x}">编辑</button></div>
<p class="question">{{x.question}}</p><p>{{x.reason}} {{x.action}}</p></template>
</article>
</fieldset>
</div></section></div></main>
</template>
<style scoped>
.navitem{margin-left:24px}
.layout{grid-template-columns:340px minmax(0,1fr);align-items:start}
label:first-child{margin-top:0}
select{appearance:auto}
h2 select{width:auto;max-width:65%;font-weight:400;height:34px}
.body{padding:22px;overflow-wrap:anywhere}
.body p,form p,details{font-size:13px}
.empty{text-align:center;padding:125px 24px}
.empty svg{width:74px;height:74px;color:var(--blue);padding:20px;background:#edf3ff;border-radius:24px;margin-bottom:18px}
details,.preview{background:#f5f8ff;margin:16px 0;padding:14px;border-radius:10px}
summary{color:var(--blue);cursor:pointer}
details div{margin-top:12px}
.tools,.bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.tools{justify-content:space-between;margin:16px 0;color:var(--blue)}
.tools .primary{width:auto;padding:0 15px;margin:0;height:36px;font-size:13px}
button:disabled{opacity:.5;cursor:default}
article{padding:18px 0;border-top:1px solid var(--line);background:white;border-radius:0;max-height:none;white-space:normal}
article textarea{margin-top:8px}
.bar span{margin-left:auto;color:#047865;font-size:13px}
.bar small{background:#edf3ff;color:#245de1;padding:3px 7px;border-radius:5px}
input[type=checkbox]{appearance:auto;width:16px;height:16px;padding:0;accent-color:var(--blue)}
article p{margin-left:26px}
article .question{color:#182439;font-size:15px}
[role=alert]{padding:12px;background:#fff2ed;color:#ad361e;margin-bottom:15px}
.reset{white-space:nowrap}
@media(max-width:850px){.results{min-height:240px}.empty{padding:48px 12px}.body,h2{padding:14px}.heading p{max-width:210px}}
</style>
