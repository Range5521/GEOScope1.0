# 状态、人工核验与恢复

建议 BrandKnowledgeState 使用 TypedDict 描述图状态，Pydantic 校验跨节点对象。示例为 E 后两条候选分流。

```json
{
  "run_id":81,"space_id":3,"thread_id":"kb:3:run:81","snapshot_version":16,
  "document_ids":[7],"chunk_ids":[42],"candidate_ids":[9,10],
  "matches":{"9":21},"conflict_ids":[5],"approved_ids":[9],"review_ids":[10],
  "stored_version_ids":[],"usage":{"input":0,"output":0},"errors":[],"status":"running"
}
```

分支按候选 ID 与修订号合并，不拼接重复输出。模型、提示词、本体、解析器和嵌入版本随运行快照冻结。节点记录以 run_id、节点、输入哈希、尝试号标识。原件、长文本、向量及密钥不进 State。

## 不阻塞合格条目

1. 主图 E 事务内写入分流结果。通过集合交 F，冲突集合逐条生成唯一核验任务和独立子图线程 kb:{space}:review:{task}。不在主图同步等待所有人工响应。子图由 Worker 分别调度。
2. G 调用 interrupt，仅传可序列化的冲突摘要和证据 ID。任务创建须先完成且幂等。使用 MySQL 持久化 Checkpointer，验证 checkpoint、pending writes、命名空间和序列化版本，禁止用进程内存作为唯一存档。
3. 用户选保留原值、采用新值、修改、合并、拆分、分期共存、补资料、重抽或拒绝，提交 decision、expected_version、reason、修订值和证据 ID。后端复核归属与版本。相同幂等键只处理一次，过期决定返回 409。
4. 后台以同一 thread_id 和 Command(resume=...) 恢复。恢复时节点可能从头执行，付费请求、创建任务等副作用不能置于中断前重复执行。参考 [LangGraph 中断文档](https://docs.langchain.com/oss/python/langgraph/interrupts)。
5. 拒绝保留审计。其他决定按工作流重新校验，缺证据不能强行通过。再次失败更新修订号并等待下一次人工决定，不自动循环。F 只提交当前批准版本，旧值转 superseded，回滚也创建新版本。

运行状态 queued、running、waiting_review、partial、succeeded、failed、cancelled、uncertain。分别统计已发布、待核验、拒绝和技术失败。已发布知识不因取消被删除。重启时恢复已完成步骤；已发送但响应未知的付费调用先标 uncertain，由用户确认后重试。
