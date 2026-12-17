<script setup lang="ts">
import {ref,computed,onMounted,onUnmounted,watch} from 'vue'
import {init,use,type ECharts} from 'echarts/core'
import {GraphChart} from 'echarts/charts'
import {CanvasRenderer} from 'echarts/renderers'
import {useRoute} from 'vue-router'
import type {Row} from './monitoring/monitor'
use([GraphChart,CanvasRenderer])
const props=defineProps<{entities:Row[],sid:number,request:(path:string)=>Promise<any>}>()
const emit=defineEmits<{pick:[item:Row]}>()
const root=ref(Number(useRoute().query.root)||0),pending=ref(false),term=ref(''),el=ref<HTMLElement>(),error=ref(''),data=ref<Row>({nodes:[],edges:[]})
const list=computed(()=>props.entities.filter(x=>[x.p.name,...x.p.aliases].join(' ').toLowerCase().includes(term.value.toLowerCase())))
let chart:ECharts,serial=0,clickTimer=0
const resize=new ResizeObserver(()=>chart?.resize())
async function draw(){
 const id=++serial;error.value=''
 try{
  const graph=await props.request('/spaces/'+props.sid+'/graph?limit=40&pending='+pending.value+(root.value?'&root='+root.value:''))
  if(id!==serial)return
  data.value=graph
  const nodes=graph.nodes.map((n:Row)=>({...n,display:n.name,symbolSize:n.category==='属性'?23:43,
    itemStyle:{color:n.review?'#da8126':n.category==='属性'?'#109984':'#2a61e8'},
    label:{show:true,position:'bottom',color:'#253653',formatter:n.name.slice(0,18)}}))
  chart.setOption({series:[{type:'graph',layout:'force',roam:true,draggable:true,force:{repulsion:550,edgeLength:[110,175],gravity:.09},
    data:nodes,links:graph.edges.map((e:Row)=>({...e,label:{show:true,formatter:e.label,color:'#516487',fontSize:11},
    lineStyle:{color:e.review?'#cf8022':'#8a9dbb',type:e.review?'dashed':'solid',width:1.5,opacity:.85}})),edgeSymbol:['none','arrow'],edgeSymbolSize:7}]},true)
 }catch(e){error.value=(e as Error).message}
}
watch([root,pending],draw)
onMounted(()=>{
 chart=init(el.value!);resize.observe(el.value!)
 chart.on('click',(event:any)=>{clearTimeout(clickTimer);clickTimer=window.setTimeout(()=>emit('pick',event.data),300)})
 chart.on('dblclick',(event:any)=>{if(event.dataType==='node'&&Number(event.data.id)){clearTimeout(clickTimer);root.value=Number(event.data.id)}})
 draw()
})
onUnmounted(()=>{serial++;clearTimeout(clickTimer);resize.disconnect();chart?.dispose()})
</script>
<template>
<section>
<div class="controls">
<input placeholder="检索名称或别名" v-model="term" aria-label="检索图谱实体"/>
<select v-model="root" aria-label="图谱中心"><option :value="0">全库概览</option><option v-for="e in list" :value="e.object_id">{{e.p.name}} · #{{e.object_id}}</option></select>
<label><input type="checkbox" v-model="pending"/>显示待审核</label></div>
<p>蓝色为实体，绿色为属性，橙色为待审。双击实体展开一层，单击节点或连线查看证据。最多显示 40 个节点。</p>
<p v-if="error" role="alert">{{error}}</p>
<p v-else-if="!data.nodes.length">暂无节点，请先构建知识或显示待审核项。</p>
<div ref="el" class="graph"></div>
<details><summary>节点与关系清单 · {{data.nodes.length}} 个节点 / {{data.edges.length}} 条连接</summary>
<button v-for="n in data.nodes" @click="emit('pick',n)">{{n.name}} · {{n.category}}</button>
<button v-for="e in data.edges" @click="emit('pick',e)">{{data.nodes.find((n:Row)=>n.id===e.source)?.name}} → {{e.label}} → {{data.nodes.find((n:Row)=>n.id===e.target)?.name}}</button></details>
</section>
</template>
<style scoped>
section{padding:20px}.controls{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
select,input{width:min(230px,100%);appearance:auto}label{margin:0;gap:8px}input[type=checkbox]{width:17px;height:17px}
.graph{width:100%;max-width:100%;overflow:hidden;contain:layout paint;height:480px;margin:15px 0;background:radial-gradient(#dde6f4 1px,transparent 1px) 0 0/19px 19px,#f9fbff;border-radius:10px}
button{margin:10px;color:var(--blue)}
</style>
