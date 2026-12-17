# 05 品牌知识工程 · 已确认方案 V1

六个阶段已实现。参见[基础环境与资料管理](run.md)、[采集清洗与任务恢复](ingestion.md)、[实体抽取与匹配](extraction.md)和[质量校验、入库与人工核验](publication.md)。Agent 1006 的 A/B、C/D 与 E/F/G 通过清洗块、候选记录及用户确认衔接。第五阶段请读[知识工程工作台](workspace.md)。第六阶段请读[检索与问答及智能体联动](retrieval.md)。

| 决策 | 实施范围 |
| --- | --- |
| 1B 知识库归属 | 品牌知识库独立存在，可关联多个监测项目。解除关联不删除原库 |
| 2 Milvus | 在现有 MySQL 8.4 基础上引入 Milvus 管理向量。关系和知识版本留在 MySQL |
| 3B 资料 | 官网、指定 URL、PDF、Word、Excel、TXT、Markdown、人工录入 |
| 4A 推理 | 所有生成、语义审核及问答使用 DeepSeek，复用后端密钥 |
| 5B 校验 | 无冲突的高质量知识自动发布，其余按条目进入人工核验 |
| 6B 文件 | 原件保存在本地，MySQL 保存元数据、清洗内容、证据和知识 |
| 7B 问答 | 首版提供知识库问答，每条事实可回溯原文。资料不足明确说明 |
| 8B 导航 | 全站改为左侧可折叠一级、二级导航，保留现有路由 |
| 补充 1A | Windows 本机使用 Docker 部署 Milvus Standalone |
| 补充 2C | 阿里云百炼千问 qwen3.7-text-embedding，1024 维，北京地域，按实际调用计费 |

## 开发次序

1. [存储与部署](storage.md)及[服务契约](api.md)。先贯通独立建库、项目关联、文件版本、本机 Milvus 连接与第三方向量 API 联调。
2. [资料与知识本体](ontology.md)。完成 A/B，验证页码、表头和原文定位。
3. [七节点工作流](agent-1006.md)。完成 C/D，用真实 DeepSeek 样本验证实体和事实。
4. [状态与人工核验](state.md)。完成 E/F/G，验证部分发布、断点恢复及索引同步。
5. [页面与交互](frontend.md)。完成全站侧栏、知识管理、执行进度、图谱和审核。
6. [检索与问答](retrieval.md)。接入现有 Agent，并按[验收清单](testing.md)回归。

每阶段以可复现实测为交付依据。沿用本机单用户、FastAPI、Vue 3、独立 Worker 和后端环境变量。参考[诊断模块](../diagnosis/run.md)及[监测模块](../monitoring/run.md)。
