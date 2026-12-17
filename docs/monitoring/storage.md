# MySQL 8.4 存储与后台执行

## 进程与配置

浏览器 → FastAPI → 本机 MySQL ← 独立 Python worker → 模型平台。浏览器不持有任务执行权。FastAPI 提交任务后立即返回，worker 独立启动，不挂在请求或热重载生命周期中。首版建议单 worker、同时执行两个样本、每个平台最多一个在途请求。1001 和 1002 共用 DeepSeek 限流。此处仅提供设计，不执行建库或迁移。

建议环境变量 MYSQL_HOST、MYSQL_PORT、MYSQL_DATABASE、MYSQL_USER、MYSQL_PASSWORD、DEEPSEEK_API_KEY、OPENAI_API_KEY、QWEN_API_KEY。沿用 AGENT_1001_DEEPSEEK_API_KEY 与 AGENT_1001_MODEL，1002 默认复用分析配置，可另设 AGENT_1002_MODEL。本机显式允许 ALLOW_LOCAL_DEEPSEEK 时可沿用现有 DeepSeek 采样回退逻辑。平台不可用时阻止创建对应任务，禁止静默换模型。配置使用现有 backend/.env，不写入快照、日志或响应。

## 逻辑表

建议 InnoDB、utf8mb4、BIGINT 主键、UTC DATETIME(6) 时间戳。下表省略通用字段。项目子表用外键约束，跨项目写入由服务层及复合外键校验。历史记录禁止级联删除。大段原文用 LONGTEXT。JSON 仅保存快照、来源、证据和结构化结果，常用筛选字段独立成列。

| 表名 | 核心字段 | 约束或索引 |
| --- | --- | --- |
| monitor_project | owner_id 默认 1、name、category、revision、archived_at、active_run_id | owner_id + archived_at |
| monitor_brand | project_id、role、name、domain 可空、origin、status、first_item_id、merged_into | project_id + status，主品牌由项目事务保证仅一个 |
| monitor_brand_name | project_id、brand_id、normalized_name、display_name | 项目内规范名唯一，含被排除名称 |
| monitor_question | project_id、text、normalized_hash、enabled | 项目内哈希唯一 |
| monitor_model | project_id、provider、region、model_id、enabled | 项目内平台、地域、型号组合唯一 |
| monitor_run | project_id、idempotency_key、payload_hash、parent_run_id、status、snapshot、final_brands、cancel_requested_at、finished_at | 项目内幂等键唯一，project_id + created_at |
| monitor_item | run_id、question_id、model_config_id、stage、status、lease_token、lease_until、available_at、answer_id | 批次内问题和模型组合唯一；status + available_at + id，status + lease_until |
| monitor_answer | original_item_id、model_id、text、sources、search_status、source_status、finish、sampled_at | original_item_id 唯一，修复项可引用既有回答 |
| monitor_analysis | item_id、agent_id、model_id、prompt_version、output、status | item_id + agent_id 唯一 |
| monitor_fact | item_id、brand_id、mention、citation、prompted、ordered、rank_no、evidence、rule_version | item_id + brand_id 唯一；brand_id + item_id |
| monitor_attempt | item_id、stage、attempt_no、started_at、ended_at、error_code、usage | 项目内通过 item_id 追踪，步骤尝试号唯一 |
| monitor_worker | worker_id、heartbeat_at | 用于展示后台进程是否在线 |

批次快照冻结项目版本、品牌定义、问题全文、模型组合、分析配置标识和规则版本。最终品牌集合另存，历史报表按快照和事实表实时聚合，避免关联到修改后的名称。项目配置编辑递增 revision，批次运行时锁定品牌编辑，其他编辑仅影响下次任务。自动发现的竞品通过短事务写入名称、品牌和发现证据，发现重复名称时复用现有 ID。

## 任务状态与事务

- 提交时先锁项目行，先查幂等键。相同键相同内容返回原批次，不同内容返回 409。再校验 revision、活动批次和密钥可用性，单次事务创建批次、快照、所有样本项并设置 active_run_id。提交失败整体回滚。
- 批次状态 queued → running → aggregating → succeeded / partial / failed。取消请求置 cancelling，安全结束后 cancelled。全部无回答为 failed，有回答但部分采样或分析失败为 partial。未确认联网作为质量提示，单列覆盖数。终态与清除 active_run_id 在同一事务完成。
- 工作步骤 sample → analyze_1001 → analyze_1002 → finished。样本状态 ready、leased、success、partial、failed、cancelled、uncertain。采样失败停止该项。1001 失败仍尝试 1002。每一步落库成功再转下一步。每个模型调用前持久化尝试记录，成功结果和结束标记同事务写入。
- worker 在短事务内通过带索引的 SELECT ... FOR UPDATE SKIP LOCKED 领取就绪项，写入随机租约令牌和过期时间后提交。外部请求在事务外进行。建议租约 180 秒，每 30 秒续约，结果写入时匹配令牌和阶段，拒绝过期进程回写。空闲时退避轮询，后台心跳单独维护。参考 [MySQL 8.4 锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)。
- 重启扫描过期租约。未开始调用可重新入队，已保存回答直接恢复分析。已发出但未记录结果的调用标记 uncertain，显示可能已计费，禁止盲目重发。禁用 SDK 隐式重试。数据库幂等无法保证外部调用只收费一次。
- 取消后停止领取新步骤，在途请求落库并保留已产生的结果。聚合阶段按批次幂等重建事实表，聚合崩溃后可恢复。完成前页面仅显示进度及样本，避免用半批结果作为最终报告。
- 手动重试创建关联修复批次，冻结原配置，复制成功项的结果引用和分析快照，只补失败步骤。失败原因是密钥、配额时先提示修复。uncertain 项需明确提示再次计费。重新检测则使用当前配置完整采样。保留原批次，趋势不能将修复前后两份样本相加。

## 建议代码位置

在 backend/app/modules/monitoring 下拆分 router、schemas、models、service、repository、metrics、worker，在 backend/app/agents 下增加 agent_1002.py。将现有 1001 的证据规则提取为单测覆盖的共享函数。前端引入 Vue Router，保留 /detection，新增 /monitoring、项目详情及批次详情路由，FastAPI 静态托管同步处理前端路由刷新。数据库版本化脚本单独维护，生产库连接信息在开发阶段再配置。
