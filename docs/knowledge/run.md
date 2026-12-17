# 第一阶段 · 本机启动与交接

本文记录第一阶段的实现范围。网址采集、资料解析及当前部署步骤已更新至[第二阶段说明](ingestion.md)。

工作目录为 F:\GEOselectDemo。日常运行 .\start-knowledge.ps1 启动 Docker Desktop、本项目 Milvus、API、Worker 和 Vite。访问 http://127.0.0.1:5173/knowledge 。只需原有模块时仍可使用 .\start-monitoring.ps1。

启动知识工程时也会启动 Attu。打开 [本机向量管理页面](http://127.0.0.1:8001)，选择 GEO Milvus 连接和 default 库，在 Collections 中查看以 kb_passages_v1_ 开头的集合。容器内连接地址为 milvus:19530。按 space_id 区分知识库，使用 version_id 对照 MySQL 的 kb_version.id。建议在项目页面撤回或修订知识，直接修改向量会导致两边数据不一致。

Attu 的配置保存在独立的 attu-data 卷。仅关闭管理页面可执行 `docker compose -f compose.knowledge.yaml stop attu`，恢复使用 `docker compose -f compose.knowledge.yaml start attu`。

新环境安装 Docker Desktop（Linux 容器），配置 backend/.env，按以下顺序初始化。

```powershell
.venv/Scripts/python -m pip install -r backend/requirements.txt
.venv/Scripts/python -m backend.app.monitoring.db
.\start-knowledge.ps1
```

- 迁移 knowledge_004 创建 kb_space、kb_space_project、kb_source、kb_document、kb_submission。绑定校验项目主品牌或别名。一库可绑定多个项目，一个项目只绑定一库。解绑不删除资料。
- backend/app/knowledge/router.py 提供 /api/v1/knowledge。GET /health 检查 Milvus 连通性和向量配置，不产生模型费用。POST /spaces 传 name、brand，POST /spaces/{id}/documents 使用 multipart。二者均需 Idempotency-Key。绑定用 PUT，解绑用 DELETE，自身幂等。
- 表单字段 kind 取 file、text、website、url。文件使用 file 字段，每次一个，前端逐个提交。文本使用 title 和 content，网址使用 content。visibility 默认 internal，allow_llm、allow_embedding 分别授权，默认关闭。首版上传不外发。文本使用 UTF-8，单文件 25 MB，文字 50 万字符。Office 和 PDF 仅做基础格式检查，具体内容解析待下一阶段。
- 同库同类型按文件名、文本标题或网址识别来源。与最新版内容和权限一致则复用；变化则新增版本。原件按空间和 SHA-256 存储，默认 storage/knowledge，支持 KB_FILE_ROOT。备份 MySQL 时同时备份该目录。GET /documents/{id}/original 取回原件。网址只登记，尚未抓取。
- compose.knowledge.yaml 固定 Milvus v2.6.11，内嵌 etcd、本地 Docker 命名卷、仅绑定 127.0.0.1:19530，使用 REST v2。Docker 数据卷由 Docker Desktop 管理，与 F 盘项目目录分开。不要使用 down -v 清理数据。服务仅用于本机单用户开发。
- backend/app/knowledge/vectors.py 已封装千问向量与 Milvus 请求。第一阶段仅验证临时集合，未向正式索引写入企业资料。后续 A/B 处理原文，E/F 审核发布后再同步正式集合。七节点、知识图谱和问答尚未实现。

## 验证

```powershell
.venv/Scripts/python -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.venv/Scripts/python -m unittest discover backend/tests
```

可选真实向量测试执行 .venv/Scripts/python -m backend.app.knowledge.vectors 。会用三句示例产生千问 API 费用，创建随机集合，测试插入、过滤、排序、删除后移除临时集合。
