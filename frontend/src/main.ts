import {createApp} from 'vue'
import Shell from './Shell.vue'
import App from './App.vue'
import {createRouter, createWebHistory,RouterView} from 'vue-router'
import 'element-plus/es/components/dialog/style/css'
import './style.css'
const router=createRouter({history:createWebHistory(),routes:[
  {path:'/',redirect:'/detection'},
  {path:'/detection',component:App},
  {path:'/keywords',component:()=>import('./Keywords.vue')},
  {path:'/diagnosis',component:()=>import('./Diagnosis.vue')},
  {path:'/content',component:()=>import('./content/Studio.vue')},
  {path:'/accounts',component:()=>import('./content/Accounts.vue')},
  {path:'/publications',component:()=>import('./content/Publications.vue')},
  {path:'/knowledge/:spaceId(\\d+)?/:page(overview|documents|runs|entities|graph|reviews|search)?',component:()=>import('./Knowledge.vue')},
  {path:'/monitoring/:id(\\d+)?',component:()=>import('./monitoring/Monitor.vue')},
  {path:'/:pathMatch(.*)*',redirect:'/detection'}
]})
router.afterEach(to=>{
  const title=to.path==='/diagnosis'?'智能诊断':to.path==='/keywords'?'智能关键词挖掘':to.path.startsWith('/monitoring')?'品牌监测':'AI 可见性检测'
  document.title=(to.path==='/publications'?'发布任务':to.path==='/accounts'?'发布账号池':to.path==='/content'?'内容创作':to.path.startsWith('/knowledge')?'品牌知识库':title)+' · GEO Scope'
})
createApp(Shell).use(router).mount('#app')
