# 拟议接口 · /api/v1/knowledge

| 方法及路径 | 契约 |
| --- | --- |
| POST /spaces、GET /spaces | 独立建库或列出可访问空间 |
| PUT、DELETE /spaces/{s}/projects/{p} | 绑定或解绑，校验所属用户与品牌，切换主库需显式确认 |
| POST /spaces/{s}/documents | multipart 文件、URL 或文本，提交来源、可见性及外发许可。返回文档 ID 和版本 |
| GET /spaces/{s}/documents、GET /documents/{d} | 资料列表、版本、解析状态和受控原文预览 |
| POST /spaces/{s}/runs/preview、POST /spaces/{s}/runs | document_ids、处理范围、快照哈希，预览用量和外发范围。确认后 202 返回 run_id |
| GET /runs/{r}、GET /runs/{r}/nodes | 统计、节点状态、费用、错误、待审数、向量同步状态 |
| POST /runs/{r}/cancel、POST /runs/{r}/retry | 版本校验和可能重复计费确认 |
| GET /spaces/{s}/entities、GET /entities/{e} | 类型检索、属性、别名、版本和来源 |
| GET /spaces/{s}/graph | root、depth、type、limit，返回有界节点与边 |
| GET /spaces/{s}/reviews、GET /reviews/{id} | 冲突列表、对照原文和建议 |
| POST /reviews/{id}/decision | decision、expected_version、reason、patch、evidence_ids，后台恢复子图 |
| GET /versions/{v}/evidence、POST /versions/{v}/restore | 核对历史证据、创建回滚候选并重新校验 |
| POST /spaces/{s}/search、POST /spaces/{s}/ask | query、scope、limit，返回知识、来源、引用和检索状态 |

写入及付费操作使用 Idempotency-Key，重复请求返回原结果，同键不同内容 409。所有资源重新检查空间归属，越权按 404、输入无效 422、版本冲突 409、过大文件 413。后端生成 thread_id，不允许客户端任意恢复其他线程。
