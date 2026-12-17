# 第二阶段 · Agent 1007 与真实创作任务

## 本机使用

沿用[第一阶段启动方式](phase-1.md)。升级前备份 MySQL，在项目根目录执行以下命令。content_010 在 content_009 之上新增三张表。升级后应让后端和监测 Worker 都重新加载代码，旧版常驻 Worker 不会自动发现新增任务。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

新版 monitoring.worker 自带内容循环。若旧监测进程仍在处理业务，可在独立终端临时执行 `.\.venv\Scripts\python.exe -m backend.app.content.worker`。新监测进程接管后退出临时进程。浏览器关闭后任务继续，电脑关机则停止。回退应用时先停止内容任务，保留新增表及迁移版本，旧版迁移器不能识别新 head。

模型读取 backend/.env，写作按 AGENT_1007_DEEPSEEK_API_KEY、AGENT_1001_DEEPSEEK_API_KEY、DEEPSEEK_API_KEY 的顺序取用，模型按 AGENT_1007_MODEL、AGENT_1001_MODEL、deepseek-flash 回退。联网搜索沿用监测的 DeepSeek 凭据及原生搜索接口。可选语义检索沿用知识工程的千问向量服务与 Milvus。密钥不得写入任务、前端和 Git。

## 实际流程

1. 在品牌监测中新建项目，进入品牌知识工程绑定相符主品牌。需要公开、生效、允许模型使用、证据仍有效的记录。工作台显示可用证据数，具体选题可能只命中其中一部分。
2. 进入内容创作，选择项目。知识库生成可从监测问题导入或每行输入一项，最多 10 篇，每个选题至多 500 字。可指定文体、强度、关键词和受众。
3. 手动稿沿用第一阶段同步保存。打开已保存版本后点击“润色为新稿”，确认当前版本再调用模型。输入上限 12000 字，结果独立保存，保留原文。
4. 竞品改写从最近 50 个监测样本的来源、已保存参考、公开 URL 或自有片段开始。独立 AI 检测结果页也能保存项目来源链接。监测明确引用与仅搜索返回分别标注，不自动认定属于某一竞品。点击保存并预览，核对归属和使用权限后再提交。网页读取沿用 diagnosis.web 的受限静态抓取，失败时可提供有权使用的摘录，最长 6000 字。
5. 默认不开启网页检索或向量调用。选中语义检索后，发送选题给千问生成查询向量，融合本地排序与授权索引命中。无有效索引或服务不可用时回退本地检索。选中联网后仅在出现缺口时查询，最多两轮，每轮一次搜索、最多读取三个候选网页。原网页不可读时仅保留带明确引用位置的模型摘要并提示待核实。禁用联网时不会执行补缺搜索，用户主动预览参考网址仍会读取该页面。
6. “最近生成任务”最多展示 100 条记录，按篇轮询。失败或暂停可补充要求后继续，重跑会重新检索及调用模型，可能再次计费。工作台记录写作与规划模型返回的 tokens，不含原生搜索和向量费用。取消阻止后续保存，已发出的请求可能计费。
7. 打开生成稿，在正文下查看依据。K 为知识证据，W 为联网背景。生成版本的依据只对应当时的文字，编辑后请回到原版本查看。仅验证证据编号和正文片段可定位，事实是否完整且得到充分支持仍需复核。没有自动审核或发布。

## 开发交接

- backend/app/agents/agent_1007.py 以 LangGraph StateGraph 编排意图解析、参考角度提炼、品牌检索、提纲规划、缺口路由、联网、写作和证据关联。参考原文仅供提炼，后续写作使用角度。输入来自外部的指令均视为资料。
- backend/app/content/worker.py 对任务加行锁，15 分钟租约，执行上限 800 秒。进程中断后租约过期转暂停，不自动重复消耗。恢复使用原任务 ID 和补充说明从头运行图。开始、写作前与保存前复查知识权限和快照。生成文章、V1、结果映射同事务提交。
- content_reference 保存来源、样本 ID、链接、摘录及去重摘要。content_batch 用项目、所有者和幂等键防重。content_job 与 content_generation_task 一对一，保存输入、尝试次数、节点轨迹和结果快照。前端组件在 frontend/src/content/，检测来源入口为 SaveSource.vue。
- 后续 1008 应重读当前有效证据，逐条核实主张，检查未标注事实、过期知识、网页摘要、原创性和披露风险。不得把生成完成视为审核通过。

### 增量 API

前缀 /api/content。读取和任务操作携带 project_id 查询参数，创建批次和保存来源在请求体传项目。所有操作在单机 owner_id=1 下验证归属。

| 请求 | 作用 |
| --- | --- |
| GET /knowledge | 匹配的 space_id 与可用证据数 |
| GET /references、POST /references、GET /references/{id} | 来源候选与保存、预览，首次预览按需读取并缓存片段 |
| POST /batches | 携带 Idempotency-Key，返回 202、batch_id、task_ids |
| GET /batches、GET /batches/{id} | 最近任务或单批任务列表 |
| GET /tasks/{id} | 任务状态、节点轨迹和完成结果 |
| POST /tasks/{id}/resume 或 /cancel | 提交当前 attempt，恢复可附 supplement，过时或重复操作返回 409 |
| GET /articles/{id} | 生成版本包含 generation.claims 和 generation.evidence |

```json
{
  "project_id": 4,
  "brand_id": 39,
  "items": [
    {"mode":"knowledge","topic":"品牌成立时间如何核实？","allow_web":false,"semantic":false},
    {"mode":"manual","topic":"润色成一则简短问答","article_id":1,"version_id":1},
    {"mode":"reference","topic":"介绍品牌起点","reference_id":2,"rights_confirmed":true}
  ]
}
```

示例 ID 需换成本机实际值，参考模式必须先确认权利。历史规划中的 targets 和 reference_ids 数组未在本阶段启用，单篇使用一个 reference_id。

## 验收

使用 [第一阶段测试](phase-1.md) 的独立测试库环境，执行 `.\.venv\Scripts\python.exe -m unittest backend.tests.test_content backend.tests.test_1007 -v`。可选设置 GEO_LIVE_1007=1 运行真实小额付费样本，默认跳过。前端在 frontend 目录执行 npm.cmd run build。

本机验收在独立监测项目中绑定已有知识库，执行一次真实监测。三种创作入口和联网补缺均取得草稿，保留手动原稿。联网任务首次缺证暂停，补充要求后恢复，并同时取得品牌与网页证据。可选 Milvus 语义检索未纳入此次真实调用验收。
