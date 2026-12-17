# 第四阶段 · 质量校验、入库和人工核验

## 操作

打开 /knowledge，选择知识库、采集历史和抽取历史，在候选列表下方点击「校验并入库」。确认后，页面可关闭，后台 Worker 按条执行。迁移不会主动处理旧候选。内部知识保留内部可见性。文档授权向量化后，当前版本引文会发送千问，可能产生费用，与 D 的临时语义匹配开关独立。

查看「待核验」筛选，展开核验单，核对来源、冲突项、在用版本及评分。采用新值会替换同一属性槽位的旧值。拒绝、保留原值都不发布本条。修订属性和分期共存需要引文支持，日期区间是否重叠由人判断。合并和独立建实体用于身份区分。补资料、重抽只登记后续要求，由用户重新选择资料或文本块并确认付费。提交过期时重新打开核验单。撤回实体前先撤回关联属性与关系。恢复申请重新使用当时的候选证据，按当前规则复核，生成新版本。

## 代码与一致性

- Alembic knowledge_007 新增正式对象、版本与证据、核验任务、审计、断点、索引事件。升级执行 `.venv/Scripts/python -m backend.app.monitoring.db`，重启独立 Worker。API 注册在 backend/app/main.py，两个任务循环注册在 monitoring/worker.py，共用已有 MySQL 单 Worker 锁。
- knowledge/reviews.py 按候选唯一建任务。前端 Publication.vue 轮询按条统计，状态可同时存在已入库与待核验。候选与正式记录分离。恢复使用带 restore_from 的新候选，原始 C/D 列表过滤恢复项。
- publication.py 每项一个事务，锁定空间，实体优先。LangGraph E 分流到 F 或 G。quality.py 校验原句偏移、名称、标识、可见性、端点、单位、最新资料及风险提示。权重按 agent-1006.md，分值为规则评分，来源类型仅作启发式参考，不能证明内容权威或真实。分数 ≥90 且无问题才自动入库。敏感信息检测采用正则，用户仍需在上传前脱敏。人工决定重走校验，缺证据、标识硬冲突、未核实端点等仍拦截。端点获批自动重验相关待审条目。
- review_thread.py 用独立线程 kb:{space}:review:{task} 调用 interrupt。每次驱动从 MySQL kb_checkpoint 恢复 LangGraph 序列化的命名空间、父检查点、写入和通道数据，完成后与任务一起提交。InMemorySaver 只作为一次事务的缓冲区。格式 v1 依赖当前 LangGraph 存储结构，升级前要验证旧断点兼容。决定提交后由 Worker 通过 Command(resume=审计ID) 恢复，重新验证失败则修订号加一并再次暂停。进程崩溃回滚该次事务，重启后继续。技术失败三次进入 failed。
- F 以实体、属性或关系为单位写 kb_version。属性按主体、谓词、范围和期间定位。替代时保留历史版本和证据，等值合并保留多来源。索引事件同事务入队。indexing.py 按模型与维度分集合，证据主键作为向量 ID，按 evidence 授权。仅发送引文，向量写入前再校验。千问成功后暂存向量用于重放，Milvus 成功后清空。失败退避，最多五次。付费调用结果不明标 uncertain，手动重试可能重复计费。新版本继承的获准证据也会重新向量化。
- MySQL 的 active 是正式版本依据。撤回或替代立即失效，异步删向量。未来检索必须在回传前用 indexing.eligible 复核每个命中，并校验空间、请求者权限和业务有效期。此阶段未实现问答、全库图谱、定期全量对账或自动解析任意自然语言日期区间。

## API 增量

前缀 /api/v1/knowledge。写操作带 Idempotency-Key。提交发布按候选去重，决定按任务与请求键去重。

| 请求 | 说明 |
| --- | --- |
| POST、GET /extractions/{j}/publication | 创建任务、读取任务和索引状态 |
| POST /extractions/{j}/publication/retry | 重试技术失败及结果未知的向量请求 |
| GET /spaces/{k}/reviews、GET /reviews/{i} | 待核验列表、核验详情、当前版本与审计 |
| POST /reviews/{i}/decision | decision、expected_version、baseline、reason、evidence_ids（原文本块 ID 数组）、可选 patch 和 target_version。过期返回 409 |
| GET /versions/{v}/evidence | 正式快照、来源、位置、原句 |
| POST /versions/{v}/withdraw、POST /versions/{v}/restore | 撤回或发起恢复核验 |

## 回归

```powershell
.venv/Scripts/python -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.venv/Scripts/python -X utf8 -m unittest discover backend/tests
```

test_publication.py 在独立测试库构造候选，覆盖 95/5 分流、重复决定、拒绝、错误证据、修订失败再次中断、旧页面冲突、历史恢复、依赖重验、未授权跳过索引和撤回。默认模拟千问与 Milvus。单独设置 GEO_LIVE_INDEX=1 后运行 backend.tests.test_publication.Publication.test_index 将使用一条合成产品名调用真实向量服务，在随机临时集合中校验写入、查询、撤回及删除。测试不要求发送用户资料。
