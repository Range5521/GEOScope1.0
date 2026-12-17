# 实施契约

平台配置、OAuth 身份核验与轮转采用[第五阶段接口和调度说明](phase-5.md)。排期与回执以[第六阶段实现](phase-6.md)为准。

本页为目标设计。手动稿接口与版本以[第一阶段](phase-1.md)为准，批量生成、参考来源与恢复以[第二阶段](phase-2.md)为准，审核和人工确认以[第三阶段](phase-3.md)为准，平台稿、配图与复审以[第四阶段](phase-4.md)为准。

以下为拟新增结构。建议后端放入 backend/app/content/，前端放入 frontend/src/content/。复用现有数据库连接与 monitoring/worker.py 的任务轮询，按类型限制并发，避免内容任务占满监测资源。迁移前核对 Alembic 当前 head。使用显式表名，避免 Store.add 自动追加 monitor_ 前缀。

## MySQL 8.4

业务数据带 id、owner_id、project_id、brand_id、created_at、updated_at，子表可由父键继承归属。平台字典全局共享，账号按所有者管理。时间存 UTC，展示转换为项目时区。列表按归属、状态、时间建索引。

| 表 | 主要字段与约束 |
| --- | --- |
| content_topic / content_reference | question_id、keyword_id、sample_id、url、cited、competitor_id、rights_status、excerpt、hash，保留来源链 |
| content_generation_task / content_generation_node | batch_id、mode、input_json、status、thread_id、lease_until、next_run_at、cost；节点按 task_id、branch、node、attempt 唯一，记录模型、模板版本、输入哈希、输出引用、错误 |
| content_article / content_variant | 母稿 current_version_id；平台稿 article_id、platform、base_version_id、current_version_id，母稿与平台组合唯一 |
| content_version / content_evidence | article_id、branch、revision、parent_id、title、body_md、asset_manifest、hash，文章分支内版本号唯一；按 version_id、claim_id 关联证据快照与正文位置 |
| content_review / content_asset | version_id、reviewer、score_json、blockers、decision、approval_hash；素材记录 provider_task_id、storage_key、sha256、layout_json、rights 和生成标识 |
| publish_platform / publish_account | platform_code、capabilities、limits、verified_at；账号含 external_id、credential_ref、status、quota、reserved_count，平台外部身份按所有者唯一 |
| publish_account_pool / publish_account_binding | platform、brand_id、cursor、active_task_id；pool_id、account_id、sort_order、enabled，池内账号唯一 |
| publish_schedule / publish_task | due_at、timezone、task_id；article_id、platform、version_id、pool_id、account_id、approval_hash、status、lease_until，文章与平台唯一，失败重试使用原任务 |
| publish_attempt / publish_record | task_id、attempt_no、request_key、external_status、error_code；成功记录 task_id 唯一，平台作品 ID 去重，保存 url、verified_by、published_at |
| content_tracking / content_audit_log | record_id、offset_days、baseline_run_id、run_id、budget、status，每回执每窗口唯一；审计保存操作者、事件、对象、时间、脱敏摘要 |

另设持久化 LangGraph checkpoint 和请求幂等记录。按 owner_id、操作、幂等键唯一，相同键不同请求体返回冲突。外部调用前记录意图，恢复时优先查已有任务。模型不支持查单且结果未知时提示可能重复扣费。MySQL 为版本、权限与任务的权威数据源，Milvus 可从授权内容重建，素材目录在公开仓库之外。

## FastAPI

建议前缀 /api/content。列表支持 project_id、status、cursor、limit。写入校验项目归属和品牌绑定，异步创建返回 202 和任务 ID。创建、恢复、提交和核验传 Idempotency-Key。编辑传 expected_version_id，冲突返回 409。无权访问的资源返回 404，输入不合法返回 422。

| 方法与相对路径 | 行为 |
| --- | --- |
| GET /topics，POST /references，GET /references/{id} | 查看选题，保存检测来源，预览归属和使用范围 |
| POST /batches，GET /batches/{id} | 提交逐篇输入，返回 batch_id 和 task_ids，查询逐篇进度 |
| GET /tasks/{id}，POST /tasks/{id}/resume，POST /tasks/{id}/cancel | 查看节点、费用与缺口，携带中断 ID 恢复，取消未提交工作 |
| GET /articles，GET /articles/{id}，POST /articles/{id}/versions | 获取母稿、平台稿、历史和证据，编辑与恢复都追加版本 |
| POST /versions/{id}/review，POST /versions/{id}/adapt，POST /assets/{id}/regenerate | 执行审核、派生平台稿或重做单图 |
| GET /platforms，POST /accounts，POST /pools，PUT /pools/{id}/bindings | 查看能力，发起授权或登记人工账号，设置账号池与顺序 |
| POST /publications，GET /publications，POST /publications/{id}/confirm | 创建计划、查询日历和候选账号，确认最终版本与身份 |
| POST /publications/{id}/verify，POST /publications/{id}/cancel | 回填链接和核验结论，取消尚未提交的任务 |
| GET /publications/{id}/tracking，PUT /publications/{id}/tracking | 查询报告，设置问题、模型、时间窗口、费用上限与启停 |

### POST /batches 示例

```json
{
  "project_id": 2,
  "brand_id": 8,
  "targets": ["xiaohongshu", "zhihu"],
  "items": [
    {"mode":"knowledge","topic":"小型工厂如何选择检测设备","question_ids":[17],"allow_web":true},
    {"mode":"manual","title":"选型清单","body_md":"先核对生产线的检测需求。","rewrite":false},
    {"mode":"reference","reference_ids":[31],"topic":"设备验收要点","allow_web":false}
  ]
}
```

默认关闭联网和自动发布。手动保存不触发付费生成。查询任务至少返回 status、node、version_id、issues、next_action、cost 和 request_id。错误码区分 KB_UNBOUND、MISSING_EVIDENCE、SOURCE_UNAVAILABLE、REVIEW_BLOCKED、ACCOUNT_REQUIRED、PUBLISH_UNKNOWN 和 BUDGET_EXCEEDED。

## 运行边界

浏览器关闭后由本机 Worker 继续执行，电脑关机期间无法运行。启动时恢复租约、检查到期任务与未决回执。未来通过存储、凭据和平台适配器替换本地实现，云端工作进程禁止共享 Windows 浏览器配置。日志和导出不得包含密钥、令牌、Cookie 或未授权知识。
