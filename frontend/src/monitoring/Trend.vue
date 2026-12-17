<script setup lang="ts">
import {onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {init,use,type ECharts} from 'echarts/core'
import {LineChart} from 'echarts/charts'
import {TooltipComponent,LegendComponent,GridComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {keys,metrics,type Row} from './monitor'
use([LineChart,TooltipComponent,LegendComponent,GridComponent,CanvasRenderer])
const props=defineProps<{points:Row[]}>()
const el=ref<HTMLElement>()
let chart:ECharts
const resize=new ResizeObserver(()=>chart?.resize())
function draw(){
 chart?.setOption({animation:false,color:['#2665f8','#00a58a','#ec9732'],legend:{bottom:0,icon:'circle',itemWidth:9,textStyle:{color:'#536581'}},
 tooltip:{trigger:'axis',valueFormatter:(x:number|null)=>x==null?'—':x+'%'},
 grid:{left:46,right:20,top:14,bottom:60},xAxis:{type:'category',data:props.points.map(p=>'#'+p.id),axisTick:{show:false}},
 yAxis:{type:'value',min:0,max:100,axisLabel:{formatter:'{value}%'},splitLine:{lineStyle:{color:'#e9edf4'}}},
 series:keys.slice(0,3).map(k=>({name:metrics[k],type:'line',symbol:'circle',symbolSize:8,data:props.points.map(p=>p.metrics[k].value)}))})
}
watch(()=>props.points,draw)
onMounted(()=>{chart=init(el.value!);resize.observe(el.value!);draw()})
onBeforeUnmount(()=>{resize.disconnect();chart?.dispose()})
</script>
<template><div ref="el" style="height:232px"></div></template>
