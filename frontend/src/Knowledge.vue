<script setup lang="ts">
import {computed,onMounted,ref,onUnmounted} from 'vue'
import {Activity,BookOpen,ChartNoAxesColumn,FileUp,FolderOpen,Link2,Plus,ScanLine,WandSparkles,Download} from 'lucide-vue-next'
import {api,date,type Row} from './monitoring/monitor'
import {useRoute,useRouter} from 'vue-router'
import Workspace from './Workspace.vue'
import Ingest from './Ingest.vue'
const route=useRoute(),router=useRouter()
const pages:Row={overview:'知识库概览',documents:'资料管理',runs:'构建任务',entities:'知识管理',graph:'知识图谱',reviews:'人工审核中心',search:'检索与问答'}
const page=String(route.params.page||'overview')
const data=ref<Row>()
let disposed=false
onUnmounted(()=>{disposed=true})
function go(id:number,p=page){if(!disposed)router.replace({path:'/knowledge/'+id+'/'+p,query:{}})}
async function refresh(){
 data.value=await request(base.value+'/workspace')
 window.dispatchEvent(new Event('geo-review'))
}
const selected=ref<number[]>([])
const root='/api/v1/knowledge'
const spaces=ref<Row[]>([]),projects=ref<Row[]>([]),docs=ref<Row[]>([]),health=ref<Row>({})
const sid=ref(Number(route.params.spaceId)||0),busy=ref(false),creating=ref(false),name=ref(''),brand=ref(''),error=ref(''),notice=ref('')
const space=computed(()=>spaces.value.find(s=>s.id===sid.value))
const base=computed(()=>'/spaces/'+sid.value)
const kinds:Row={file:'上传文件',text:'粘贴文本',website:'官网',url:'指定网址'}
const kind=ref('file'),title=ref(''),content=ref(''),files=ref<File[]>([]),visibility=ref('internal'),llm=ref(false),embed=ref(false)
const picker=ref<HTMLInputElement>(),versions=ref(false)
const latest=computed(()=>docs.value.filter((d,i,a)=>i===a.findIndex(v=>v.source_id===d.source_id)))
async function request(path:string,method='GET',body?:FormData|string){
 const headers=new Headers()
 if(method!=='GET')headers.set('Idempotency-Key',crypto.randomUUID())
 if(typeof body==='string')headers.set('Content-Type','application/json')
 const r=await fetch(root+path,{headers,method,body})
 if(!r.headers.get('content-type')?.includes('json'))throw Error('无法连接知识库服务')
 const data=await r.json()
 if(!r.ok)throw Error(data.detail||data.message||'请求失败')
 return data
}
async function act(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value=notice.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
function reset(){
 title.value=content.value='';files.value=[];visibility.value='internal';llm.value=embed.value=false
 if(picker.value)picker.value.value=''
}
async function select(){
 reset();docs.value=[];versions.value=false;selected.value=[]
 if(sid.value)docs.value=await request(base.value+'/documents')
}
async function load(){
 spaces.value=await request('/spaces')
 projects.value=await api('/projects')
 health.value=await request('/health')
 if(disposed)return
 if(!space.value&&spaces.value.length){
   const k=spaces.value.find(x=>x.id===Number(localStorage.getItem('geo.space')))?.id||spaces.value[0].id
   await router.replace({path:'/knowledge/'+k+'/'+page,query:sid.value?{}:route.query});return
 }
 if(space.value&&!route.params.page){go(sid.value);return}
 if(space.value)localStorage.setItem('geo.space',String(sid.value))
 creating.value=!space.value
 await select()
 if(space.value)await refresh()
}
async function create(){
 const r=await request('/spaces','POST',JSON.stringify({name:name.value,brand:brand.value}))
 go(r.id,'documents')
}
async function bind(id:number,linked:boolean){
 if(linked&&!confirm('解除关联后，资料和历史版本仍会保留。确认解绑？'))return
 await request(base.value+'/projects/'+id,linked?'DELETE':'PUT')
 spaces.value=await request('/spaces')
}
function pick(e:Event){files.value=Array.from((e.target as HTMLInputElement).files||[])}
async function upload(){
 const uploaded:number[]=[]
 let added=0,duplicates=0
 const uploads=kind.value==='file'?files.value:[undefined]
 if(!uploads.length)throw Error('请选择文件')
 try{
  for(const file of uploads){
   const data=new FormData()
   if(file){
    if(file.size>25*1024*1024)throw Error(file.name+' 超过 25 MB')
    data.append('file',file)
   }else{data.append('title',title.value);data.append('content',content.value)}
   data.append('kind',kind.value);data.append('visibility',visibility.value)
   data.append('allow_llm',String(llm.value));data.append('allow_embedding',String(embed.value))
   const result=await request(base.value+'/documents','POST',data)
   uploaded.push(result.id)
   if(result.duplicate)duplicates++;else added++
  }
  reset();selected.value=[...new Set(uploaded)];await refresh()
 }finally{
  notice.value='已新增 '+added+' 份资料版本，跳过重复 '+duplicates+' 份'
  docs.value=await request(base.value+'/documents')
 }
}
onMounted(()=>act(load))
</script>
<template>

<main class="kb">
<div class="heading"><div><h1>{{creating?'品牌知识工程':pages[page]}}</h1><p v-if="space">{{space.brand}}　/　品牌知识工程</p></div>
<button class="reset" v-if="space&&!creating" @click="creating=true" :disabled="busy"><Plus/>新建知识库</button></div>
<div class="alert" role="alert" v-if="error">{{error}} <button @click="act(load)">重新加载</button></div>
<section v-if="creating" class="setup">
<div class="intro"><div class="glyph"><BookOpen/></div><h2>{{spaces.length?'新建知识库':'创建第一个品牌知识库'}}</h2><p>为一个品牌集中保存资料，多个同品牌监测项目可以共用。</p>
<div class="steps"><span>01　填写品牌</span><span>02　添加原件</span><span>03　关联项目</span></div></div>
<form @submit.prevent="act(create)"><fieldset :disabled="busy">
<label for="name">知识库名称</label><input id="name" required maxlength="150" v-model.trim="name" placeholder="例如，青屿产品知识库"/>
<label for="brand">品牌名称</label><input id="brand" required maxlength="100" v-model.trim="brand" placeholder="填写监测项目的主品牌或别名"/>
<button class="primary">创建知识库</button><button type="button" v-if="space" @click="creating=false">取消</button>
</fieldset></form></section>
<template v-else-if="space">
<div class="bar"><select :value="sid" aria-label="切换知识库" :disabled="busy" @change="go(Number(($event.target as HTMLSelectElement).value))"><option v-for="s in spaces" :value="s.id">{{s.name}} · {{s.brand}}</option></select><span>已关联 {{space.projects.length}} 个项目</span></div>
<Workspace v-if="page!=='documents'&&data" :sid="sid" :page="page" :data="data" :docs="latest" :projects="projects.filter(p=>space?.projects.includes(p.id))" :request="request" :refresh="refresh"/>
<div class="grid" v-if="page==='documents'">
<aside><section><h2><FileUp/>添加资料</h2>
<form @submit.prevent="act(upload)"><fieldset :disabled="busy">
<div class="tabs"><button type="button" v-for="(label,k) in kinds" :class="{on:k===kind}" @click="kind=String(k);reset()">{{label}}</button></div>
<label class="drop" v-if="kind==='file'"><FileUp/><b>{{files.length?'已选 '+files.length+' 个文件':'点此选择文件，可多选'}}</b><small>PDF、Word、Excel、TXT、MD · 单份 25 MB</small>
<input ref="picker" type="file" required multiple accept=".pdf,.doc,.docx,.xls,.xlsx,.txt,.md" @change="pick"/></label>
<template v-else><label for="title">资料标题</label><input id="title" v-model.trim="title" :required="kind==='text'" maxlength="255"/>
<label for="content">{{kind==='text'?'资料正文':'公开网址'}}</label>
<textarea id="content" v-if="kind==='text'" v-model="content" required maxlength="500000"/>
<input id="content" v-else type="url" v-model.trim="content" required placeholder="https://" maxlength="2048"/></template>
<p>{{kind==='file'?'同名文件内容变化时自动保留新版本。':kind==='text'?'同名文本保留历史版本。':'保存后请勾选网址，手动发起采集。'}}</p>
<label for="scope">可见范围</label><select id="scope" v-model="visibility"><option value="internal">企业内部</option><option value="public">公开资料</option></select>
<label class="check"><input type="checkbox" v-model="llm"/>允许 DeepSeek 分析</label>
<label class="check"><input type="checkbox" v-model="embed"/>允许千问生成向量</label>
<p>授权用于后续知识构建。本次仅保存资料，不发给模型。</p>
<button class="primary">{{busy?'处理中…':'保存资料'}}</button>
</fieldset></form></section>
<section><h2><Link2/>关联监测项目</h2>
<div class="inner"><p v-if="!projects.length">暂无监测项目。</p><div class="bar" v-for="p in projects"><span>{{p.name}} · {{p.brand}}</span>
<button class="link" :disabled="busy||!!p.archived_at&&!space.projects.includes(p.id)" @click="act(()=>bind(p.id,space!.projects.includes(p.id)))">{{space.projects.includes(p.id)?'解绑':'关联'}}</button></div></div></section></aside>
<section><h2><FolderOpen/>资料库 · {{latest.length}}<button class="link" @click="versions=!versions;selected=[]">{{versions?'仅最新版本':'全部版本 ('+docs.length+')'}}</button></h2>
<Ingest v-if="docs.length" :key="sid" :sid="sid" :ids="selected" :docs="docs" :request="request" @clear="selected=[]"/>
<p v-if="notice" class="success">{{notice}}</p>
<div v-if="!docs.length" class="empty"><FolderOpen/><h3>尚未添加资料</h3><p>上传企业资料、粘贴文本或登记官网。</p></div>
<div class="entry" v-for="d in versions?docs:latest" :key="d.id">
<div class="bar"><label class="check"><input type="checkbox" v-model="selected" :value="d.id"/>{{d.title}}　<small>v{{d.version}}</small></label>
<a v-if="d.status==='stored'" :href="root+'/documents/'+d.id+'/original'"><Download/>原件</a><small v-else>网址已登记</small></div>
<p v-if="d.locator">{{d.locator}}</p>
<p>{{date(d.created_at)}} · {{d.visibility==='internal'?'内部':'公开'}} · {{d.allow_llm?'已授权 DeepSeek':'未授权 DeepSeek'}} · {{d.allow_embedding?'已授权千问':'未授权千问'}}</p>
<p v-if="data">{{data.runs.filter((r:Row)=>r.snapshot.documents.some((v:Row)=>v.id===d.id)).length}} 次构建 · <RouterLink :to="'/knowledge/'+sid+'/entities?doc='+d.id">{{data.items.filter((x:Row)=>x.document_id===d.id).length}} 条当前知识</RouterLink></p>
<details v-if="d.sha256"><summary>查看校验信息</summary>{{d.byte_count}} 字节 · SHA-256 {{d.sha256}}</details></div>
</section></div></template>
<p class="health" v-if="health.model">Milvus {{health.milvus?'在线':'离线'}}　·　{{health.model}}　·　{{health.dimensions}} 维　·　密钥{{health.configured?'已配置':'未配置'}}</p>
</main></template>
<style scoped>
.navitem{margin-left:24px}.kb{padding-bottom:40px;overflow-wrap:anywhere}
.setup,.grid{display:grid;grid-template-columns:1fr 1fr}
.setup{overflow:hidden}.setup form{padding:32px 9%}
.intro{padding:48px 9%;background:radial-gradient(#d8e5ff 1px,transparent 1px) 0 0/18px 18px,#eef4ff;display:flex;flex-direction:column;justify-content:center}
.intro h2{padding:0;border:none;font-size:22px;height:auto}
.glyph,.empty svg{display:grid;place-items:center;width:58px;height:58px;border-radius:15px;background:var(--blue);color:white;margin-bottom:24px}
.glyph svg{width:30px;height:30px}
.steps,.bar,.tabs,.check,.entry a{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.steps{margin-top:32px;color:#285ccd;font-weight:600;font-size:13px}
.bar{justify-content:space-between;margin:14px 0}.bar select{max-width:min(380px,100%)}.heading{flex-wrap:wrap;gap:10px}
select{appearance:auto}.grid{grid-template-columns:365px minmax(0,1fr);gap:20px;align-items:start}
aside section{margin-bottom:15px}.tabs{gap:4px}.tabs button{padding:7px;font-size:13px;border-radius:6px}
.on,.drop{background:#eff5ff;color:#255ff5}
.drop{flex-direction:column;gap:10px;padding:22px 8px;position:relative;border:1px dashed #85aaff;border-radius:10px;cursor:pointer}
.drop input{position:absolute;inset:0;height:100%;opacity:0;cursor:pointer}
.drop:focus-within{outline:2px solid var(--blue)}
.check{justify-content:flex-start}.check input{appearance:auto;width:16px;height:16px;accent-color:var(--blue)}
.inner,.entry,.alert,.success{padding:14px 22px}
.entry{border-bottom:1px solid var(--line)}.entry .bar{margin:0}
h2 button{margin-left:auto}.alert{background:#fff1eb;color:#ad3513}.success{color:#087651}
p,details{font-size:13px}.health,details{color:var(--muted);margin-top:12px}
summary{cursor:pointer}.empty{text-align:center;padding:120px 10px}
.empty svg{margin:0 auto 20px;padding:14px;background:#eef4ff;color:var(--blue)}
@media(max-width:850px){.setup,.grid{display:block}.intro{padding:28px}.empty{padding:48px 12px}}
</style>
