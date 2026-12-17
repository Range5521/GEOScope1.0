# GEO Scope

面向中文市场的本地 GEO 品牌分析工作台。可检测模型回答中的品牌提及和官网引用，批量监测竞品，挖掘关键词，生成诊断报告，并从企业资料构建可追溯的品牌知识库。

前端采用 Vue 3 和 TypeScript，后端采用 FastAPI 与 LangGraph。MySQL 保存项目、任务和正式知识，Milvus 保存向量索引。独立 Worker 在关闭页面后继续执行任务。

## 本机启动

项目按 Windows 单用户环境开发。准备 Python 3.14、Node.js 22.12+、MySQL 8.4 和 Docker Desktop（Linux 容器）。在仓库根目录打开 PowerShell。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements.txt
npm ci --prefix frontend
if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

在本机填写 `backend/.env` 中的 MySQL 账号、DeepSeek 分析密钥、所需监测平台密钥和千问向量密钥。数据库账号需要具备建库和迁移权限，或预先创建对应数据库并授权。模型调用可能产生费用。

```powershell
.venv\Scripts\python -m backend.app.monitoring.db
.\start-knowledge.ps1
```

- [GEO 工作台](http://127.0.0.1:5173) · [知识工程](http://127.0.0.1:5173/knowledge) · [API 文档](http://127.0.0.1:8000/docs)
- [Attu 向量管理](http://127.0.0.1:8001) 首次访问需设置本机管理员。

## 验证与维护

在独立测试库执行回归。请确认 `MYSQL_TEST_DATABASE` 以 `_test` 结尾并与业务库不同。

```powershell
.venv\Scripts\python -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.venv\Scripts\python -X utf8 -m unittest discover backend/tests
npm run build --prefix frontend
```

本仓库不包含本机密钥、上传的原件、数据库内容或 Docker 数据卷。迁移环境时需另外备份业务数据。服务面向本机使用，请勿直接暴露到公网。

参阅[模块文档](docs/README.md)、[知识工程开发说明](docs/knowledge/README.md)和[检索与智能体接入](docs/knowledge/retrieval.md)。
