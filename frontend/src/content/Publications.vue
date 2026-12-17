<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {CalendarDays,List,ChevronLeft,ChevronRight,RefreshCw,Download,ExternalLink,Copy,Plus,Clock3} from 'lucide-vue-next'
import {request} from './request'

type Project={id:number,name:string,brand:string}
type Option={id:number,title:string,platform:string,revision:number}
type Task={id:number,article_id:number,title:string,platform:string,status:string,due_at:string,revision:number,
 variant_revision:number,variant_id:number,account_id:number|null,account_name:string,external_id:string,
 message:string,wake_at:string,url:string,published_at:string}
type Detail=Task&{creator:string,payload:{title:string,body_md:string,cards:{caption:string,output:string}[]},
 events:{action:string,status:string,created_at:string,detail:{message:string,external_id:string}}[]}
const names:Record<string,string>={zhihu:'知乎',xiaohongshu:'小红书'}
const statuses:Record<string,string>={queued:'已排期',waiting:'等待账号',expired:'预留过期',awaiting_confirmation:'待确认',
 submitting:'待人工提交',verifying:'等待公开',blocked:'平台受阻',unknown:'结果待核实',failed:'需重新准备',cancelled:'已取消',published:'已发布'}
const events:Record<string,string>={schedule:'创建计划',dispatch:'后台调度',reschedule:'重新排期',cancel:'取消计划',confirm:'确认图文与账号',
 submitted:'已在平台提交',blocked:'记录平台限制',unknown:'标记结果不明',not_sent:'确认未发并取消',retry:'原账号重试',verify:'人工核实公开作品'}
const before=['queued','waiting','expired','failed','awaiting_confirmation'],after=['submitting','verifying','unknown','blocked']
const route=useRoute(),router=useRouter()
const projects=ref<Project[]>([]),pid=ref(0),options=ref<Option[]>([]),tasks=ref<Task[]>([]),current=ref<Detail>()
const busy=ref(false),error=ref(''),notice=ref(''),calendar=ref(false),createOpen=ref(false),selected=ref(0)
const when=ref(''),move=ref(''),link=ref(''),posted=ref(''),note=ref(''),checked=ref(false),unpublished=ref(false)
const platform=ref(''),account=ref(''),state=ref(''),day=ref('')
const stamp=(ms:number)=>new Date(ms+28800000).toISOString().slice(0,16)
const local=(v:string)=>v?stamp(Date.parse(v+'Z')):''
const display=(v:string)=>local(v).replace('T',' ')
const utc=(v:string)=>v?v+':00+08:00':null
const month=ref(stamp(Date.now()).slice(0,7))
const days=computed(()=>{
 const d=Date.parse(month.value+'-01T00:00:00Z')
 const offset=(new Date(d).getUTCDay()+6)%7
 return Array.from({length:42},(_,i)=>new Date(d+(i-offset)*86400000).toISOString().slice(0,10))
})
function step(n:number){
 const d=new Date(month.value+'-01T00:00:00Z')
 d.setUTCMonth(d.getUTCMonth()+n);month.value=d.toISOString().slice(0,7);day.value=''
}
const query=computed(()=>'?project_id='+pid.value)
const filtered=computed(()=>tasks.value.filter(t=>(!platform.value||t.platform===platform.value)&&
 (!account.value||String(t.account_id)===account.value)&&(!state.value||state.value===t.status)))
