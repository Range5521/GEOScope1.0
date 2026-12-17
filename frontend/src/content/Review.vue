<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {ShieldCheck,ChevronDown,ArrowUpRight,RefreshCw} from 'lucide-vue-next'
import {request} from './request'
type Report={
 score?:number,summary?:string,scores?:Record<string,number>,limits:Record<string,number>,notice:string[],
 findings:{quote:string,severity:string,reason:string,action:string,line:number|null}[],
 checks?:{source:string,quote:string,verdict:string}[],
 evidence:Record<string,{text:string,title:string,url?:string}>,
 matches:{title:string,snippet?:string,ratio?:number,similarity?:number,version_id:number}[]
}
type Row={id:number,status:string,node:string,round_no:number,message:string,tokens:number,decision_note:string,report?:Report}
const props=defineProps<{pid:number,vid:number,old:boolean,dirty:boolean}>()
const emit=defineEmits<{refresh:[],latest:[],locate:[quote:string]}>()
const names:Record<string,string>={queued:'排队中',running:'审核中',passed:'AI 通过 · 待确认',manual:'需人工处理',
 approved:'母稿已确认',returned:'已退回',failed:'执行失败',outdated:'审核已失效',revised:'已生成修订版'}
const path='versions/'+props.vid+'/review',query='?project_id='+props.pid
const rows=ref<Row[]>([]),index=ref(0),expanded=ref(false),pending=ref(false),error=ref(''),newer=ref(false)
const auto=ref(false),semantic=ref(false),note=ref('')
const row=computed(()=>rows.value[index.value]),report=computed(()=>row.value?.report)
const active=computed(()=>['queued','running'].includes(rows.value[0]?.status))
const writable=computed(()=>!props.old&&!props.dirty&&!newer.value&&!active.value&&!pending.value)
let timer:number,alive=true
async function read(){
 const result=await request<{items:Row[],current_version_id:number}>(path+'s'+query)
 if(!alive)return
 if(result.items[0]?.id!==rows.value[0]?.id)index.value=0
 const changed=rows.value[0]?.status!==result.items[0]?.status
 rows.value=result.items
 newer.value=result.current_version_id!==props.vid
 if(changed)emit('refresh')
 error.value=''
}
async function action(fn:()=>Promise<void>){
 if(pending.value)return
 pending.value=true
 try{await fn();await read()}catch(e){error.value=(e as Error).message}
 finally{pending.value=false}
}
const reload=()=>action(async()=>{})
function start(){
 if(rows.value.length&&!confirm('重新审核将替代本版上次结论，确定继续吗？'))return
 action(async()=>{await request(path+query,{auto_revise:auto.value,semantic:semantic.value});note.value=''})
}
function decide(decision:string){
 if(decision==='approve'&&!confirm('确认此版母稿已复核？本次确认不会发布。'))return
 action(async()=>{await request('reviews/'+row.value.id+'/decision'+query,{decision,note:note.value});note.value=''})
}
onMounted(()=>{
 reload()
 timer=window.setInterval(()=>{if(active.value)reload()},3000)
})
onUnmounted(()=>{alive=false;clearInterval(timer)})
</script>
<template>
<section class="audit">
 <div class="strip">
  <button :aria-expanded="expanded" @click="expanded=!expanded"><ShieldCheck/>内容审核 <small>1008</small>
   <b v-if="!dirty&&rows[0]" :class="{good:['approved','passed'].includes(rows[0].status)}">{{names[rows[0].status]}} {{rows[0].report?.score!=null?rows[0].report.score+' 分':''}}</b>
   <b v-else>{{dirty?'请先保存修改':'尚未审核'}}</b><ChevronDown/></button>
  <button @click="reload" aria-label="刷新审核"><RefreshCw/></button>
 </div>
 <p v-if="error" class="warn">{{error}}</p>
 <button class="link" v-if="newer&&!old&&!dirty" @click="emit('latest')">已有新版，打开最新稿与复审结果 <ArrowUpRight/></button>
 <div class="body" v-if="expanded&&!dirty">
  <div v-if="active">{{rows[0].node}} · 第 {{rows[0].round_no+1}} 次审核，关闭页面后继续执行。</div>
  <template v-if="row">
   <select aria-label="审核记录" v-if="rows.length>1" v-model="index">
    <option v-for="(item,i) in rows" :key="item.id" :value="i">#{{item.id}} · {{names[item.status]}} {{i?'（历史记录）':'（最新）'}}</option>
   </select>
   <p v-if="row.message" class="warn">{{row.message}}</p>
   <template v-if="report">
    <div v-if="report.score!=null" class="result">
     <strong>{{report.score}}<small> / 100</small></strong>
     <div>{{report.summary}}<p>第 {{row.round_no+1}} 次审核 · {{row.tokens}} tokens</p></div>
    </div>
    <div class="scores" v-if="report.scores">
     <div v-for="(value,key) in report.scores" :key="key">{{key}} <b>{{value}} / {{report.limits[key]}}</b>
      <progress :value="value" :max="report.limits[key]"></progress>
     </div>
    </div>
    <p v-for="msg in report.notice" :key="msg" class="warn">{{msg}}</p>
    <div v-for="(f,i) in report.findings" :key="i" class="issue">
     <b :class="{warn:f.severity==='阻断'}">{{f.severity}}</b>　{{f.reason}}
     <button class="link" v-if="f.line!=null" @click="emit('locate',f.quote)">{{f.line?'正文第 '+f.line+' 行':'标题'}} · {{f.quote.slice(0,50)}}</button>
     <p>{{f.action}}</p>
    </div>
    <details v-if="report.checks?.length"><summary>逐项核验 · {{report.checks.length}} 条</summary>
     <div v-for="(c,i) in report.checks" :key="i" class="issue">
      <button class="link" @click="emit('locate',c.quote)">{{c.verdict}} · {{c.quote}}</button>
      <p v-if="report.evidence[c.source]">{{c.source}} · {{report.evidence[c.source].title}}　{{report.evidence[c.source].text.slice(0,250)}}</p>
      <a v-if="report.evidence[c.source]?.url" :href="report.evidence[c.source].url" target="_blank" rel="noreferrer">打开网页</a>
     </div>
    </details>
    <details><summary>项目内查重 · {{report.matches.length}} 处相似</summary>
     <p>对比同项目最近 200 篇其他稿件及本篇参考片段。向量结果仅覆盖曾开启语义查重的稿件。</p>
     <div v-for="(m,i) in report.matches" :key="i" class="issue">{{m.title}} · {{m.ratio!=null?'文字重合':'语义相似'}} {{Math.round((m.ratio??m.similarity??0)*100)}}%<p>{{m.snippet}}</p></div>
    </details>
   </template>
   <p v-if="row.decision_note">复核意见　{{row.decision_note}}</p>
   <div v-if="index===0&&writable&&['manual','passed'].includes(row.status)" class="decision">
    <input v-model="note" maxlength="500" aria-label="复核意见" placeholder="填写复核意见，退回时必填">
    <button :disabled="!note.trim()" @click="decide('return')">退回修改</button>
    <button v-if="row.status==='passed'" class="go" @click="decide('approve')">确认母稿</button>
   </div>
  </template>
  <div v-if="!old&&!newer&&!active" class="options">
   <label><input type="checkbox" v-model="auto">允许自动修订并复审，最多 3 次</label>
   <label><input type="checkbox" v-model="semantic">千问向量与 Milvus 语义查重</label>
   <p>正文、选题与公开依据将交给 DeepSeek，关联网页会重新读取。开启语义查重会将正文发送至千问。每轮调用可能计费。</p>
   <button class="go" :disabled="!writable" @click="start">{{row?'重新审核':'开始审核'}}</button>
  </div>
 </div>
