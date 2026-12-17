<script setup lang="ts">
import SaveSource from './content/SaveSource.vue'
import {ref,computed,onMounted} from 'vue'
import {ElDialog} from 'element-plus'
import {ScanLine, BookOpen, SlidersHorizontal, ChartNoAxesColumn, RotateCcw, Eye, EyeOff, ChevronDown, Globe2, LockKeyhole, ArrowRight, LoaderCircle, Check, Link2, MessageSquareText, Sparkles, Copy, X, WandSparkles, CircleHelp, ShieldCheck} from 'lucide-vue-next'
import deepseek from '@lobehub/icons-static-svg/icons/deepseek-color.svg'
import openai from '@lobehub/icons-static-svg/icons/openai.svg'
import qwen from '@lobehub/icons-static-svg/icons/qwen-color.svg'
import illustration from './scan.svg'
import {detect,type Platform,type Answer,type Report} from './api'
const icons:Record<string,string>={deepseek,openai,qwen}
const platforms=ref<Platform[]>([]), local=ref(false), index=ref(0), model=ref(0)
const platform=computed(()=>platforms.value[index.value])
const preset=computed(()=>local.value&&platform.value?.id==='deepseek')
const key=ref(''),brand=ref(''),alias=ref(''),domain=ref(''),question=ref('')
const show=ref(false), guide=ref(false), expanded=ref(false), busy=ref(false), copied=ref(false)
const answer=ref<Answer>(), report=ref<Report>(), error=ref(''), initError=ref(false)
const results=ref<HTMLElement>(), used=ref('')
let controller:AbortController|undefined
async function load(){
  try{
    const r=await fetch('/api/v1/providers')
    if(!r.ok)throw Error()
    const data=await r.json()
    platforms.value=data.providers
    local.value=data.local_deepseek
    initError.value=false
  }catch{initError.value=true}
}
onMounted(load)
function choose(i:number){
  if(index.value===i)return
  index.value=i; model.value=0; key.value=''; show.value=false
}
function example(){
  brand.value='飞书'; domain.value='feishu.cn'; question.value='国内有哪些适合中小团队的在线协作文档工具？请联网搜索并列出参考来源。'
  alias.value=''
}
function reset(){
  controller?.abort()
  busy.value=false; answer.value=undefined; report.value=undefined
  error.value=key.value=brand.value=domain.value=alias.value=question.value=''
  expanded.value=show.value=false; choose(0); model.value=0
}
async function run(){
  if(busy.value||!platform.value)return
  controller=new AbortController()
  const signal=controller.signal
  const selected=platform.value.models[model.value]
  used.value=brand.value+' · '+selected.label
  error.value=''; answer.value=undefined; report.value=undefined; busy.value=true
  if(innerWidth<850)results.value?.scrollIntoView({behavior:'smooth'})
  try{
    await detect({provider:platform.value.id,model_id:selected.id,region:selected.region,
      target:{brand:brand.value,domain:domain.value,aliases:alias.value.split(/[,，]/).map(a=>a.trim()).filter(Boolean)},
      question:question.value},key.value.trim(),signal,(event,data)=>{
        if(signal.aborted)return
        if(event==='answer')answer.value=data
        if(event==='analysis')report.value=data
        if(event==='error')error.value=data.message
      })
  }catch(e){if(!signal.aborted)error.value=e instanceof TypeError?'连接失败，请检查网络与 API Key 格式':(e as Error).message}
  finally{if(!signal.aborted)busy.value=false}
}
async function copy(){
  await navigator.clipboard.writeText(answer.value!.text)
  copied.value=true; setTimeout(()=>copied.value=false,1800)
}
const groups=computed(()=>[['引用情况',report.value?.observations],['可能原因',report.value?.hypotheses],['验证建议',report.value?.actions]] as const)
const verdicts=computed(()=>[['品牌提及',report.value?.mention,'提及'],['官网引用',report.value?.citation,'引用']])
</script>

