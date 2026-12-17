# 第一阶段 · 手动创作与资产库

## 本机启动

在项目根目录使用 PowerShell。沿用[监测配置](../monitoring/run.md)和 backend/.env 中的 MySQL 连接。首次安装或升级时运行迁移，随后启动应用。若已运行旧版后端，需重新加载应用以注册新路由。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

打开[内容创作](http://127.0.0.1:5173/content)。也可在 frontend 目录执行 `npm.cmd run build` 后启动 FastAPI，使用 8000 端口访问同一路径。手动保存不依赖 Worker、Milvus 或外部模型。

1. 选择未归档项目，自动使用主品牌。首次使用需先在品牌监测中创建项目。选择已启用的问题会在标题为空时填入问题，也可自由写作。
2. 填写非空标题和正文，点击保存。标题最多 200 字，正文最多 10 万字。Markdown 原文保留空白。页面地址带 project 和 article，可刷新重开。未保存修改有离开提示，无自动保存。
3. 继续修改保存为 V2。打开版本记录，选择 V1 只读预览，确认恢复后产生 V3。资产库按最近修改排序，支持标题搜索和每页 20 条分页。
4. 两个窗口打开同一篇，先保存一个，再保存另一个。后提交的窗口应保留本地文字并提示冲突，复制内容后重新打开再合并。历史稿不会覆盖其他版本。

## 已实现接口

前缀 `/api/content`。GET /projects 只列本机 owner_id=1 活跃项目及主品牌。其他 GET 和追加版本请求的查询参数必须携带 project_id。所有 POST 要求 Idempotency-Key，建议使用 UUID。相同项目同键同载荷重试返回原回执，不同载荷返回 409。无权访问返回 404。

| 方法和路径 | 数据 |
| --- | --- |
| GET /topics | 从 monitor_question 读取可用问题，免复制选题库 |
| GET /articles | 可选 q 和 page，返回 total、items |
| GET /articles/{id} | 可选 version_id，返回 current_version_id、version、history |
| POST /articles | JSON 含 project_id、brand_id、title、body_md，可选 question_id |
| POST /articles/{id}/versions | JSON 含 expected_version_id，另传 title 和 body_md 或 restore_version_id |
| GET /tasks/{id} | 查询保存回执，含 mode、status、article_id、version_id |

写入同步完成，HTTP 201 返回 article_id、version_id 和 task_id。迁移 content_009 新增 content_article、content_version、content_generation_task。任务是手动保存的事务回执，失败整体回滚。后续 AI 批次需另加队列、租约和节点状态。后端见 backend/app/content/router.py，前端见 frontend/src/content/Studio.vue。暂未开放联网生成、竞品改写、审核或发布。

## 测试和回退

仅使用名称以 _test 结尾且与项目库不同的独立测试库。测试会追加隔离样本。浏览器测试需要预先构建前端，当前 Python 环境可导入 Playwright，且本机安装 Edge。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.\.venv\Scripts\python.exe -m unittest backend.tests.test_content -v
$env:GEO_TEST_BROWSER='1'
.\.venv\Scripts\python.exe -m unittest backend.tests.test_content_browser -v
```

回退时停止写入并备份 MySQL，恢复前一版前后端，保留新增表和迁移标记。旧版 Alembic 不认识 content_009，回退期间不要执行旧迁移器。恢复新版后再执行升级。
