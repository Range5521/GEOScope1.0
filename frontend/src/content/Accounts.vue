<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {Plus,ArrowUp,ArrowDown,ExternalLink,RefreshCw,UsersRound,ArrowRight,ShieldCheck,Settings2} from 'lucide-vue-next'
import {request} from './request'

type Project={id:number,name:string,brand:string}
type Platform={code:string,name:string,creator:string,docs:string,oauth:boolean,capabilities:Record<string,boolean>}
type Account={id:number,external_id:string,name:string,quota:number,used:number,enabled:boolean,bound_enabled:boolean,
 auth_mode:string,expired:boolean,verified_at:string|null,expires_at:string|null,reason:string,last_success:string|null,busy:boolean}
type Pool={revision:number,enabled:boolean,members:Account[],available:Account[],order:number[],held:string|null}
const route=useRoute(),router=useRouter()
const platforms=ref<Platform[]>([]),projects=ref<Project[]>([]),pid=ref(0),code=ref('xiaohongshu')
const pool=ref<Pool>(),busy=ref(false),error=ref(''),notice=ref(''),view=ref(''),editing=ref<Account>()
const name=ref(''),external=ref(''),quota=ref(3),enabled=ref(true),linked=ref(0)
const platform=computed(()=>platforms.value.find(x=>x.code===code.value))
const order=computed(()=>pool.value?.order.map(id=>pool.value!.members.find(a=>a.id===id)!)??[])
const caps:Record<string,string>={session:'保留会话',drafts:'写入草稿',media:'上传素材',publish:'自动发布',receipt:'查询回执'}
const labels:Record<string,string>={reserved:'已预留',submitted:'等待回执',unknown:'结果待核实',blocked:'平台限制，已暂停'}
const stamp=(date:string|null)=>date?new Date(date+'Z').toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'—'
const path=(action='')=>'pools/'+code.value+action+'?project_id='+pid.value
async function run(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;error.value='';notice.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
async function load(){
 pool.value=await request<Pool>(path())
 view.value=''
 await router.replace({path:'/accounts',query:{project:pid.value,platform:code.value}})
}
function switchTo(next:string,project=pid.value){
 run(async()=>{code.value=next;pid.value=project;pool.value=undefined;await load()})
}
async function init(){
 const callback=route.query.authorization_code||route.query.code
 const state=route.query.state
 const fail=route.query.error
 if(callback||fail)await router.replace('/accounts')
 ;[projects.value,platforms.value]=await Promise.all([request<Project[]>('projects'),request<Platform[]>('platforms')])
 pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value[0]?.id||0
 code.value=route.query.platform==='zhihu'?'zhihu':'xiaohongshu'
 if(callback||fail){
  code.value='zhihu'
  try{
   if(!state||!callback)throw Error('授权已取消或回调缺少校验信息，请重新授权')
   const result=await request<{project_id:number}>('zhihu/finish',{state,authorization_code:callback})
   pid.value=result.project_id;notice.value='知乎身份已核验并绑定'
  }catch(e){error.value=(e as Error).message}
 }
 if(pid.value)await load()
}
onMounted(()=>run(init))
function form(a?:Account){
 editing.value=a;name.value=a?.name||'';quota.value=a?.quota||3;external.value=a?.external_id||''
 enabled.value=a?!!a.enabled:true;view.value='form';linked.value=0;error.value=''
}
function change(action:string,id?:number,fields:object={}){
 if(action==='detach'&&!confirm('解除本品牌的绑定？其他品牌仍可使用该账号。'))return
 run(async()=>{
  await request(path('/bindings'),{revision:pool.value!.revision,action,account_id:id,...fields})
  await load()
 })
}
function save(){
 if(editing.value)return change('settings',editing.value.id,{name:name.value,quota:quota.value,enabled:enabled.value})
 if(linked.value)return change('bind',linked.value)
 run(async()=>{
  await request(path('/accounts'),{name:name.value,external_id:external.value,quota:quota.value})
  await load();notice.value='已登记并绑定当前品牌，请在发布时核对实际登录身份。'
 })
}
function authorize(){
 run(async()=>{location.assign((await request<{url:string}>('zhihu/start?project_id='+pid.value,{})).url)})
}
</script>
<template>
<main class="accounts">
 <div class="row top"><div><h1>发布账号池</h1><p>按品牌管理发布顺序与每日配额</p></div>
  <select v-if="projects.length" aria-label="监测项目" :value="pid" :disabled="busy" @change="switchTo(code,Number(($event.target as HTMLSelectElement).value))">
   <option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}} · {{p.brand}}</option>
  </select>
  <button aria-label="刷新账号池" :disabled="busy" @click="run(init)"><RefreshCw/></button>
 </div>
 <p class="error" role="alert" v-if="error">{{error}}</p>
 <p class="notice" v-if="notice">{{notice}}</p>
 <div v-if="!busy&&!projects.length">请先在 <RouterLink to="/monitoring">品牌监测</RouterLink> 创建项目。</div>
 <template v-if="platform&&pid">
  <div class="row tabs">
   <button v-for="x in platforms" :key="x.code" :disabled="busy" :class="{selected:code===x.code}" @click="switchTo(x.code)">
    <b :class="x.code">{{x.code==='zhihu'?'知':'小'}}</b>{{x.name}}
   </button>
   <a :href="platform.creator" target="_blank" rel="noreferrer">打开创作中心 <ExternalLink/></a>
  </div>
  <section v-if="pool">
   <div class="row heading"><h2><Settings2/>平台配置</h2>
    <button :disabled="busy||!!pool.held" @click="change('platform')">{{pool.enabled?'暂停本池':'启用本池'}}</button>
   </div>
   <div class="row caps"><span>人工辅助</span><span v-for="(ok,key) in platform.capabilities" :key="key">{{caps[key]}} · {{ok?'可用':'未开通'}}</span></div>
   <p>{{code==='zhihu'?(platform.oauth?'可申请知乎身份授权，授权不含发布权限。':'未配置知乎应用凭据或用户信息接口，可先手动登记。'):'当前使用人工登记。请在小红书创作中心登录并核对账号。'}}
    <a :href="platform.docs" target="_blank" rel="noreferrer">官方说明 <ExternalLink/></a></p>
  </section>
  <section v-if="pool">
   <div class="row heading"><h2><UsersRound/>账号列表 <small>{{pool.members.length}}</small></h2>
    <button v-if="code==='zhihu'" :disabled="busy||!platform.oauth" @click="authorize"><ShieldCheck/>知乎授权</button>
    <button class="go" :disabled="busy" @click="form()"><Plus/>添加账号</button>
   </div>
   <form v-if="view==='form'" @submit.prevent="save">
    <div class="row"><strong>{{editing?'编辑共享账号':'绑定到当前品牌'}}</strong><button type="button" @click="view=''">取消</button></div>
    <select v-if="!editing&&pool.available.length" aria-label="已有账号" v-model="linked">
     <option :value="0">登记新账号</option><option v-for="a in pool.available" :key="a.id" :value="a.id">{{a.name}} · {{a.external_id}}</option>
    </select>
    <div class="fields" v-if="!linked">
     <label>账号昵称<input v-model.trim="name" required maxlength="80" placeholder="例如，品牌官方号"></label>
     <label>公开账号 ID<input v-model.trim="external" required maxlength="128" :disabled="!!editing" placeholder="主页 ID，字母、数字、点、横线或下划线"></label>
     <label>每日配额<input type="number" v-model.number="quota" required min="1" max="1000"></label>
    </div>
    <label v-if="editing" class="check"><input type="checkbox" v-model="enabled">允许该账号在所有已绑定项目中使用</label>
    <p>{{editing?'昵称、启用状态和每日配额会同步影响所有绑定项目。':'只填写公开信息，不要粘贴密码、令牌或 Cookie。手动登记不会保存登录状态。'}}</p>
    <button class="go" :disabled="busy">{{editing?'保存修改':'确认绑定'}}</button>
   </form>
   <div class="rotation">
    <strong>下一候选</strong>
    <template v-if="order.length"><template v-for="(a,i) in order" :key="a.id"><ArrowRight v-if="i"/><b>{{a.name}}</b></template></template>
    <span v-else>{{pool.held?labels[pool.held]:!pool.enabled?'本池已暂停':pool.members.length?'暂无可用账号':'添加账号后可预览轮转顺序'}}</span>
   </div>
   <p>仅在发布成功并核实回执后轮转。每日配额跨品牌共享，按北京时间零点重置。</p>
   <div class="member" v-for="(a,i) in pool.members" :key="a.id">
    <div class="identity"><small>{{i+1}}</small><div><strong>{{a.name}}</strong><p>{{a.external_id}}</p></div></div>
    <div><span :class="{off:a.reason}" class="status">{{a.reason||'可分配'}}</span><p>{{a.auth_mode==='manual'?'手动登记':'授权至 '+stamp(a.expires_at)}}</p></div>
    <div><strong>{{a.used}} / {{a.quota}}</strong><p>今日已发布</p></div>
    <div>{{stamp(a.last_success)}}<p>上次成功</p></div>
    <div class="row controls">
     <button aria-label="上移" :disabled="busy||i===0||!!pool.held||a.busy" @click="change('up',a.id)"><ArrowUp/></button>
     <button aria-label="下移" :disabled="busy||i===pool.members.length-1||!!pool.held||a.busy" @click="change('down',a.id)"><ArrowDown/></button>
     <button :disabled="busy||!!pool.held||a.busy" @click="form(a)">编辑</button>
     <button :disabled="busy||!!pool.held||a.busy" @click="change('toggle',a.id)">{{a.bound_enabled?'暂停':'启用'}}</button>
     <button :disabled="busy||!!pool.held||a.busy" @click="change('detach',a.id)">解绑</button>
    </div>
   </div>
   <div v-if="!pool.members.length" class="empty"><UsersRound/><strong>尚未绑定{{platform.name}}账号</strong><p>可登记新账号，或选择已登记的同平台账号。</p></div>
  </section>
 </template>
