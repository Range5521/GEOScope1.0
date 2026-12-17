# MySQL 8.4 与 Worker

建议 Alembic 接续 keywords_002，实施前确认实际 head。只新增表，不修改监测历史。使用 backend/app/monitoring/db.py 的事务和参数化 SQL。Store.add 会自动加 monitor_ 前缀，以下表名应显式写入。各表使用 BIGINT 主键和 UTC 时间戳。

| 表 | 核心字段与约束 |
| --- | --- |
| diagnosis_run | project_id、owner_id、mode、status、request_key、payload_hash、snapshot、state、budget、version、lease_until。项目与请求键联合唯一，索引 status,id |
| diagnosis_run_source | diagnosis_id、monitor_run_id、signature、item 映射。两个 ID 联合唯一 |
| diagnosis_node | diagnosis_id、node、attempt、input_hash、status、output、usage、error_code、开始结束时间。批次、节点、尝试号唯一 |
| diagnosis_report | diagnosis_id 唯一、metrics、sections、limitations、模型和规则版本、生成时间 |
| diagnosis_issue | report_id、issue_key、type、fact、hypothesis、confidence、priority、recommendations、review_status。报告内编号唯一 |
| diagnosis_evidence | issue_id、kind、item_id、answer_id、source_id、page_id、quote、定位及统计快照 |
| diagnosis_web_page | diagnosis_id、brand_id、url、url_hash、content_hash、body、status、fetched_at。批次、品牌和 URL 哈希唯一 |
| optimization_task | project_id、owner_id、issue_id、draft_key、status、version、内容、复测问题、状态历史。问题与草案键唯一 |

关联 ID 建外键，按项目归属校验所有关联。复用 monitoring/worker.py 进程和独占锁，独立调度协程，事务内认领 queued，网络调用不占用事务。租约过期按[恢复协议](state.md)处理。归档前阻止未结束诊断，归档后只读。

状态为 queued → running → succeeded / partial / failed。另支持 paused、uncertain、cancelling、cancelled。取消后不发新请求，已发请求可能计费。报告、问题、证据和待确认草案同事务发布。重新诊断新建批次，已发布报告不可覆盖。