</section>
</template>
<style scoped>
.audit{border-bottom:1px solid var(--line);font-size:13px;padding:12px 5%;overflow-wrap:anywhere;line-height:1.65}
.strip,.result,.decision,.options{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.strip{justify-content:space-between}
.strip button{font-weight:600;flex-wrap:wrap}
.strip b{color:#3a60b0;background:#eff4ff;padding:2px 8px;border-radius:5px;font-weight:500}
.strip .good{color:#08795b;background:#e4f7f0}
small,.audit p{color:#64748b;font-size:12px;margin:0}
.body{display:grid;gap:14px;padding:14px 0 6px}
.result strong{font-size:30px;line-height:1.2;color:#214dbd}
.result div{flex:1;min-width:160px}
.scores{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px 20px}
.scores b{float:right}
progress{display:block;width:100%;height:6px;accent-color:#255ff5}
.audit .warn{color:#ad421c}
.issue{border-left:2px solid #dae4f6;padding-left:12px;margin:6px 0}
.link{display:block;text-align:left;color:#2155d8;max-width:100%;white-space:normal}
.options,.decision{padding:14px;background:#f6f8fc;border-radius:10px}
label{margin:0;gap:6px;cursor:pointer;font-weight:500}
input[type=checkbox]{width:16px;height:16px;appearance:auto}
.go{padding:8px 16px;background:#245cf2;border-radius:7px;color:white}
button:disabled{opacity:.6;cursor:not-allowed}
summary{cursor:pointer;color:#30558b}
select{appearance:auto}
</style>
