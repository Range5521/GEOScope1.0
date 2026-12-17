# 第三阶段 · 实体识别与匹配

阶段 C / D 已实现。入口仍为 /knowledge，需先完成[采集与清洗](ingestion.md)。原有部署升级需执行 .venv/Scripts/python -m backend.app.monitoring.db，将数据库迁至 knowledge_006，再在空闲时重启原有 Worker。沿用 DeepSeek 后端密钥，AGENT_1006_MODEL 默认回退 AGENT_1001_MODEL。千问与 Milvus 沿用[第一阶段配置](run.md)。

## 操作

1. 清洗完成后选择采集历史，在「实体识别与融合」展开抽取范围。每次选择同一清洗任务中 1–10 个已加载的文本块，更多文本块可在清洗结果底部加载。
2. DeepSeek 处理所选正文和歧义复核。未授权的文档版本不能选择，可重新保存授权版本并清洗。所有所选资料均授权千问时才可启用语义匹配。勾选后千问收到候选名称、类型、别名和编号。关闭语义匹配仍有 DeepSeek 抽取及必要复核费用。
3. 点击预览，确认后异步执行。关闭网页不影响任务。查看按块统计的累计用量、过滤结果、匹配依据和原文高亮。预览估算不含提示词、模型输出与复核。已消耗但调用未返回时可能无法统计。
4. 输出仅为候选。合并建议保留所有成员及原文，冲突值并列保存，不自动覆盖，不进入问答索引。第四阶段再接质量校验、发布和人工核验。

## 实际接口与执行逻辑

- backend/app/knowledge/mining.py 使用独立 LangGraph StateGraph，START → C → D → END。与 A/B 通过 MySQL 的 chunk_id 衔接，避免清洗自动触发付费。POST /api/v1/knowledge/runs/{r}/extractions 需 Idempotency-Key 和正文 {"chunk_ids":[1,2],"semantic":true,"confirm":true}。仅允许同库同批次、B 成功或部分成功的块。GET 同一路径查历史。
- GET /api/v1/knowledge/extractions/{j} 返回状态、实际可统计用量、来源、候选及决策。POST 后缀 /cancel 协作取消；/retry 需再次提交原选择并确认计费。每个 C 块在独立事务保存候选和已处理 ID。恢复跳过已完成块，未完成的 D 可能重新生成向量和复核。旧进程中断时标记 uncertain，禁止自动重复付费。
- kb_extraction 记录模型、选择、阶段和用量；kb_candidate 按 chunk_id 保存结构化 payload、原句及偏移、resolution。实体临时 ID 只在同一块内有效，跨块引用使用候选主键。引文必须原文逐字命中，检查属性值、引用 ID 和关系端点。语义是否成立仍需下一阶段验证。
- backend/app/knowledge/extract.py 先规范明确版本后缀，保留原分类。编号可从实体或有主体原句的明确编号属性得到。D 在本次所选块内按类型比较，启用语义时在临时 Milvus 集合执行同库同类型召回，正常结束即删除。正式发布库尚不存在，不跨任务合并。
- 身份判断综合名称、别名、标识、属性和向量。缺项按有效权重归一。强标识与主体一致、明确别名或同名且属性佐证才能提出合并。标识冲突保持分离，最多 12 对歧义候选交 DeepSeek 提供意见，模型意见不会直接改写身份。事实按主体、谓词、范围和时间分组，不同值或单位标冲突，重复项保留证据。未自动换算单位或判定时间区间重叠。
- 回归入口 backend.tests.test_mining。GEO_TEST_MYSQL=1 使用独立库，默认模型替身，设置 GEO_LIVE_1006=1 会向 DeepSeek、千问发送虚构资料并产生费用，需要 Milvus 在线。真实抽取有波动，固定规则测试和真实模型观察应分开记录。
