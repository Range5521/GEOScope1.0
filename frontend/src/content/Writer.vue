<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,watch} from 'vue'
import {ArrowUpRight,RefreshCw,BookOpen,Send} from 'lucide-vue-next'
import {request} from './request'
type Source={id?:number,title:string,url:string,origin:string,sample_id?:number,cited?:boolean,excerpt?:string}
type Job={id:number,topic:string,status:string,message:string,node:string,article_id:number,attempt:number,tokens:number,batch_id:number}
const props=defineProps<{pid:number,brandId:number,mode:string,article?:number,version?:number,title:string,topics:{id:number,body:string}[]}>()
const emit=defineEmits<{open:[id:number],refresh:[],back:[]}>()
const input=ref(''),audience=ref(''),keywords=ref(''),genre=ref('行业科普'),intensity=ref('L2'),web=ref(false)
const choices=ref<Source[]>([]),selected=ref(-1),preview=ref<Source>(),url=ref(''),excerpt=ref(''),rights=ref(false)
const jobs=ref<Job[]>([]),pending=ref(false),error=ref(''),info=ref(''),expanded=ref(false),limit=ref(5)
const semantic=ref(false)
const kb=ref<{space_id:number|null,count:number}>(),qid=ref<number|null>(null)
const lines=computed(()=>input.value.split('\n').map(x=>x.trim()).filter(Boolean))
const names:Record<string,string>={queued:'排队中',running:'生成中',paused:'待补充',failed:'失败',completed:'已保存',cancelled:'已取消'}
const active=computed(()=>jobs.value.some(j=>['queued','running'].includes(j.status)))
const refMode=computed(()=>props.mode==='reference')
const manual=computed(()=>props.mode==='manual')
const pid='?project_id='+props.pid
let timer:number,signature='',key='',serial=0
watch(()=>props.mode,()=>{
 error.value='';info.value='';rights.value=false
 if(manual.value)input.value=props.title
})
function reset(){preview.value=undefined;rights.value=false}
function pick(){
 reset();const s=choices.value[selected.value]
 url.value=s?.url||'';excerpt.value=''
}
function addTopic(){
 const topic=props.topics.find(t=>t.id===qid.value)
 if(topic)input.value=[...lines.value,topic.body].join('\n')
 qid.value=null
}
async function run(fn:()=>Promise<void>){
 pending.value=true;error.value='';info.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{pending.value=false}
}
async function loadSources(){
 const res=await request<{saved:Source[],candidates:Source[]}>('references'+pid)
 choices.value=[...res.saved,...res.candidates]
}
async function refresh(){
 const token=++serial
 const rows=await request<Job[]>('batches'+pid)
 if(token!==serial)return
 if(rows.some(x=>x.status==='completed'&&jobs.value.some(y=>x.id===y.id&&y.status!=='completed')))emit('refresh')
 jobs.value=rows
}
async function init(){
 await Promise.all([refresh(),loadSources(),request<{space_id:number,count:number}>('knowledge'+pid).then(x=>kb.value=x)])
}
onMounted(()=>{
 run(init)
 timer=window.setInterval(()=>{if(active.value)refresh().catch(e=>error.value=e.message)},3500)
})
onUnmounted(()=>clearInterval(timer))
function read(){
 run(async()=>{
  reset()
  const s=choices.value[selected.value]
  const id=(!excerpt.value&&s?.id)|| (await request<{id:number}>('references',{
   project_id:props.pid,origin:s?.origin||'manual',sample_id:s?.sample_id,title:s?.title||url.value.slice(0,300)||'粘贴文章',
   url:url.value,excerpt:excerpt.value,cited:s?.cited
  })).id
  preview.value=await request<Source>('references/'+id+pid)
 })
}
function submit(){
 const items=lines.value.map(topic=>({mode:props.mode,topic,audience:audience.value,keywords:keywords.value,
  genre:genre.value,intensity:intensity.value,allow_web:web.value,semantic:semantic.value,
  question_id:props.topics.find(t=>t.body===topic)?.id,
  ...(manual.value?{article_id:props.article,version_id:props.version}:{}),
  ...(refMode.value?{reference_id:preview.value?.id,rights_confirmed:rights.value}:{})}))
 const data={project_id:props.pid,brand_id:props.brandId,items}
 run(async()=>{
  if(signature!==JSON.stringify(data)){signature=JSON.stringify(data);key=crypto.randomUUID()}
  const result=await request<{batch_id:number}>('batches',data,key)
  signature='';expanded.value=true;limit.value=Math.max(5,items.length)
  info.value='批次 #'+result.batch_id+' 已提交，关闭页面后仍可继续。'
  input.value='';await refresh()
 })
}
function change(j:Job,resume:boolean){
 const supplement=resume?prompt('可补充写作要求。品牌事实请先在知识库发布。继续会重新调用模型，可能产生费用。',''): ''
 if(supplement===null||(!resume&&!confirm('取消此任务？已发出的模型调用仍可能计费。')))return
 run(async()=>{
  await request('tasks/'+j.id+(resume?'/resume':'/cancel')+pid,{attempt:j.attempt,supplement})
  await refresh()
 })
}
</script>
<template>
<div class="writer">
 <div v-if="mode" class="form">
  <div class="line"><strong>Agent 1007 · {{manual?'润色为新稿':refMode?'竞品参考改写':'知识库生成'}}</strong>
   <button @click="emit('back')">返回手动创作</button></div>
  <div class="kb" v-if="kb">
   <BookOpen/>{{kb.space_id?'知识库 #'+kb.space_id+' · '+kb.count+' 条可用证据':'尚未绑定匹配主品牌的知识库'}}
   <RouterLink :to="kb.space_id?'/knowledge/'+kb.space_id+'/overview':'/knowledge'">查看知识库</RouterLink>
   <p v-if="!kb.count">请绑定品牌并发布允许模型使用的公开知识。缺少证据时任务会暂停。</p>
  </div>
  <fieldset :disabled="pending">
   <template v-if="refMode">
    <label>参考文章来源<select v-model="selected" @change="pick">
     <option :value="-1">输入公开网址或粘贴授权文章</option>
     <option v-for="(c,i) in choices" :key="i" :value="i">{{c.id?'已保存':'监测'}} · {{c.cited?'明确引用':c.cited===false?'搜索结果':'自选'}} · {{c.title}}</option>
    </select></label>
    <input v-model.trim="url" :readonly="selected>=0" placeholder="https://…" aria-label="参考网址" @input="reset">
    <textarea v-model="excerpt" maxlength="6000" placeholder="可粘贴获准使用的原文片段，最多 6000 字" aria-label="参考原文" @input="reset"/>
    <button class="light" @click="read" :disabled="!url&&!excerpt.trim()">保存并预览参考文章</button>
    <template v-if="preview">
     <blockquote>{{preview.excerpt}}</blockquote>
     <label class="check"><input type="checkbox" v-model="rights">我已核对文章归属，有权使用此片段并提交模型提炼角度</label>
    </template>
   </template>
   <select v-if="topics.length" v-model="qid" @change="addTopic" aria-label="添加监测问题">
    <option :value="null">从监测问题添加选题</option><option v-for="q in topics" :key="q.id" :value="q.id">{{q.body}}</option>
   </select>
   <label>写作选题 · 每行一篇，最多 10 篇<textarea v-model="input" placeholder="例如，设备巡检时需要记录哪些信息？"/></label>
   <div class="pair">
    <label>文章类型<select v-model="genre"><option v-for="g in ['行业科普','品牌介绍','产品推荐','产品对比','使用教程','解决方案','FAQ','案例']" :key="g">{{g}}</option></select></label>
    <label>营销强度<select v-model="intensity"><option v-for="(x,i) in ['客观信息','自然带出品牌','突出优势','行动引导']" :key="x" :value="'L'+(i+1)">L{{i+1}} · {{x}}</option></select></label>
    <label>目标读者<input v-model="audience" maxlength="150" placeholder="选填"></label>
    <label>关键词<input v-model="keywords" maxlength="200" placeholder="选填"></label>
   </div>
   <label class="check"><input type="checkbox" v-model="web">缺少关键信息时联网搜索</label>
   <label class="check"><input type="checkbox" v-model="semantic">同时使用 Milvus 语义检索（可能将选题发送至千问向量服务）</label>
   <p>选题、可用知识{{manual?'和已保存原稿':refMode?'和已确认片段':''}}会发送给 DeepSeek。每篇预计 {{(refMode?3:2)+(web?'–'+(refMode?7:6):'')}} 次模型调用，生成结果单独保存为草稿。</p>
   <button class="send" @click="submit" :disabled="!lines.length||lines.length>10||lines.some(l=>l.length>500)||(refMode&&(!preview||!rights))||(manual&&!version)"><Send/>{{pending?'处理中…':'生成 '+lines.length+' 篇草稿'}}</button>
  </fieldset>
 </div>
 <p role="alert" v-if="error">{{error}} <button @click="run(init)">刷新</button></p>
 <p role="status" v-if="info">{{info}}</p>
 <div class="tasks" v-if="jobs.length">
  <div class="line"><button @click="expanded=!expanded">最近生成任务 · {{jobs.length}}　{{expanded?'收起':'展开'}}</button><button @click="run(refresh)" aria-label="刷新任务"><RefreshCw/></button></div>
  <template v-if="expanded">
   <div class="job" v-for="j in jobs.slice(0,limit)" :key="j.id">
    <strong>#{{j.batch_id}}　{{j.topic}}</strong>
    <div class="line"><small>{{names[j.status]}} · {{j.node}} · {{j.tokens}} tokens</small>
     <button v-if="j.article_id" @click="emit('open',j.article_id)">打开草稿<ArrowUpRight/></button>
     <template v-else-if="j.status!=='cancelled'">
      <button :disabled="pending" v-if="['paused','failed'].includes(j.status)" @click="change(j,true)">补充并继续</button>
      <button :disabled="pending" @click="change(j,false)">取消</button>
     </template>
    </div>
    <p v-if="j.message">{{j.message}}</p>
   </div>
   <button v-if="limit<jobs.length" @click="limit+=10">查看更多</button>
  </template>
 </div>
