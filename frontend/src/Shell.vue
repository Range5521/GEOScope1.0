<script setup lang="ts">
import {computed,ref,nextTick,watch,onMounted,onUnmounted} from 'vue'
import {useRoute} from 'vue-router'
import {PenLine,UsersRound,CalendarDays} from 'lucide-vue-next'
import {ScanLine,ChartNoAxesColumn,WandSparkles,Activity,BookOpen,PanelLeftClose,PanelLeftOpen,Menu,ChevronDown} from 'lucide-vue-next'
const route=useRoute()
const mini=ref(localStorage.getItem('geo.rail')==='mini'),mobile=ref(false),opened=ref(true)
const nav=ref<HTMLElement>(),trigger=ref<HTMLButtonElement>()
const links=[{id:'detection',name:'AI 检测',icon:ScanLine},{id:'monitoring',name:'品牌监测',icon:ChartNoAxesColumn},{id:'keywords',name:'关键词挖掘',icon:WandSparkles},{id:'diagnosis',name:'智能诊断',icon:Activity}]
const pages={overview:'知识库概览',documents:'资料管理',runs:'构建任务',entities:'知识管理',graph:'知识图谱',reviews:'人工审核中心',search:'检索与问答'}
const inside=computed(()=>route.path.startsWith('/knowledge'))
const space=computed(()=>route.params.spaceId||'')
const pending=ref(0)
let generation=0
function dest(id:string){
 const pid=route.params.id||route.query.project
 return ['diagnosis','keywords','content','accounts','publications'].includes(id)&&pid?{path:'/'+id,query:{project:String(pid)}}:'/'+id
}
function toggle(){mini.value=!mini.value;localStorage.setItem('geo.rail',mini.value?'mini':'full')}
async function drawer(on:boolean){
 mobile.value=on;await nextTick()
 if(on)nav.value?.querySelector('a')?.focus()
 else trigger.value?.focus()
}
async function badge(){
 const k=space.value,seq=++generation
 if(!k)return
 try{const r=await fetch('/api/v1/knowledge/spaces/'+k+'/reviews');const a=await r.json();if(seq===generation&&k===space.value&&r.ok)pending.value=a.length}catch{}
}
let timer:number
watch(()=>route.fullPath,()=>{if(mobile.value)drawer(false);if(inside.value)opened.value=true;pending.value=0;badge()},{immediate:true})
onMounted(()=>{timer=window.setInterval(badge,12000);window.addEventListener('geo-review',badge)})
onUnmounted(()=>{clearInterval(timer);window.removeEventListener('geo-review',badge)})
</script>
<template>
<div class="shell" :class="{mini:mini&&!mobile,mobile}" @keydown.esc="mobile&&drawer(false)">
<button class="menuOpen" ref="trigger" @click="drawer(true)" :aria-expanded="mobile"><Menu/> GEO Scope</button>
<div class="veil" v-if="mobile" @click="drawer(false)"></div>
<div class="rail" role="navigation" aria-label="主导航" ref="nav">
<div class="identity"><svg viewBox="0 0 36 36"><path fill="#3264ef" d="M18 0 34 9v6L18 6 7 12v12l11 6 10-6v-4l-10 6-6-3.5v-7L18 12l16 8v7L18 36 2 27V9Z"/></svg><span>GEO<strong>Scope</strong></span></div>
<RouterLink v-for="x in links" :key="x.id" :to="dest(x.id)" :title="x.name" :aria-label="x.name" :class="{here:route.path.startsWith('/'+x.id)}"><component :is="x.icon"/><span>{{x.name}}</span></RouterLink>
<div class="branch"><RouterLink :to="space?'/knowledge/'+space+'/overview':'/knowledge'" title="品牌知识工程" aria-label="品牌知识工程" :class="{here:inside}" @click="mini=false;opened=true"><BookOpen/><span>品牌知识工程</span></RouterLink>
<button v-if="inside&&space" aria-label="展开知识工程" :aria-expanded="opened" @click="opened=!opened"><ChevronDown :style="{transform:opened?'':'rotate(-90deg)'}"/></button></div>
<div class="children" v-if="space&&inside&&opened"><RouterLink v-for="(label,id) in pages" :key="id" :class="{selected:route.params.page===id}" :to="'/knowledge/'+space+'/'+id">{{label}}<em v-if="id==='reviews'&&pending">{{pending}}</em></RouterLink></div>
<RouterLink :to="dest('content')" title="内容创作" aria-label="内容创作" :class="{here:route.path==='/content'}"><PenLine/><span>内容创作</span></RouterLink>
<RouterLink :to="dest('accounts')" title="发布账号池" aria-label="发布账号池" :class="{here:route.path==='/accounts'}"><UsersRound/><span>发布账号池</span></RouterLink>
<RouterLink :to="dest('publications')" title="发布任务" aria-label="发布任务" :class="{here:route.path==='/publications'}"><CalendarDays/><span>发布任务</span></RouterLink>
<button class="collapse" @click="mobile?drawer(false):toggle()" aria-label="切换侧栏"><PanelLeftOpen v-if="mini&&!mobile"/><PanelLeftClose v-else/><span>{{mobile?'关闭菜单':'折叠菜单'}}</span></button>
</div>
<div class="canvas" :inert="mobile"><RouterView v-slot="{Component}"><component :is="Component" :key="inside?route.fullPath:route.path.split('/')[1]"/></RouterView></div>
</div>
</template>
<style scoped>
.shell{--w:218px;padding-left:var(--w)}.mini{--w:72px}
.rail{position:fixed;inset:0 auto 0 0;width:var(--w);display:flex;flex-direction:column;background:#fff;border-right:1px solid #dfe5f1;padding:0 13px 18px;z-index:45;overflow:auto;gap:4px}
.identity,.rail a,.rail button{display:flex;align-items:center;gap:12px;min-height:44px;text-decoration:none;border-radius:9px;color:#44526a;padding:0 13px;font-weight:500}
.identity{min-height:85px;font-size:21px;font-weight:750;color:#182644;gap:9px;padding:0 9px;letter-spacing:-.7px}
.identity svg{width:29px;height:31px}.identity strong,.rail .selected{color:#255ff5}
.rail a:hover,.rail button:hover{background:#f4f7fc}
.rail .here{background:#edf3ff;color:#2155d8;font-weight:650}
.branch{position:relative}.branch button{position:absolute;right:0;top:0;padding:0 9px}
.children{border-left:1px solid #dce3f0;margin:3px 0 20px 21px;padding-left:10px}
.children a{font-size:13px;min-height:38px}.children .selected{font-weight:700;background:#f5f8ff}
em{margin-left:auto;background:#fff0d7;color:#93530c;border-radius:6px;padding:1px 7px;font-style:normal}
.collapse{margin-top:auto;justify-content:flex-start}
.mini .rail span,.mini .branch button,.mini .children,.menuOpen{display:none}
.canvas{min-width:0;display:flow-root}
.canvas :deep(.route-help){float:right;margin:7px 4%;height:32px}
@media(max-width:1040px){
.shell{padding:0}.rail{display:none;width:225px}.mobile .rail{display:flex}
.menuOpen{display:flex;margin:16px 4%;font-size:16px;font-weight:bold}.veil{position:fixed;inset:0;background:#14244466;z-index:44}
}
</style>
