# 第五阶段 · 品牌知识工程工作台

## 使用路径

项目根目录执行 `.\start-knowledge.ps1`。打开 http://127.0.0.1:5173/knowledge 。首次使用可直接创建知识库，无需绑定监测项目。下次默认打开本浏览器上次选中的可用空间。服务沿用本机单用户、MySQL knowledge_007、Milvus 及独立 Worker。本次没有新增数据库或表。

| /knowledge/:spaceId 下的路径 | 入口 |
| --- | --- |
| overview | 在用实体、属性、关系、待审数、按 UTC 日期统计的新增版本（最近 14 个有变更的日期）、评分、索引进度、绑定项目与近期构建 |
| documents | 建库、资料授权、历史版本、项目关联、手动或自动构建。保存后自动勾选本次资料，提交之前可以取消勾选 |
| runs | 按采集批次汇总 A–G，默认显示最新抽取。点击阶段读数据，下方切换抽取历史及手动重试。可用 ?run= 选定批次 |
| entities | 按类型、名称、别名或属性值筛选在用知识。?doc= 按发布候选的来源版本筛选。点记录查历史、引文、关系和原件，支持申请修订属性、撤回、申请恢复 |
| graph | ECharts 展示实体、属性值与关系。默认仅在用知识，勾选后叠加橙色待审核项。搜索后选择实体或双击展开一层。?root= 取实体对象 ID。点边或节点查看证据，键盘可用下方清单 |
| reviews | 全库待审核列表与双栏核验。?task= 定位任务，处理后从待办中移除，历史在所属构建任务中 |

已撤回且没有在用后继的版本可通过原构建任务查看或申请恢复。修订以新的核验申请进入审核中心，在处理方式中选择修订属性。修订值必须有原文支持。实体或关系需要修正时补充资料并重新构建。对照当前值和证据后再做决定。

## 自动构建和授权

1. 选择资料。手动模式延续 A/B → 选择文本块 → C/D → 确认发布。要自动执行则勾选一键自动构建，记录范围后预览确认。不会自动处理已有历史任务。
2. POST /spaces/{k}/runs/preview 及 /runs 保留 document_ids、page_limit、preview_hash 契约。新增可选 automation 对象，包含 max_chunks（1–10，默认 3）、max_tokens（200–12000，默认 3600）、verify（默认 true）。同意自动发布时才传 automation。设置参与预览哈希，提交改变返回 409。所有资料必须允许 DeepSeek。指定网址只抓该页，官网最多 20 页，单批网页共不超过 60 页。
3. pipeline.continue_build 在采集完成的事务内从成功块按 ID 依次选取，过滤风险标记、重复哈希和超预算块。网页菜单仍可能出现。未选中任何块时不发模型请求，可手动选择。重试采集不会对已有抽取的批次再次自动提交。
4. mining.enqueue 冻结选区及模型。一个自动批次每次执行最多 max_chunks 次抽取、1 次身份复核和 1 次语义核验。正文 Tokens 按清洗分词器估算，另有提示词、模型输出及向量费用，不能当作总账单硬上限。未配置价格表，不展示推测的人民币费用。自动构建默认不开启 D 的临时千问匹配。正式发布按文档 allow_embedding 权限同步获准引文，含继承证据的向量费用另计。
5. E_semantic 是 D 后的 LangGraph 子步骤。手动模式需主动勾选 verify。最多 12 条同义谓词疑问组成一次请求，只收录符合条件的明确引文与字段。验证结果随 resolution 保存。未通过、无意见或调用失败时保留规则核验。quality.inspect 在发布时重新检查证据、数值、授权可见范围、关联实体和当前冲突。模型意见仅影响谓词逐字检查。复核失败会记录 verification_error，不单独自动补发付费请求。
6. 自动批次写入抽取成功状态时，同一事务提交每条发布任务。E/F/G 的正式版本、审批和索引遵循 [第四阶段说明](publication.md)。失败或中断的抽取需要确认重试，可能重复计费。耗时见 usage_data.elapsed_ms 和条目 quality.elapsed_ms，人工等待时间不计入执行耗时。旧任务没有计时字段时不补造。

## 后续开发入口

- frontend/src/Shell.vue、main.ts 管全站路由与导航。Knowledge.vue 按路由加载空间，Workspace.vue 展示汇总、详情、任务和审核，KnowledgeGraph.vue 按需获取图数据。复用 Ingest、Extract、Publication，提交核验继续使用 revision、baseline、证据 ID 与幂等键。
- backend/app/knowledge/workspace.py 提供 GET /spaces/{k}/workspace、/spaces/{k}/versions/{v}、/spaces/{k}/graph（root、pending、limit，前端最多 40 个节点）。前缀 /api/v1/knowledge。reviews.py 新增 POST /versions/{v}/revise。只创建核验申请，未确认时不会改变正式值。
- 当前按空间汇总并前端分页。大量知识时优先将列表筛选分页和聚合下推到 MySQL，避免轮询大响应。图谱用 MySQL 正式对象和待核验记录，不使用向量相似度推断关系。
- 后端按 run.md 运行独立库回归，新增 test_auto_workspace、test_auto_authorization。前端在 frontend 下执行 npm run build。变更 Worker 后确认无运行中任务再重启。第六阶段的检索、问答及智能体调用尚未接入。