const entries=computed(()=>filtered.value.filter(t=>!calendar.value||local(t.due_at).startsWith(day.value||month.value)))
const accounts=computed(()=>Array.from(new Map(tasks.value.filter(x=>x.account_id).map(x=>[x.account_id,x.account_name])).entries()))
const pending=computed(()=>tasks.value.filter(x=>['awaiting_confirmation','unknown','blocked','expired'].includes(x.status)).length)
let timer:number,seq=0,alive=true
function reset(){
 checked.value=false;unpublished.value=false;posted.value='';note.value='';link.value='';move.value=''
}
async function run(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value='';notice.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
async function open(id:number){
 const token=++seq
 const value=await request<Detail>('publications/'+id+query.value)
 if(!alive||token!==seq)return
 if(current.value?.id!==id||current.value?.revision!==value.revision)reset()
 current.value=value
 if(route.query.task!==String(id))await router.replace({path:'/publications',query:{project:pid.value,task:id}})
}
async function load(id=current.value?.id){
 if(!pid.value)return
 const token=++seq
 const [list,choices]=await Promise.all([request<Task[]>('publications'+query.value),request<Option[]>('publications/options'+query.value)])
 if(!alive||token!==seq)return
 tasks.value=list;options.value=choices
 if(!choices.some(x=>x.id===selected.value))selected.value=choices[0]?.id||0
 const target=list.find(t=>t.id===id)??list[0]
 if(target)await open(target.id)
 else current.value=undefined
}
function switchProject(event:Event){
 const id=Number((event.target as HTMLSelectElement).value)
 run(async()=>{
  ++seq;pid.value=id;current.value=undefined;tasks.value=[];options.value=[];platform.value='';state.value='';account.value='';day.value=''
  createOpen.value=false;when.value=''
  await router.replace({path:'/publications',query:{project:id}})
  await load()
 })
}
async function init(){
 projects.value=await request<Project[]>('projects')
 pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value[0]?.id||0
 const variant=Number(route.query.variant)
 selected.value=variant
 await load(Number(route.query.task))
 createOpen.value=!!variant||!tasks.value.length
 if(variant&&!options.value.some(x=>x.id===variant)){
  const t=tasks.value.find(x=>x.variant_id===variant)
  if(t){await open(t.id);createOpen.value=false}
  else{selected.value=0;error.value='该版本暂不可排期，请核对母稿与平台稿状态。'}
 }
}
onMounted(()=>{
 run(init)
 timer=window.setInterval(async()=>{
  if(busy.value||!pid.value||!tasks.value.some(t=>!['published','cancelled','failed','expired'].includes(t.status)))return
  const token=seq
  try{
   const list=await request<Task[]>('publications'+query.value)
   if(token!==seq||busy.value||!alive)return
   if(list.some(t=>!tasks.value.some(x=>x.id===t.id&&x.revision===t.revision)))await load()
  }catch{error.value='任务刷新失败，请检查服务连接'}
 },5000)
})
onUnmounted(()=>{alive=false;seq++;clearInterval(timer)})
function create(){
 const choice=options.value.find(x=>x.id===selected.value)
 if(!choice)return
 run(async()=>{
  const result=await request<{id:number}>('publications'+query.value,{variant_id:choice.id,revision:choice.revision,due_at:utc(when.value)})
  createOpen.value=false;when.value='';platform.value='';state.value='';account.value='';calendar.value=false
  await load(result.id);notice.value='已加入发布队列，到点后请在此核对账号。'
 })
}
function act(action:string){
 const t=current.value
 if(!t)return
 if(['cancel','not_sent','retry','verify','confirm'].includes(action)&&!confirm('确定执行「'+events[action]+'」？'))return
 run(async()=>{
  await request('publications/'+t.id+'/actions'+query.value,{action,revision:t.revision,account_id:t.account_id,
   checked:['not_sent','retry'].includes(action)?unpublished.value:checked.value,
   note:note.value,due_at:action==='reschedule'?utc(move.value):null,
   url:action==='verify'?link.value:'',published_at:action==='verify'?utc(posted.value):null})
  await load(t.id)
 })
}
async function copy(text:string,rich=false){
 try{
  if(rich){
   const doc=document.createElement('div')
   for(const line of text.split('\n')){
    const el=document.createElement(line.startsWith('## ')?'h2':'p')
    el.textContent=line.replace(/^## /,'').replaceAll('**','')
    doc.append(el)
   }
   await navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([text],{type:'text/plain'}),
    'text/html':new Blob([doc.innerHTML],{type:'text/html'})})])
  }else await navigator.clipboard.writeText(text)
  notice.value='已复制'
 }catch{error.value='无法访问剪贴板，请手动复制'}
}
</script>
<template>
<main class="publishing">
 <div class="row top">
  <div><h1>发布任务</h1><p>按北京时间排期，平台提交由你完成。</p></div>
  <select aria-label="监测项目" :value="pid" :disabled="busy" v-if="projects.length" @change="switchProject">
   <option v-for="p in projects" :value="p.id" :key="p.id">{{p.name}} · {{p.brand}}</option>
  </select>
  <button aria-label="刷新任务" :disabled="busy" @click="run(()=>pid?load():init())"><RefreshCw/></button>
  <button class="go" v-if="pid" @click="createOpen=!createOpen"><Plus/>新增计划</button>
 </div>
 <p v-if="error" role="alert">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p>
 <p v-if="!pid&&!busy">请先在 <RouterLink to="/monitoring">品牌监测</RouterLink> 创建项目。</p>
 <template v-if="pid">
  <form v-if="createOpen" @submit.prevent="create">
   <div class="row"><h2>安排发布</h2><button type="button" @click="createOpen=false">收起</button></div>
   <div class="row schedule" v-if="options.length">
    <label>已确认的平台稿<select v-model="selected" required><option v-for="x in options" :key="x.id" :value="x.id">{{names[x.platform]}} · V{{x.revision}} · {{x.title}}</option></select></label>
    <label>计划时间（留空立即准备）<input type="datetime-local" v-model="when"></label>
    <button class="go" :disabled="busy||!selected">加入队列</button>
   </div>
   <p v-else>暂无可排期稿件。请在 <RouterLink :to="{path:'/content',query:{project:pid}}">内容创作</RouterLink> 替换模拟底图、完成复审并确认平台稿。每篇母稿在同一平台仅安排一次。</p>
   <p>到点后系统从 <RouterLink :to="{path:'/accounts',query:{project:pid}}">发布账号池</RouterLink> 预留账号 10 分钟，超时需重新准备。</p>
  </form>
  <div class="row filters">
   <button :class="{selected:!calendar}" @click="calendar=false"><List/>任务列表</button>
   <button :class="{selected:calendar}" @click="calendar=true"><CalendarDays/>发布日历</button>
   <select v-model="platform" aria-label="平台"><option value="">全部平台</option><option v-for="(label,k) in names" :key="k" :value="k">{{label}}</option></select>
   <select v-model="account" aria-label="账号"><option value="">全部账号</option><option v-for="[id,name] in accounts" :key="String(id)" :value="String(id)">{{name}}</option></select>
   <select v-model="state" aria-label="任务状态"><option value="">全部状态</option><option v-for="(label,k) in statuses" :key="k" :value="k">{{label}}</option></select>
  </div>
  <section class="cal" v-if="calendar">
   <div class="row"><button aria-label="上月" @click="step(-1)"><ChevronLeft/></button><strong>{{month}}</strong><button aria-label="下月" @click="step(1)"><ChevronRight/></button>
    <button @click="day='';month=stamp(Date.now()).slice(0,7)">本月</button><button v-if="day" @click="day=''">清除日期</button>
   </div>
   <div class="days">
    <small v-for="s in '一二三四五六日'" :key="s">{{s}}</small>
    <button v-for="d in days" :key="d" :aria-label="d" :class="{muted:!d.startsWith(month),selected:day===d,today:d===stamp(Date.now()).slice(0,10)}" @click="day=day===d?'':d">
     {{Number(d.slice(-2))}}
     <span v-for="t in filtered.filter(x=>local(x.due_at).startsWith(d)).slice(0,3)" :key="t.id" :class="t.platform" :title="t.title">{{local(t.due_at).slice(-5)}} {{names[t.platform]}} · {{statuses[t.status]}}</span>
    </button>
   </div>
  </section>
  <div class="layout">
   <section class="queue">
    <h2><Clock3/>任务 {{entries.length}} <small v-if="pending">项目内 {{pending}} 项需处理</small></h2>
    <button v-for="t in entries" :key="t.id" :class="{selected:t.id===current?.id}" :disabled="busy" @click="run(()=>open(t.id))">
     <span>{{names[t.platform]}} · {{statuses[t.status]}}</span><strong>{{t.title}}</strong>
     <small>{{display(t.due_at)}} · {{t.account_name||'待分配'}}</small>
    </button>
    <p v-if="!entries.length">当前没有匹配的任务</p>
   </section>
   <section class="detail" v-if="current&&entries.some(x=>x.id===current?.id)">
    <div class="row"><h2>{{names[current.platform]}} · V{{current.variant_revision}}</h2><b>{{statuses[current.status]}}</b></div>
    <p>任务 #{{current.id}}　计划 {{display(current.due_at)}}　<RouterLink :to="{path:'/content',query:{project:pid,article:current.article_id}}">查看母稿</RouterLink></p>
    <p v-if="current.message" class="message">{{current.message}}</p>
    <div class="account" v-if="current.account_id">发布账号　<strong>{{current.account_name}}</strong> · {{current.external_id}}</div>
    <fieldset :disabled="busy">
     <details :open="current.status==='awaiting_confirmation'||current.status==='submitting'">
      <summary>{{current.payload.title}}</summary>
      <pre>{{current.payload.body_md}}</pre>
      <div class="images">
       <figure v-for="(c,i) in current.payload.cards" :key="i">
        <img :src="'/api/content/publications/'+current.id+'/images/'+i+query" :alt="c.caption">
        <figcaption>{{i?'02 正文插图':'01 封面'}} · {{c.caption}}</figcaption>
       </figure>
      </div>
     </details>
     <div v-if="['awaiting_confirmation','submitting'].includes(current.status)" class="row tools">
      <button @click="copy(current.payload.title)"><Copy/>复制标题</button><button @click="copy(current.payload.body_md)">复制正文</button>
      <button v-if="current.platform==='zhihu'" @click="copy(current.payload.body_md,true)">复制富文本</button>
      <a :href="'/api/content/publications/'+current.id+'/package'+query"><Download/>图文包</a>
     </div>
     <div v-if="current.status==='awaiting_confirmation'" class="box">
      <p>预留至 {{display(current.wake_at)}}。请核对账号、最终图文、使用权限与平台标识要求。</p>
      <label class="check"><input type="checkbox" v-model="checked">我已核对本次账号与图文</label>
      <button class="go" :disabled="!checked" @click="act('confirm')">确认并准备人工提交</button>
     </div>
     <div class="row" v-if="before.includes(current.status)">
      <template v-if="current.status!=='failed'">
       <input aria-label="改期时间" type="datetime-local" v-model="move">
       <button @click="act('reschedule')">{{move?'保存改期':'立即重新准备'}}</button>
      </template>
      <button @click="act('cancel')">取消计划</button>
     </div>
     <template v-if="after.includes(current.status)">
      <div v-if="current.status==='submitting'" class="box">
       <p>请在官方页面确认登录身份，手动提交并返回这里记录结果。请勿重复提交。</p>
       <div class="row"><a :href="current.creator" target="_blank" rel="noreferrer"><ExternalLink/>打开创作中心</a>
        <button class="go" @click="act('submitted')">已在平台提交</button></div>
      </div>
      <div class="box">
       <strong>核实公开作品</strong>
       <input aria-label="公开链接" placeholder="粘贴公开作品完整链接" v-model.trim="link">
       <label>实际发布时间（北京时间）<input type="datetime-local" v-model="posted"></label>
       <label class="check"><input type="checkbox" v-model="checked">我已打开公开链接，核对作者、账号、发布时间和图文一致</label>
       <button class="go" :disabled="!checked||!posted||!link" @click="act('verify')">确认已发布并轮转</button>
      </div>
      <details><summary>异常与未发布处理</summary>
       <input aria-label="异常原因" v-model.trim="note" maxlength="400" placeholder="填写原因或核验依据，请勿填写凭据">
       <div v-if="['submitting','verifying'].includes(current.status)" class="row">
        <button :disabled="!note" @click="act('unknown')">结果不明，暂停</button><button :disabled="!note" @click="act('blocked')">平台限制，暂停</button>
       </div>
       <label class="check"><input type="checkbox" v-model="unpublished">已核实平台未发布，且没有审核中的作品</label>
       <div class="row"><button :disabled="!unpublished||!note" @click="act('retry')">原账号重试</button><button :disabled="!unpublished||!note" @click="act('not_sent')">确认未发并取消</button></div>
      </details>
     </template>
     <div class="box" v-if="current.url"><a :href="current.url" target="_blank" rel="noreferrer"><ExternalLink/>查看公开作品</a> · {{display(current.published_at)}}</div>
     <details><summary>任务记录 · {{current.events.length}}</summary>
      <p v-for="(e,i) in current.events" :key="i">{{display(e.created_at)}}　{{events[e.action]}} · {{statuses[e.status]}} {{e.detail.message}}</p>
     </details>
    </fieldset>
   </section>
   <section class="empty" v-else><CalendarDays/><h2>发布工作台</h2><p>选择任务后，可查看图文、核对账号和登记发布结果。</p></section>
  </div>
 </template>
</main>
</template>
<style scoped>
@import "./publications.css";
</style>
