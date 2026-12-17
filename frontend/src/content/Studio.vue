<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {useRoute,useRouter,onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router'
import Writer from './Writer.vue'
import Review from './Review.vue'
import Variants from './Variants.vue'
const reviewEpoch=ref(0)
const variantEditing=ref(false)
import {BookOpen,ChevronDown,FileText,History,Library,PenLine,Plus,RotateCcw,Save,Search,Files,Check} from 'lucide-vue-next'

type Project={id:number,name:string,brand:string,brand_id:number}
type Topic={id:number,body:string}
type Summary={id:number,title:string,excerpt:string,revision:number,updated_at:string,status:string}
const states:Record<string,string>={draft:'草稿',reviewing:'审核中',manual:'待处理',passed:'待确认',approved:'已确认',returned:'已退回'}
const titleInput=ref<HTMLInputElement>(),bodyInput=ref<HTMLTextAreaElement>()
function locate(quote:string){
 const field=title.value.includes(quote)?titleInput.value:bodyInput.value
 if(!field)return
 const offset=field.value.indexOf(quote)
 if(offset<0)return
 field.focus()
 field.setSelectionRange(offset,offset+quote.length)
 field.scrollIntoView({block:'center'})
}
type Revision={id:number,title:string,revision:number,created_at:string,restored_revision:number|null}
type Trace={model:string,retrieval?:{hits?:number,notice?:string[]},claims:{quote:string,source:string}[],evidence:Record<string,{text?:string,title:string,url?:string,excerpt?:string,kind?:string}>}
type Detail={id:number,current_version_id:number,question_id:number|null,history:Revision[],generation?:Trace,version:{id:number,title:string,body_md:string,revision:number}}
const mode=ref('')
const route=useRoute(),router=useRouter()
const projects=ref<Project[]>([]),topics=ref<Topic[]>([]),items=ref<Summary[]>([])
const selected=computed(()=>projects.value.find(p=>p.id===Number(route.query.project)))
const aid=computed(()=>Number(route.query.article)||0)
const current=ref<Detail>(),title=ref(''),body=ref(''),question=ref<number|null>(null)
const busy=ref(false),loading=ref(true),error=ref(''),notice=ref(''),historyOpen=ref(false)
const total=ref(0),page=ref(1),search=ref(''),query=ref(''),listError=ref('')
const old=computed(()=>!!current.value&&current.value.version.id!==current.value.current_version_id)
const dirty=computed(()=>!old.value&&(title.value!==(current.value?.version.title??'')||body.value!==(current.value?.version.body_md??'')))
const locked=computed(()=>busy.value||loading.value)
const when=(date:string)=>new Date(date+'Z').toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
let seq=0,listSeq=0,lastPayload='',key=''
async function api<T>(path:string,body?:string):Promise<T>{
 const response=await fetch('/api/content/'+path,body?{method:'POST',body,headers:{'Content-Type':'application/json','Idempotency-Key':key}}:{})
 const data=await response.json().catch(()=>null)
 if(!response.ok||!data)throw new Error(data?.message||data?.detail||'服务暂不可用，请检查后端和数据库。')
 return data
}
function guard(){
 return !busy.value&&(!(dirty.value||variantEditing.value)||window.confirm('有未保存的内容，确定放弃修改吗？'))
}
onBeforeRouteLeave(guard)
onBeforeRouteUpdate(guard)
function unload(e:BeforeUnloadEvent){if(dirty.value||busy.value||variantEditing.value){e.preventDefault();e.returnValue=''}}
onMounted(()=>window.addEventListener('beforeunload',unload))
onUnmounted(()=>window.removeEventListener('beforeunload',unload))
function open(article?:number,project=selected.value?.id){
 return router.push({path:'/content',query:{project,article}})
}
function change(e:Event){
 const el=e.target as HTMLSelectElement,id=Number(el.value)
 el.value=String(selected.value?.id)
 open(undefined,id)
}
async function list(n=1){
 if(!selected.value)return
 const token=++listSeq
 listError.value=''
 try{
  const result=await api<{total:number,items:Summary[]}>(`articles?project_id=${selected.value.id}&page=${n}&q=${encodeURIComponent(query.value)}`)
  if(token===listSeq){total.value=result.total;items.value=result.items;page.value=n}
 }catch(e){if(token===listSeq)listError.value=(e as Error).message}
}
function fill(d?:Detail){
 current.value=d
 title.value=d?.version.title??''
 body.value=d?.version.body_md??''
 question.value=d?.question_id??null
}
async function load(){
 mode.value=''
 const token=++seq
 ++listSeq
 loading.value=true;error.value='';notice.value='';historyOpen.value=false
 fill();items.value=[];topics.value=[];total.value=0
 try{
  const all=await api<Project[]>('projects')
  if(token!==seq)return
  projects.value=all
  if(!all.length)return
  if(!route.query.project){await router.replace({path:'/content',query:{project:all[0].id}});return}
  if(!selected.value)throw new Error('项目不存在或已归档，请切换项目。')
  const pid=selected.value.id
  const [qs,d]=await Promise.all([api<Topic[]>('topics?project_id='+pid),
   aid.value?api<Detail>(`articles/${aid.value}?project_id=${pid}`):undefined,list(page.value)])
  if(token===seq){topics.value=qs;fill(d)}
 }catch(e){if(token===seq)error.value=(e as Error).message}
 finally{if(token===seq)loading.value=false}
}
watch(()=>route.fullPath,(_,prev)=>{
 if(!prev||new URL(prev,location.origin).searchParams.get('project')!==route.query.project){
  page.value=1;query.value='';search.value=''
 }
 load()
},{immediate:true})
function newDraft(){
 mode.value=''
 if(aid.value)return open()
 if(guard()){fill();error.value='';notice.value=''}
}
function chooseTopic(){
 const topic=topics.value.find(t=>t.id===question.value)
 if(topic&&!title.value.trim())title.value=topic.body.slice(0,200)
}
async function preview(id:number){
 if(!guard())return
 busy.value=true;error.value='';notice.value=''
 try{fill(await api<Detail>(`articles/${aid.value}?project_id=${selected.value!.id}&version_id=${id}`))}
 catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
async function save(){
 const p=selected.value,d=current.value
 if(!p||locked.value||(!d&&aid.value))return
 if(old.value&&!confirm('将此版本恢复为新的草稿版本，已有历史会保留。确定恢复吗？'))return
 const content={title:title.value,body_md:body.value}
 const path=d?`articles/${d.id}/versions?project_id=${p.id}`:'articles'
 const payload=JSON.stringify(d?{expected_version_id:d.current_version_id,...(old.value?{restore_version_id:d.version.id}:content)}:
  {project_id:p.id,brand_id:p.brand_id,question_id:question.value,...content})
 if(lastPayload!==path+payload){lastPayload=path+payload;key=crypto.randomUUID()}
 busy.value=true;error.value='';notice.value=''
 try{
  const result=await api<{article_id:number,version_id:number}>(path,payload)
  page.value=1;search.value='';query.value=''
  if(!d){
   fill();busy.value=false
   await open(result.article_id)
  }else{
   fill(await api<Detail>(`articles/${d.id}?project_id=${p.id}`))
   await list()
   notice.value='已保存为 V'+current.value!.version.revision
  }
  lastPayload=''
 }catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
</script>

<template>
<main class="studio">
 <div class="top">
  <div><h1>内容创作</h1><p>管理品牌稿件，记录每次修订。</p></div>
  <label v-if="projects.length" class="picker"><select aria-label="监测项目" :value="selected?.id" :disabled="locked" @change="change">
   <option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}} · {{p.brand}}</option>
  </select><ChevronDown/></label>
  <button class="primary" v-if="selected" :disabled="locked" @click="newDraft"><Plus/>新建稿件</button>
 </div>
 <div role="alert" v-if="error">{{error}} <button v-if="!dirty" @click="load">重试</button><button v-else-if="current" @click="guard()&&load()">重新打开</button></div>
 <div v-if="!projects.length" class="empty">{{loading?'正在读取监测项目…':error?'':'请先创建监测项目并设置主品牌。'}} <RouterLink v-if="!loading&&!error" to="/monitoring">前往品牌监测</RouterLink></div>
 <div v-else-if="selected" class="desk">
  <aside class="library">
   <div class="row"><Library/><strong>内容资产库</strong><span class="count">{{total}}</span></div>
   <form @submit.prevent="query=search;list()"><input type="search" v-model="search" placeholder="搜索标题" aria-label="搜索标题" maxlength="200" @search="query=search;list()"><button aria-label="搜索"><Search/></button></form>
   <p v-if="listError">{{listError}} <button @click="list()">重试</button></p>
   <div class="empty" v-else-if="!items.length"><Files/>{{loading?'加载中…':query?'没有匹配的标题':'还没有稿件'}}<p v-if="!query&&!loading">保存后可在这里继续编辑</p></div>
   <button class="entry" v-for="a in items" :key="a.id" :class="{active:a.id===aid}" @click="open(a.id)" :disabled="locked">
    <strong>{{a.title}}</strong><span>{{a.excerpt}}</span><small>{{states[a.status]||'草稿'}} · V{{a.revision}}　{{when(a.updated_at)}}</small>
   </button>
   <div class="pager" v-if="total>20"><button :disabled="page===1" @click="list(page-1)">上一页</button>{{page}} / {{Math.ceil(total/20)}}<button :disabled="page*20>=total" @click="list(page+1)">下一页</button></div>
  </aside>
  <section class="sheet" v-if="!loading&&(!aid||current)">
   <div class="bar">
    <button :class="{chosen:!mode}" @click="mode=''"><PenLine/>手动创作</button>
    <button :disabled="variantEditing" :class="{chosen:mode==='knowledge'}" @click="mode='knowledge'"><BookOpen/>知识库生成</button>
    <button :disabled="variantEditing" :class="{chosen:mode==='reference'}" @click="mode='reference'"><Files/>竞品改写</button>
    <button v-if="current&&!old" :class="{chosen:mode==='manual'}" :disabled="dirty||variantEditing" @click="mode='manual'">润色为新稿</button>
    <button v-if="current&&!mode" class="history" :aria-expanded="historyOpen" @click="historyOpen=!historyOpen"><History/>版本记录</button>
   </div>
   <Writer :key="selected.id" :pid="selected.id" :brand-id="selected.brand_id" :mode="mode" :topics="topics" :article="current?.id" :version="current?.current_version_id" :title="title" @back="mode=''" @open="id=>{mode='';open(id)}" @refresh="list()"/>
   <template v-if="!mode">
   <Review v-if="current" :key="current.version.id" :pid="selected.id" :vid="current.version.id" :old="old" :dirty="dirty"
    @refresh="reviewEpoch++;list(page)" @latest="guard()&&load()" @locate="locate"/>
   <Variants v-if="current&&!dirty" :key="'v'+current.version.id" :pid="selected.id" :vid="current.version.id" :refresh="reviewEpoch" @editing="variantEditing=$event"/>
   <div class="versions" v-if="current&&historyOpen">
    <button v-for="h in current.history" :key="h.id" :class="{active:h.id===current.version.id}" :disabled="locked" @click="preview(h.id)">
     V{{h.revision}} {{h.id===current.current_version_id?'· 当前':''}} {{h.restored_revision?'恢复自 V'+h.restored_revision:''}}　{{h.title}}　{{when(h.created_at)}}
    </button>
   </div>
   <div class="paper">
    <label v-if="!current" class="picker topic"><select v-model="question" aria-label="关联问题" :disabled="locked" @change="chooseTopic">
     <option :value="null">自由选题 · 可关联监测问题</option><option v-for="t in topics" :key="t.id" :value="t.id">{{t.body}}</option>
    </select><ChevronDown/></label>
    <div v-else class="row"><FileText/>{{selected.brand}} · {{old?'历史预览':'草稿'}} V{{current.version.revision}} <span v-if="question"> / {{topics.find(t=>t.id===question)?.body||'已停用的问题'}}</span></div>
    <input ref="titleInput" class="title" v-model="title" maxlength="200" placeholder="输入文章标题" aria-label="文章标题" :readonly="old||locked||variantEditing">
    <textarea ref="bodyInput" v-model="body" maxlength="100000" aria-label="正文" :readonly="old||locked||variantEditing" placeholder="从这里开始写作，或粘贴已有内容。支持 Markdown 原文。"></textarea>
   </div>
   <details class="sources" v-if="current?.generation&&!dirty">
    <summary>Agent 1007 · {{current.generation.model}} · 查看 {{current.generation.claims.length}} 处生成依据</summary>
    <p v-if="current.generation.retrieval?.hits!=null">向量命中 {{current.generation.retrieval.hits}} 条　{{current.generation.retrieval.notice?.join('，')}}</p>
    <div v-for="(c,i) in current.generation.claims" :key="i">
     <strong>{{c.quote}}</strong>
     <p>{{c.source}} · {{current.generation.evidence[c.source].title}}　{{current.generation.evidence[c.source].text}}</p>
     <p v-if="current.generation.evidence[c.source].kind">{{current.generation.evidence[c.source].kind}}</p>
     <a v-if="current.generation.evidence[c.source].url" :href="current.generation.evidence[c.source].url" target="_blank" rel="noreferrer">查看网页</a>
    </div>
   </details>
   <div class="actions">
    <span>{{body.length.toLocaleString()}} 字符</span>
    <span role="status">{{busy?'处理中…':old?'只读预览':dirty?'修改未保存':notice||(current?'已保存':'新草稿')}}</span>
    <button v-if="old&&current" :disabled="locked" @click="preview(current.current_version_id)">返回当前稿</button>
    <button v-if="old" class="primary" :disabled="locked" @click="save"><RotateCcw/>恢复此版本</button>
    <button v-else class="primary" :disabled="locked||!dirty||!title.trim()||!body.trim()" @click="save"><Check v-if="current&&!dirty"/><Save v-else/>保存草稿</button>
   </div>
   </template>
  </section>
  <div v-else class="empty">{{loading?'正在打开工作台…':'请在资产库中选择稿件，或新建稿件。'}}</div>
 </div>
</main>
</template>
<style scoped src="./studio.css"></style>
