# 品牌监测中心 · 运行和开发交接

已实现项目、问题库、后台批次、竞品和报告。此文记录本机实现情况，产品文档中的原始建议与实现有出入时以此文和接口为准。

## 启动

项目根目录 PowerShell 运行 `./start-monitoring.ps1`。会复用已在运行的 8000 和 5173 服务，检查 MySQL 和 worker 心跳。访问 [监测中心](http://127.0.0.1:5173/monitoring)，查看 [接口](http://127.0.0.1:8000/docs)。原有 8765 是可选的静态预览服务，更新前端后需重新构建。三项开发进程分开运行时分别执行下面的命令。

```powershell
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
.venv/Scripts/python.exe -m backend.app.monitoring.worker
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

首次迁移或换机器时，先按 [基础安装](../run.md) 安装依赖，参考 backend/.env.example 设置连接和平台密钥，再执行下列命令。默认库 geo_monitor 和 geo_monitor_test 相互独立，需建库权限或提前建好空库。不触碰其他业务库。数据库账号建议用仅具备这两个库所需权限的专用账号。backend/.env 已被 Git 忽略。切勿将数据库密码、模型密钥或 .env 随项目分发。

```powershell
.venv/Scripts/python.exe -m backend.app.monitoring.db
.venv/Scripts/python.exe -m backend.app.monitoring.db --test
```

MySQL 使用本机 8.4、PyMySQL、SQLAlchemy Core 和 Alembic。应用读取 backend/.env，已有环境变量优先。ALLOW_LOCAL_DEEPSEEK=true 且无独立 DEEPSEEK_API_KEY 时，DeepSeek 采样与 1001 共用后端密钥。1002 默认与 1001 同型号和密钥。OpenAI、千问需自行配置 OPENAI_API_KEY 和 QWEN_API_KEY 后重启 API 和 worker。页面只返回可用状态，当前仅实测 DeepSeek Flash。未实现登录、跨用户访问控制或配额管理，限本机个人使用。

## 使用

- 新建项目，填写名称、主品牌、官网，选择已配置的型号。问题库按行导入，预览时标出重复、过长和含品牌词的问题。建议自然曝光问题避免指定品牌。
- 点击新建检测，勾选问题和模型。确认调用量后才提交。一个项目同时只允许一个活动批次。采样、1001、1002 依次执行。最大 200 份回答，每份最多三次模型调用，搜索可能另计。
- 关闭网页后任务继续。关机或停止后台进程时任务暂停。重启后尚未调用的步骤继续，未能确认返回的调用在租约到期后记为待核实，用户手动决定是否重试。取消无法撤销已发送的请求。重试创建修复批次，复用已保存的回答和成功的分析。若一份回答已有部分分析，补缺步骤会重新计算该批统计。批次记录保留原始失败原因。
- 竞品自动纳入，首次发现证据可点「来源」查阅。官网未确认时留空；修改名称、别名、官网、排除与合并仅对后续检测生效。历史计算不反向更新。品牌识别依赖模型与字面规则，同名及产品系列可能误归类。
- 点击报告指标查看有效样本与原文。仅确认联网且指标可判定的样本参与。自然曝光过滤含任一监测品牌的问题。首次有效批次显示基准，两个及以上有效批次显示趋势。修复批次替代原批次进入趋势，不重复统计。趋势取最近 30 个有效批次。批次时间按上海时区显示。

## 代码与运维

- backend/app/monitoring 目录中 db 提供连接、短事务与迁移；catalog 管理项目与规范名称；router 提供 HTTP 接口；runs 冻结快照和幂等任务；worker 调度各步骤；metrics 处理全批次回算与报表。backend/app/agents/agent_1002.py 使用 LangChain 结构化提取并检查原文片段。frontend/src/monitoring 下 Monitor 为工作台，Report 和 Trend 负责明细与图表。
- 首版使用单进程串行 worker 和 MySQL 命名锁。心跳每 10 秒一次，35 秒未更新视为离线。单次调用最多 120 秒，分析最多 60 秒，租约固定 180 秒。后台没有自动安装为 Windows 服务。修改 worker 代码或 .env 后，请在空闲时重启相应进程，等待心跳刷新。若发生中断，先检查 MySQL、进程与错误日志。
- 当前按项目加载问题与批次列表，无服务端分页。设计表中的原回答和来源保留在 monitor_answer.payload，版本信息在批次快照和分析 JSON，尝试记录以自增主键标识。未统计实际 token 费用，调用量为预估。

## 回归验证

在独立测试库迁移完成后执行。测试库名称须以 _test 结尾。使用固定数据，不产生模型费用。会保留测试项目以检查状态变化。

```powershell
$env:GEO_TEST_MYSQL='1'
.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
npm.cmd --prefix frontend run build
python frontend/tests/monitoring.py 1
```

最后一行使用系统 Python Playwright 和本机 Chrome，参数为已存在且有已联网报告的项目 ID。替换为 --live 将新建示例并消费真实模型额度。旧版单次检测浏览器脚本 frontend/tests/smoke.py 使用 8765 预览端口。
