<script setup lang="ts">
import {ref,watch,computed,nextTick,defineAsyncComponent} from 'vue'
import {ArrowUpRight,ChartSpline,Layers,FileText} from 'lucide-vue-next'
import {api,date,keys,metrics,value,states,type Row,type Metric} from './monitor'
const Trend=defineAsyncComponent(()=>import('./Trend.vue'))
const props=defineProps<{project:Row,run:number}>()
const emit=defineEmits(['inspect','error','run'])
const report=ref<Row>(), points=ref<Row[]>([]), model=ref(''),question=ref(0),natural=ref(false)
const filter=ref<{id:number,key:Metric,name:string}>(),table=ref<HTMLElement>()
const completed=computed(()=>props.project.runs.filter((r:Row)=>['succeeded','partial'].includes(r.status)))
const changed=computed(()=>new Set(points.value.map(x=>x.signature)).size>1)
let version=0
async function load(){
 const n=++version
 if(!props.run)return
 filter.value=undefined
 const q='?model='+encodeURIComponent(model.value)+'&natural='+natural.value+'&question='+question.value
 try{
 const [r,t]=await Promise.all([api('/runs/'+props.run+'/report'+q),api('/projects/'+props.project.id+'/trend'+q)])
 if(version===n){report.value=r;points.value=t}
 }catch(e){if(version===n)emit('error',(e as Error).message)}
}
watch(()=>props.run,()=>{model.value='';question.value=0;report.value=undefined;load()},{immediate:true})
watch([model,natural,question],load)
function drill(b:Row,k:Metric){
 filter.value={id:b.id,key:k,name:b.name}
 nextTick(()=>table.value?.scrollIntoView({behavior:'smooth'}))
}
const rows=computed(()=>report.value?.items.filter((i:Row)=>{
 const f=filter.value
 if(!f)return true
 const fact=i.facts.find((x:Row)=>x.brand_id===f.id)
 if(!fact||i.search_status!=='executed')return false
 if(f.key==='rank')return fact.rank_no!=null
 if(f.key==='first')return fact.is_ordered
 return fact[f.key]!=='unknown'
})||[])
function hit(i:Row){
 const f=filter.value
 const fact=i.facts.find((x:Row)=>x.brand_id===(f?.id||report.value?.brands[0].id))
 if(!fact)return '—'
 if(f?.key==='first'||f?.key==='rank')return fact.rank_no?'第 '+fact.rank_no+' 名':'未上榜'
 const cite=f?.key==='citation'
 const result=fact[cite?'citation':'mention']
 return result==='unknown'?'未知':(result==='yes'?'已':'未')+(cite?'引用':'提及')
}
</script>
<template>
<template v-if="report">
<div class="tools">
<select aria-label="选择历史批次" :value="run" @change="emit('run',Number(($event.target as HTMLSelectElement).value))"><option v-for="x in completed" :key="x.id" :value="x.id">#{{x.id}} · {{date(x.created_at)}}</option></select>
<select aria-label="筛选模型" v-model="model"><option value="">全部模型</option><option v-for="x in report.options" :key="x.id">{{x.model_id}}</option></select>
<select aria-label="筛选问题" v-model="question"><option :value="0">全部问题</option><option v-for="q in report.questions" :key="q.id" :value="q.id">{{q.body}}</option></select>
<label><input type="checkbox" v-model="natural">自然曝光</label>
<span>确认联网 {{report.valid}} / {{report.total}}</span>
</div>
<p v-if="natural">已剔除包含本批任一监测品牌或别名的问题。</p>
<div class="numbers"><button v-for="k in keys" :key="k" @click="drill(report.brands[0],k)">
<span>{{metrics[k]}} <ArrowUpRight/></span><strong>{{value(report.brands[0],k)}}</strong>
<small>{{k==='rank'?'名次合计':'命中'}} {{report.brands[0].metrics[k].n}} · 有效 {{report.brands[0].metrics[k].d}} · 未计 {{report.total-report.brands[0].metrics[k].d}}</small>
</button></div>
<div class="panes">
<section><h2><ChartSpline/>批次趋势 <small>最近 30 个有效批次</small></h2>
<p v-if="changed">问题、模型或品牌口径有变化，跨批次比较请留意。</p>
<Trend v-if="points.length>1" :points="points"/>
<div class="single" v-else-if="points.length"><ChartSpline/><b>首个批次已建立基准</b><p>#{{points[0].id}} · {{date(points[0].date)}}</p><p>完成下一批监测后可比较变化。</p></div><p v-else>暂无可比较的批次。</p></section>
<section><h2><Layers/>模型表现 <small>{{report.brands[0].name}}</small></h2>
<div v-for="m in report.models" :key="m.model" class="bars"><b>{{m.model}}</b>
<div v-for="k in keys.slice(0,3)" :key="k">{{metrics[k]}}<progress :value="m.metrics[k].value||0" max="100"/>{{value(m,k)}}</div>
<p>平均推荐排名 {{value(m,'rank')}}</p></div>
</section></div>
<section><h2>品牌对比 <small>点击指标查看有效样本</small></h2>
<div class="scroll"><table><thead><tr><th>品牌</th><th v-for="k in keys" :key="k">{{metrics[k]}}</th></tr></thead>
<tbody><tr v-for="b in report.brands" :key="b.id"><td>{{b.name}} <em v-if="b.role==='primary'">主品牌</em><small>{{b.domain||'官网未配置'}}</small></td>
<td v-for="k in keys" :key="k"><button @click="drill(b,k)">{{value(b,k)}} <small>{{b.metrics[k].n}} / {{b.metrics[k].d}}</small></button></td></tr></tbody></table></div>
<p>仅统计确认联网、对应指标可判定的样本。“—”表示暂无可计算数据。排名只统计明确排序的回答。</p></section>
<section ref="table"><h2><FileText/>样本明细 · {{rows.length}} <button v-if="filter" @click="filter=undefined">{{filter.name}} · {{metrics[filter.key]}} ×</button></h2>
<div class="scroll"><table><tbody><tr v-for="i in rows" :key="i.id"><td class="wrap">{{i.question}}</td><td>{{i.model}}</td><td>{{states[i.status]}}</td><td>{{i.search_status==='executed'?'已联网':'未确认联网'}}</td><td>{{hit(i)}}</td><td><button @click="emit('inspect',i.id)">查看证据</button></td></tr></tbody></table></div>
<p v-if="!rows.length">此筛选下没有有效样本。</p></section>
</template><p v-else>正在加载报告…</p>
</template>
