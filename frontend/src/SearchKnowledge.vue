<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Search,BookOpen,ArrowRight,Quote,LoaderCircle} from 'lucide-vue-next'
import {date,type Row} from './monitoring/monitor'
const props=defineProps<{sid:number,request:(path:string,method?:string,body?:string)=>Promise<any>}>()
const emit=defineEmits<{open:[id:number]}>()
const query=ref(''),scope=ref('public'),semantic=ref(false),ask=ref(false),limit=ref(6)
const result=ref<Row>(),plan=ref<Row>(),busy=ref(false),error=ref(''),opened=ref<number>()
const payload=computed(()=>({query:query.value.trim(),scope:scope.value,semantic:semantic.value,allow_llm:ask.value,limit:limit.value}))
const base='/spaces/'+props.sid+'/'
const evidence=computed<Row[]>(()=>result.value?.evidence||[])
const chosen=computed<number[]>(()=>result.value?.usage.chosen||[])
const sorted=computed(()=>[...evidence.value].sort((a,b)=>Number(chosen.value.includes(b.id))-Number(chosen.value.includes(a.id))))
watch(payload,()=>{plan.value=result.value=undefined;error.value=''})
async function run(){
 if(busy.value||!payload.value.query)return
 busy.value=true;error.value='';result.value=undefined
 try{
  if((ask.value||semantic.value)&&!plan.value){
    plan.value=await props.request(base+'query-preview','POST',JSON.stringify(payload.value))
    return
  }
  result.value=await props.request(base+(ask.value?'ask':'search'),'POST',JSON.stringify({...payload.value,preview_hash:plan.value?.preview_hash||''}))
  plan.value=undefined
  opened.value=sorted.value[0]?.id
 }catch(e){error.value=(e as Error).message;plan.value=undefined}finally{busy.value=false}
}
function cite(i:number){
 opened.value=i
 document.getElementById('evidence-'+i)?.scrollIntoView({block:'nearest',behavior:'smooth'})
}
</script>
<template>
<section class="query">
<h2><BookOpen/>查找已发布知识</h2>
<form @submit.prevent="run"><fieldset :disabled="busy">
<div class="modes"><button type="button" :aria-pressed="!ask" @click="ask=false">检索资料</button><button type="button" :aria-pressed="ask" @click="ask=true">单次问答</button></div>
<div class="line"><input type="search" v-model="query" required maxlength="500" aria-label="查询内容" :placeholder="ask?'例如，华为成立于哪一年？':'输入实体名称、属性或关键词'"/>
<button class="go" :disabled="busy||!query.trim()"><LoaderCircle v-if="busy" class="spin"/><Search v-else/>{{busy?'处理中':plan?'确认并执行':ask||semantic?'预览外发范围':'本地检索'}}</button></div>
<div class="options">
<select aria-label="资料范围" v-model="scope"><option value="public">仅公开资料</option><option value="all">含内部资料（仅本地展示）</option></select>
<select aria-label="召回数量" v-model="limit"><option v-for="n in [3,6,12]" :value="n">最多 {{n}} 条</option></select>
<label><input type="checkbox" v-model="semantic"/>启用千问与 Milvus 语义检索</label></div>
<p>{{ask?'DeepSeek 仅可引用已授权的公开知识。每次提问独立处理。':semantic?'千问接收查询文本，语义命中将与本地结果合并。':'仅在本机检索，不调用外部模型。'}}</p>
<div class="plan" v-if="plan">
<b>请确认问题不包含私密信息</b>
<p>查询约 {{plan.query_tokens}} Tokens · 仅本次调用 · 单价未配置，费用按实际用量结算。</p>
<p v-if="semantic">{{plan.embedding}} 接收查询文本，最多 1 次；可用公开索引 {{plan.indexed}} 条。复用缓存时不计新调用。</p>
<p v-if="ask">{{plan.model}} 接收问题和最多 {{limit}} 条已授权公开知识及引文，证据正文估算最多 {{plan.max_evidence_tokens}} Tokens，提示词和输出另计。没有可用证据时不调用。</p>
<button type="button" @click="plan=undefined">取消预览</button></div>
</fieldset></form>
</section>
<p role="alert" v-if="error">{{error}}</p>
<template v-if="result">
<div class="usage">千问 {{result.usage.qwen}} Tokens {{result.usage.embedding_cached?'· 复用查询向量':''}}　DeepSeek {{result.usage.deepseek}} Tokens　·　快照 {{result.snapshot.hash.slice(0,8)}}</div>
<p class="notice" v-for="note in result.usage.notice">{{note}}</p>
<section class="answer" v-if="ask||result.message"><h2><Quote/>{{ask?'有据可查的回答':'检索结果'}}</h2>
<div class="content"><b v-if="result.message">{{result.message}}</b>
<p v-for="c in result.claims">{{c.text}} <button class="ref" v-for="i in c.evidence_ids" @click="cite(i)">证据 #{{i}}</button></p>
<small v-if="ask&&!result.claims.length&&evidence.length">下方为相关检索结果，未作为回答依据。</small></div>
</section>
<section v-if="evidence.length"><h2>检索命中 · {{evidence.length}} 条</h2>
<details v-for="e in sorted" :id="'evidence-'+e.id" :key="e.id" :open="opened===e.id">
<summary><span :class="{used:chosen.includes(e.id)}">{{chosen.includes(e.id)?'已引用':e.match}} #{{e.id}}</span> {{e.text}}</summary>
<div class="source"><b>{{e.title}} · 文档 v{{e.version}}</b>　{{e.visibility==='internal'?'内部 · 仅本地':'公开'}}　{{e.locations.join('、')}}
<blockquote>{{e.quote}}</blockquote>
<p>采集 {{date(e.captured_at)}} · 发布 {{date(e.published_at)}} · 文本块 #{{e.chunk_id}}</p>
<div class="options"><a v-if="e.locator" :href="e.locator" target="_blank" rel="noopener noreferrer">来源网页 ↗</a>
<a v-else :href="'/api/v1/knowledge/documents/'+e.document_id+'/original'">下载原件</a>
<button @click="emit('open',e.version_id)">知识版本 V{{e.version_id}} <ArrowRight/></button></div></div>
</details></section>
</template>
</template>
<style scoped>
section{margin-bottom:16px}
.modes,.options,.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.modes{gap:3px;width:fit-content;background:#f0f4fa;border-radius:9px;padding:4px;margin-bottom:16px}
.modes button{padding:7px 15px;border-radius:6px;color:#53637a}
.modes button[aria-pressed=true]{background:white;color:#1d55d4;box-shadow:0 1px 4px #18345b19}
.line input{flex:1 1 260px;min-width:0;height:46px}
.go{background:var(--blue);color:#fff;border-radius:8px;height:46px;padding:0 22px}
.go:disabled{opacity:.6}.options{margin:14px 0 8px}
select{width:auto;max-width:100%;appearance:auto;height:35px}
label{gap:7px;margin:0;font-weight:400}
input[type=checkbox]{width:16px;height:16px;appearance:auto;accent-color:var(--blue)}
.plan,.notice{margin:13px 0;padding:15px;background:#fff8e8;border-radius:8px;color:#825013}
.plan p,.plan button{color:inherit}.usage,small{font-size:13px;color:#62748c;display:block;margin:14px 0}
.content{padding:18px 24px}.content p{font-size:16px;color:#1b3458;line-height:2}
.ref,.used{color:#087566;background:#e2f6ee;border-radius:6px;padding:3px 8px;font-size:13px}
details{border-bottom:1px solid var(--line);padding:16px 22px}summary{cursor:pointer;font-weight:600}
summary span{font-size:12px;color:#516880;margin-right:8px}.source{margin-top:16px;font-size:13px}
blockquote{border-left:3px solid #4675ee;padding:12px 16px;background:#f6f9ff;white-space:pre-wrap;margin:12px 0;line-height:1.85}
.source button,a{color:#2054bb;text-decoration:none}[role=alert]{color:#aa3212}
@media(max-width:650px){.go{width:100%}.query form{padding:15px}.options{gap:8px}}
</style>
