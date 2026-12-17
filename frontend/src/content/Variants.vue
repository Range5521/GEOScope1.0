<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {Images,RefreshCw,Download,Upload,RotateCw,Copy,ChevronDown} from 'lucide-vue-next'
import {request} from './request'

type Platform='xiaohongshu'|'zhihu'
type Card={caption:string,prompt:string,mode:string,source?:string,output?:string,error?:string,task?:string}
type Draft={title:string,body_md:string,cards:Card[]}
type Item={id:number,platform:Platform,revision:number,stale:boolean,status:string,payload:Draft|null,
 report?:{score:number,summary:string,findings:{severity:string,reason:string,action:string}[]},job:{node:string,message?:string}}
type Listing={items:Item[],allowed:boolean,wan:boolean,limits:Record<Platform,[number,number]>}
const props=defineProps<{pid:number,vid:number,refresh:number}>()
const emit=defineEmits<{editing:[value:boolean]}>()
const names={xiaohongshu:'小红书笔记',zhihu:'知乎文章'}
const labels:Record<string,string>={queued:'排队中',running:'处理中',failed:'未完成',manual:'待修改',needs_images:'待配图',passed:'复审通过',approved:'已确认'}
const platforms:Platform[]=['xiaohongshu','zhihu']
const data=ref<Listing>(),expanded=ref(false),selected=ref(0),form=ref<Draft>(),targets=ref<Platform[]>([...platforms])
const info=ref(''),error=ref(''),busy=ref(false),mode=ref('demo')
const query='?project_id='+props.pid,base='versions/'+props.vid
const rows=computed(()=>data.value?.items??[])
const missing=computed(()=>platforms.filter(p=>!rows.value.some(x=>!x.stale&&x.platform===p)))
const active=computed(()=>rows.value.find(x=>x.id===selected.value))
const working=(x:Item)=>['queued','running'].includes(x.status)
const dirty=computed(()=>!!form.value&&JSON.stringify(form.value)!==JSON.stringify(active.value?.payload))
watch(dirty,value=>emit('editing',value))
const url=(x:Item,hash:string)=>'/api/content/variants/'+x.id+'/assets/'+hash+query
let timer:number,seq=0
function select(x:Item){
 if(dirty.value&&!confirm('切换平台将放弃未保存的修改，是否继续？'))return
 selected.value=x.id;form.value=x.payload?JSON.parse(JSON.stringify(x.payload)):undefined
 error.value='';info.value=''
}
async function load(force=false){
 const token=++seq
 const result=await request<Listing>(base+'/variants'+query)
 if(token!==seq)return
 const old=active.value,edited=dirty.value
 if(edited&&!force&&old&&result.items.find(x=>x.id===old.id)?.revision!==old.revision){
  error.value='平台稿已有新版，请复制保留修改后重新打开。'
  return
 }
 data.value=result
 const next=active.value||rows.value[0]
 if(next&&(force||old?.id!==next.id||old.revision!==next.revision&&!edited)){
  selected.value=next.id;form.value=next.payload?JSON.parse(JSON.stringify(next.payload)):undefined
 }
}
async function run(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;info.value='';error.value=''
 try{await fn();await load(true)}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
function submit(){
 const list=targets.value.filter(p=>missing.value.includes(p))
 if(mode.value==='wan'&&!confirm('将向万相提交 '+list.length*2+' 张图片的描述并产生费用，继续吗？'))return
 run(async()=>{
  const result=await request<{ids:number[]}>(base+'/adapt'+query,{targets:list,mode:mode.value})
  selected.value=result.ids[0]
 })
}
function act(operation:string,slot?:number,provider='demo'){
 const x=active.value!
 const payload:Record<string,unknown>={operation,revision:x.revision,slot,mode:provider}
 if(operation==='edit'){
  const d=form.value!
  payload.copy_text={title:d.title,body_md:d.body_md}
  payload.cards=d.cards.map(({caption,prompt})=>({caption,prompt}))
 }
 if(provider==='wan'&&operation!=='resume'&&!confirm('将提交图片描述至万相重新出图，可能产生费用，继续吗？'))return
 if(operation==='approve'&&!confirm('已核对图片内容、权利、AI 声明和文案，确认这版图文？不会直接发布。'))return
 run(async()=>{await request('variants/'+x.id+'/actions'+query,payload)})
}
function upload(event:Event,slot:number){
 const input=event.target as HTMLInputElement,f=input.files?.[0],x=active.value!
 input.value=''
 if(!f||!confirm('确认有权使用该底图，并替换当前图片？'))return
 run(async()=>{
  const body=new FormData();body.append('file',f)
  const r=await fetch('/api/content/variants/'+x.id+'/images/'+slot+query+'&revision='+x.revision,
   {method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body})
  if(!r.ok)throw Error((await r.json()).detail||'上传失败')
 })
}
async function copy(){
 try{await navigator.clipboard.writeText(form.value!.title+'\n\n'+form.value!.body_md);info.value='已复制标题和正文'}
 catch{error.value='无法访问剪贴板，请手动复制'}
}
function reload(){load().catch(e=>error.value=e.message)}
watch(()=>props.refresh,reload)
onMounted(()=>{reload();timer=window.setInterval(()=>{if(!busy.value&&rows.value.some(working))reload()},3000)})
onUnmounted(()=>{clearInterval(timer);seq++;emit('editing',false)})
</script>
<template>
<section class="variants" v-if="data?.allowed||rows.length||error">
 <div class="line">
  <button class="head" @click="expanded=!expanded" :aria-expanded="expanded"><Images/>平台适配与配图 <small>1009</small><span>{{rows.length?rows.length+' 份平台稿':'创建平台稿'}}</span><ChevronDown/></button>
  <button @click="reload" aria-label="刷新平台稿"><RefreshCw/></button>
 </div>
 <p v-if="error" class="alert">{{error}}</p>
 <div v-if="expanded&&data" class="panel">
  <div class="setup" v-if="data.allowed&&missing.length">
   <div class="line">
    <label v-for="p in missing" :key="p"><input type="checkbox" :value="p" v-model="targets">{{names[p]}}</label>
    <select v-model="mode" aria-label="配图方式">
     <option value="demo">本地模拟底图</option><option value="upload">稍后上传底图</option>
     <option value="wan" :disabled="!data.wan">万相生成{{data.wan?'':'（未配置）'}}</option>
    </select>
    <button class="action" @click="submit" :disabled="dirty||busy||!missing.some(p=>targets.includes(p))">开始适配</button>
   </div>
   <p>每个平台生成独立文案、封面和一张正文插图。适配和复审会调用文字模型。{{mode==='demo'?'模拟图仅供排版验收。':mode==='wan'?'每个平台另计两张万相图片费用。':'上传后自动复审。'}}</p>
  </div>
  <div class="line tabs">
   <button v-for="x in rows" :key="x.id" :class="{selected:x.id===selected}" @click="select(x)" :disabled="busy">
    {{names[x.platform]}} · {{x.stale?'旧版':labels[x.status]}} {{x.revision?'V'+x.revision:''}}
   </button>
  </div>
  <template v-if="active">
   <p v-if="active.stale" class="alert">母稿或知识已变更，此稿仅供查看。</p>
   <p v-if="working(active)">{{active.job.node}}，关闭页面后任务继续。</p>
   <p v-else-if="active.job.message" class="alert">{{active.job.message}}</p>
   <button v-if="!form&&active.status==='failed'&&!active.stale" @click="act('retry',undefined,mode)">重新适配</button>
   <fieldset v-if="form" :disabled="busy||working(active)||active.stale">
    <label>标题 · {{form.title.length}} / {{data.limits[active.platform][0]}}</label>
    <input aria-label="平台标题" v-model="form.title" :maxlength="data.limits[active.platform][0]">
    <label>正文 · {{form.body_md.length}} / {{data.limits[active.platform][1]}}</label>
    <textarea aria-label="平台正文" v-model="form.body_md" :maxlength="data.limits[active.platform][1]"></textarea>
    <div class="grid">
     <div class="card" v-for="(c,i) in form.cards" :key="i">
      <div class="line"><b>{{i?'正文插图':'封面'}}</b><small>{{c.mode==='demo'?'模拟底图':c.mode==='wan'?'万相':'自有底图'}}</small>
       <a v-if="c.output" :href="url(active,c.output)" :download="active.platform+'-'+(i+1)+'.png'"><Download/>下载</a>
      </div>
      <a v-if="c.output" :href="url(active,c.output)" target="_blank" rel="noreferrer"><img :src="url(active,c.output)" :alt="c.caption"></a>
      <p v-if="c.error" class="alert">{{c.error}}</p>
      <label>叠加文字<input v-model="c.caption" maxlength="40" :aria-label="'图片文字'+i"></label>
      <details><summary>底图描述 · 下次重绘使用</summary><textarea v-model="c.prompt" maxlength="450"></textarea></details>
      <div class="line">
       <label class="file"><Upload/>替换底图<input type="file" :aria-label="'上传底图'+i" accept="image/png,image/jpeg,image/webp" :disabled="dirty" @change="upload($event,i)"></label>
       <button v-if="data.wan" :disabled="dirty" @click="act('regenerate',i,'wan')"><RotateCw/>万相重绘</button>
       <button v-if="c.task&&!c.output" :disabled="dirty" @click="act('resume',i,'wan')">续查</button>
      </div>
     </div>
    </div>
    <p v-if="dirty">尚未保存。修改叠加文字只在本地重新排版，保存后重新审核。 <button @click="select(active)">放弃修改</button></p>
    <div v-else-if="active.report" class="report">
     <strong>1008 图文复审 · {{active.report.score}} 分</strong>
     <p>{{active.report.summary}}</p>
     <p v-for="(f,i) in active.report.findings" :key="i">{{f.severity}} · {{f.reason}} {{f.action}}</p>
    </div>
    <p>请人工核对底图内容和使用权限。自动审核覆盖标题、正文和叠加文字。</p>
    <div class="line">
     <button class="action" v-if="dirty" @click="act('edit')">保存并复审</button>
     <button v-if="!dirty&&active.status==='passed'&&!form.cards.some(c=>c.mode==='demo')" class="action" @click="act('approve')">确认平台稿</button>
     <RouterLink v-if="!dirty&&!active.stale&&active.status==='approved'" :to="{path:'/publications',query:{project:pid,variant:active.id}}">安排发布</RouterLink>
     <button v-if="!dirty&&form.cards.every(c=>c.output)&&active.status!=='approved'" @click="act('review')">重新审核</button>
     <button @click="copy"><Copy/>复制文案</button>{{info}}
    </div>
   </fieldset>
  </template>
 </div>
</section>
</template>
<style scoped>
.variants{padding:14px 5%;border-bottom:1px solid var(--line);font-size:13px;overflow-wrap:anywhere}
.line,.line label,.line a{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.variants>.line{justify-content:space-between}
.head{font-weight:650;flex-wrap:wrap}
small,p{color:#677993;font-size:12px;line-height:1.65}
.head span,.selected{background:#ecf3ff;color:#2257cc}
.head span{padding:3px 9px;border-radius:5px}
.panel,fieldset,.card{display:grid;gap:12px;min-width:0;grid-template-columns:minmax(0,1fr)}
.panel{padding:14px 0 2px}
.setup,.report{padding:14px;border-radius:10px;background:#f4f7fc}
.setup .line{margin-bottom:10px;gap:15px}
label{margin:0;display:grid;justify-content:stretch;gap:5px}
input[type=checkbox]{width:15px;height:15px;appearance:auto}
select{width:auto;appearance:auto;height:34px}
.tabs button,.action{padding:8px 12px;border-radius:8px}
.action{background:#225ae8;color:white}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr))}
.card{padding:12px;border:1px solid var(--line);border-radius:10px;align-content:start}
.card a{color:#2756bd;text-decoration:none;margin-left:auto}
.card>a{margin:0;text-align:center;background:#f6f8fb}
img{max-width:100%;max-height:330px;vertical-align:middle}
textarea{height:200px}
.card textarea{height:96px}
summary,.file{cursor:pointer}
.file{position:relative;color:#255ff5}
.file input{position:absolute;inset:0;opacity:0;height:100%;cursor:pointer}
.alert{color:#ad4117}
button:disabled{opacity:.55;cursor:not-allowed}
</style>