</div>
</template>
<style scoped>
.writer{font-size:14px;overflow-wrap:anywhere}
.form,.tasks,.writer>p{padding:18px 5%}
fieldset{display:grid;gap:14px;border:none;padding:0;margin:0;min-width:0}
.line,.kb{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.line>:first-child{margin-right:auto}
.kb{background:#f2f6ff;padding:12px;border-radius:8px;margin:16px 0;font-size:13px}
.writer button,.writer a{color:#2155d8;font-size:13px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}
label{display:grid;justify-content:stretch;gap:6px;margin:0;min-width:0}
select{appearance:auto;text-overflow:ellipsis}
.check{display:flex;justify-content:flex-start}
.check input{appearance:auto;width:16px;height:16px;flex:none}
.writer p,small{font-size:13px;color:#61738e;line-height:1.65;margin:0}
.writer [role=alert],.job p{color:#a4451c}
.writer .send,.light{padding:12px;background:#edf4ff;border-radius:8px;font-weight:600}
.writer .send{background:#255ff5;color:white;font-size:14px}
.writer button:disabled{opacity:.6;cursor:not-allowed}
.tasks,.job{border-top:1px solid var(--line)}
.job{margin-top:12px;padding-top:12px;line-height:1.9}
blockquote{max-height:170px;overflow:auto;background:#f7f9fc;margin:0;padding:12px;white-space:pre-wrap}
</style>