</main>
</template>
<style scoped>
.accounts{max-width:1180px;margin:34px auto;color:#1b2b46}
.row,.rotation,.identity,h2,a{display:flex;align-items:center;flex-wrap:wrap;gap:12px}
.top>div,.heading h2,form strong{margin-right:auto}
.top select{width:min(100%,330px)}
select{appearance:auto}
p,small{font-size:13px;color:#63748c;line-height:1.7;margin:6px 0 0}
button,a{font-size:13px;color:#2155d8;text-decoration:none}
button:disabled{color:#95a2b6;cursor:not-allowed}
a{display:inline-flex;gap:5px}
.tabs{margin:25px 0 16px;gap:20px;border-bottom:1px solid #dce3ef}
.tabs button{padding:10px 3px 14px;font-size:15px;color:#63738c}
.tabs .selected{color:#2155d8;box-shadow:0 2px #255ff5;font-weight:700}
.tabs a{margin-left:auto}
.tabs b{color:white;border-radius:6px;background:#f13652;font-size:14px;line-height:25px;width:25px}
.tabs .zhihu{background:#1772ee}
section{padding:22px 24px;border:1px solid #e1e6f0;border-radius:12px;background:white;margin-bottom:18px}
.heading{margin:0 0 15px;justify-content:start}
h2{font-size:17px}
h2 small{margin:0}
.caps span,.status,.identity small{font-size:12px;background:#f3f6fb;color:#526782;border-radius:5px;padding:5px 8px}
.caps span:first-child,.status{background:#e4f7f2;color:#086653}
.status.off{background:#fff3de;color:#8c5711}
.go{background:#255ff5;padding:10px 16px;border-radius:8px;color:white}
form,.rotation,.notice,.error{padding:14px 18px;background:#f1f6ff;border-radius:9px;margin:14px 0 6px}
.rotation{color:#526782;font-size:13px}
.rotation b:first-of-type{color:#174bcd}
.error{background:#fff1ea;color:#a53816}
.fields,.member{display:grid;gap:15px;grid-template-columns:1fr 1.6fr .6fr}
label{display:grid;gap:7px;justify-content:stretch}
.check{display:flex;justify-content:flex-start}
.check input{width:17px;height:17px;appearance:auto}
form .go,form select{margin-top:12px}
.member{align-items:center;border-top:1px solid #edf0f6;grid-template-columns:1.2fr 1fr .7fr 1fr auto;padding:22px 0 15px;margin-top:10px;font-size:13px;overflow-wrap:anywhere}
.identity{flex-wrap:nowrap;min-width:0}
.identity small{margin:0}
.empty{text-align:center;color:#687991;padding:40px 8px}
.empty svg{display:block;margin:0 auto 14px;width:32px;height:32px;color:#7b94bd}
@media(max-width:1100px){.member{grid-template-columns:1fr 1fr}.controls{grid-column:1/-1}}
@media(max-width:650px){section{padding:16px}.fields{display:block}.tabs{gap:12px}.accounts{margin:20px auto}.tabs a{margin:0 0 10px}}
</style>
