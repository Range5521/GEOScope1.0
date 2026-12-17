<script setup lang="ts">
import {ref} from 'vue'
import type {Answer} from '../api'
import {request} from './request'
const props=defineProps<{sources:Answer['sources']}>()
const projects=ref<{id:number,name:string,brand:string}[]>([]),pid=ref(0),index=ref(0),status=ref('')
async function start(){
 try{
  projects.value=await request('projects')
  pid.value=projects.value[0]?.id||0
  status.value=pid.value?'':'请先创建监测项目'
 }catch(e){status.value=(e as Error).message}
}
async function save(){
 const s=props.sources[index.value]
 try{
  await request('references',{project_id:pid.value,origin:'detection',title:(s.title||s.url).slice(0,300),url:s.url,cited:s.cited})
  status.value='来源链接已保存，可在内容创作的竞品改写中预览。'
 }catch(e){status.value=(e as Error).message}
}
</script>
<template>
<details @toggle="($event.target as HTMLDetailsElement).open&&start()">
 <summary>保存到参考库</summary>
 <select v-model="pid" aria-label="目标项目"><option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}} · {{p.brand}}</option></select>
 <select v-model="index" aria-label="检测来源"><option v-for="(s,i) in sources" :key="s.id" :value="i">{{s.cited?'引用':'检索'}} · {{s.title}}</option></select>
 <button class="link" :disabled="!pid" @click="save">保存来源链接</button> {{status}}
</details>
</template>
<style scoped>
select{appearance:auto;margin:8px 0;text-overflow:ellipsis}
</style>
