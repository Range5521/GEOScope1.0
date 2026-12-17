# MySQL、Milvus 与本地文件

## 部署建议

已确定 Windows 本机采用 [Milvus Standalone 的 Docker 部署](https://milvus.io/docs/install_standalone-windows.md)。实施前核对 Docker、磁盘、持久卷、服务端与 PyMilvus 版本兼容性，固定版本后做建集合、插入、过滤、查询、容器重启和删除测试。服务仅对本机开放。后端配置 MILVUS_URI、MILVUS_TOKEN、KB_FILE_ROOT。向量服务配置见[检索与问答](retrieval.md)。当前方案不安装或启动服务。

## MySQL 逻辑表

建议 Alembic 接续 diagnosis_003，实施前复核 head。使用独立 kb_ 表，monitoring.db.Store.add 会追加 monitor_ 前缀，勿直接用于新表。BIGINT 主键、UTC 时间、外键及空间归属检查。预留 owner_id，首版本机单用户。子表通过外键追溯空间，禁止跨库实体边。

| 表 | 关键字段与约束 |
| --- | --- |
| kb_space、kb_space_project | 名称、主品牌标识、owner_id、revision、归档时间。关联表唯一键 space_id + project_id，默认每项目只设一个活跃主库 |
| kb_source、kb_document | 类型、定位、可见性、外发许可、原件键、哈希、文档版本、采集时间。来源和版本唯一 |
| kb_chunk | document_id、序号、正文、清洗哈希、来源位置、原文映射。文档和序号唯一 |
| kb_pipeline_run、kb_pipeline_node | 幂等键、快照、状态、租约、节点输入哈希、尝试号、输出引用、费用、异常 |
| kb_checkpoint 及写入表 | thread_id、namespace、checkpoint_id、父版本、序列化内容和待写记录。按最终适配器细化 |
| kb_candidate | 运行、候选类型、抽取原文、匹配目标、分数、硬冲突、修订号和处理状态 |
| kb_entity、kb_entity_alias | 类型、标准名、业务标识、别名规范值。允许同名不同实体 |
| kb_fact、kb_relation | 主体、谓词、值或客体、范围、有效期、当前版本。关系端点必须同库 |
| kb_version、kb_evidence | 对象类型和 ID、版本、前身、快照、状态、证据定位及引文。每个版本独立保留证据 |
| kb_review_task、kb_audit_log | 每候选修订唯一核验单、线程号、决定、操作者、前后值、时间、理由 |
| kb_index_event | 版本、操作、嵌入版本、状态、重试次数、错误。以操作、版本和目标索引去重 |

## 索引一致性

- MySQL 决定发布状态和访问范围。F 同事务提交版本、证据、审计和待同步事件。文件按哈希校验恢复。Milvus 不保存凭据或整份原件。
- 集合建议 kb_passages_v1。确定性主键取空间、版本、块、子块序号和嵌入版本的哈希。字段含 space_id、version_id、chunk_id、entity_id、visibility、embedding_revision 和向量。仅索引已发布知识及其获准证据片段，不索引无关段落。
- Worker 幂等 upsert 或删除。写入前和召回后均向 MySQL 校验当前版本、权限及有效期。归档、撤回或收紧权限立即在 MySQL 生效，并异步清除旧向量。断连时显示待同步，允许精确查询，不回滚已批准知识。
- 失败退避、死信告警、定期按版本对账。更换向量模型时另建集合，回填核验后切换并保留短期回滚路径。备份 MySQL 与原件，验证可从有效证据重建索引。