<template>
<button class="help route-help" @click="guide=true"><BookOpen/>使用指南</button>
<main>
<div class="heading"><div><h1>AI 可见性检测</h1><p>检测品牌在 AI 回答中的提及与官网引用情况</p></div>
<button class="reset" @click="reset"><RotateCcw/>重置</button></div>
<div class="layout">
<section>
<h2><SlidersHorizontal/>检测配置</h2>
<form @submit.prevent="run">
<p v-if="initError" class="error">配置加载失败 <button type="button" @click="load">重试</button></p>
<fieldset v-else-if="platform" :disabled="busy">
<label>模型平台</label>
<div class="platforms"><button type="button" v-for="(p,i) in platforms" :key="p.id" :aria-pressed="index===i" @click="choose(i)"><img :src="icons[p.id]">{{p.label}}<i v-if="index===i"><Check/></i></button></div>
<label for="model">模型版本 <small class="online"><Globe2/>{{platform.models[model].search_mode==='auto'?'按需联网':'联网搜索'}}</small></label>
<div class="field"><select id="model" v-model="model"><option v-for="(m,i) in platform.models" :key="m.id" :value="i">{{m.label}}</option></select><ChevronDown/></div>
<label for="key">API Key <small v-if="preset" class="ready"><ShieldCheck/>本地已配置</small></label>
<div class="field"><input id="key" v-model="key" autocomplete="off" :required="!preset" :type="show?'text':'password'" :placeholder="preset?'使用本地密钥，可输入新密钥覆盖':'粘贴 '+platform.label+' 的 API Key'"><button type="button" :aria-label="show?'隐藏密钥':'显示密钥'" @click="show=!show"><EyeOff v-if="show"/><Eye v-else/></button></div>
<hr>
<label for="brand">品牌名称 <button type="button" class="link" @click="expanded=!expanded">{{expanded?'收起别名':'+ 添加别名'}}</button></label>
<input id="brand" v-model="brand" required maxlength="100" placeholder="例如：飞书">
<input v-if="expanded" v-model="alias" aria-label="品牌别名" placeholder="多个别名用逗号分隔" class="alias">
<small v-else-if="alias">已添加别名 {{alias}}</small>
<label for="domain">官网域名</label>
<div class="field"><Globe2 class="leading"/><input id="domain" required v-model="domain" placeholder="例如：feishu.cn"></div>
<label for="question">检测问题 <button class="link" type="button" @click="example"><WandSparkles/>填入示例</button></label>
<div class="field"><textarea id="question" v-model="question" required maxlength="4000" placeholder="输入用户可能向 AI 提出的问题…"></textarea><small>{{question.length}} / 4000</small></div>
<button class="primary" type="submit"><LoaderCircle v-if="busy" class="spin"/><ScanLine v-else/>{{busy?'检测中…':'开始检测'}}</button>
<div class="note"><LockKeyhole/>由 DeepSeek 分析，调用将消耗 API 额度</div>
</fieldset></form></section>
<section ref="results" class="results" aria-live="polite">
<h2><ChartNoAxesColumn/>检测结果 <span class="status" :class="{active:busy||report}">{{busy?(answer?'分析中':'检测中'):error?'未完成':report?'已完成':'等待检测'}}</span></h2>
<div v-if="error" class="error">{{error}}</div>
<div v-if="!answer" class="blank">
<img :src="illustration" alt="" :class="{float:busy}">
<h3>{{busy?'正在获取模型回答':error?'本次检测未完成':'等待开始检测'}}</h3>
<p>{{busy?'模型正在处理问题，请稍候…':'填写检测配置并开始检测，结果将在这里展示'}}</p>
<button v-if="!busy" class="link" @click="guide=true"><CircleHelp/>了解检测原理</button>
</div>
<div v-else class="output">
<div class="meta">{{used}} · {{answer.search_status==='executed'?'已联网':'未确认联网'}} {{answer.finish==='truncated'?'· 回答截断':''}}</div>
<div v-if="report" class="verdicts"><div v-for="[label,value,verb] in verdicts" :key="label">{{label}}<b :class="value">{{value==='unknown'?'无法判断':(value==='yes'?'已':'未')+verb}}</b></div></div>
<details v-if="report?.knowledge?.length" open><summary>已发布知识对照 · 不计入原始曝光</summary><p v-for="v in report.knowledge">{{v.text}} · {{v.comparison}} · {{v.source}} V{{v.version_id}}</p></details>
<p v-if="report?.knowledge_unavailable">当前知识库对照不可用，检测结果已保留。</p>
<p v-if="report?.prompted">问题已包含品牌名称或别名</p>
<p v-if="answer.source_status==='absent'">平台未提供引用元数据，结果仅供参考。</p>
<h3><MessageSquareText/>模型原始回答<button class="link" @click="copy"><Copy/>{{copied?'已复制':'复制'}}</button></h3>
<article><div v-for="(p,i) in answer.text.split('\n\n')" :id="'p'+(i+1)" :key="i">{{p}}</div></article>
<details v-for="cited in [true,false]" :key="String(cited)"><summary>{{cited?'引用来源':'其他检索结果'}} ({{answer.sources.filter(s=>s.cited===cited).length}})</summary>
<a v-for="s in answer.sources.filter(s=>s.cited===cited)" :key="s.id" :href="s.url" target="_blank" rel="noopener noreferrer"><Link2/>{{s.marker}} {{s.title}} · {{s.url}}</a></details>
<SaveSource v-if="answer.sources.length" :sources="answer.sources"/>
<h3><Sparkles/>Agent 1001 分析 <LoaderCircle v-if="busy" class="spin"/></h3>
<template v-if="report"><div v-for="[title,items] in groups" :key="title"><template v-if="items?.length"><b>{{title}}</b><p v-for="item in items" :key="item">{{item}}</p></template></div>
<template v-for="e in report.evidence" :key="e.paragraph||e.source_id"><a v-if="e.quote" :href="'#p'+e.paragraph">查看提及原文 · 第 {{e.paragraph}} 段</a><a v-else :href="answer.sources.find(s=>s.id===e.source_id)?.url" target="_blank" rel="noreferrer">官网引用 · {{e.source_id}}</a></template></template>
</div>
<footer v-if="!answer"><span><MessageSquareText/>模型回答</span><ArrowRight/><span><Link2/>引用识别</span><ArrowRight/><span><Sparkles/>智能分析</span></footer>
</section></div></main>
<ElDialog v-model="guide" title="使用指南" width="min(470px,92vw)">
<p>1. 选择平台和模型。DeepSeek 可用本机配置，其他平台请填写对应的 API Key。千问使用百炼北京地域。</p>
<p>2. 输入品牌、官网和问题。使用“填入示例”会替换这些字段。为观察自然曝光，建议避免在问题中直接写入品牌。</p>
<p>3. 原问题将发送给所选模型。联网能力由平台决定，搜索结果不一定被引用。品牌按正文匹配，官网按引用域名及其子域名匹配。</p>
<p>4. 问题、品牌、官网、回答及引用将发送到 DeepSeek 分析，可能产生模型及搜索费用。请勿提交敏感信息。重置会清空当前页面，无法撤销已发生的调用。</p>
</ElDialog>
</template>
