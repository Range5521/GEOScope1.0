# 智能诊断首版 · 运行与交接

项目根目录使用 PowerShell。升级旧环境前先结束在途任务，停止旧 Worker 后重新启动。仅刷新浏览器不会更新常驻 Worker。

```powershell
.venv/Scripts/python -m pip install -r backend/requirements.txt
.venv/Scripts/python -m backend.app.monitoring.db
./start-monitoring.ps1
```

打开 http://127.0.0.1:5173/diagnosis 。后端读取 backend/.env 的 AGENT_1001_DEEPSEEK_API_KEY，模型从 AGENT_1005_MODEL 回退至 AGENT_1001_MODEL。PDF 默认使用 Windows 微软雅黑，其他环境用 GEO_PDF_FONT 指定支持中文且允许嵌入的 TrueType 字体。迁移版本 diagnosis_003，表结构见 backend/migrations/versions/v003.py。

## 使用

1. 在有已联网监测回答的项目下选择批次。也可从品牌监测报告跳转。基础模式只调用 DeepSeek 分析历史数据。深度模式额外采集主站静态 HTML，竞品需明确勾选。预览不会采集或调用模型。
2. 确认前检查域名、口径和数据范围。确认后会提交问题、回答摘要、品牌和可用网页片段给 DeepSeek，实际用量计费。不要提交敏感内容。可关闭页面后从诊断历史重新进入。
3. 查看分组指标、来源和样本原文。曝光、竞品和内容主题为 AI 研判，需对照事实核实。通过 H 审核的建议进入草案，证据编号 s 对应 monitor_item.id，p 对应 diagnosis_web_page.id。部分报告也可导出。
4. 优化任务按项目列出，核查报告后确认或忽略。手动填写执行记录、复测结论并流转。不会自动生成文章、对外发布或启动监测。
5. Worker 中断后 running 转 uncertain，需确认可能重复计费后恢复。预算暂停可追加额度。取消会等待在途请求结束。

## 实现与设计差异

- frontend/src/Diagnosis.vue 单页切换任务和报告。接口见 backend/app/diagnosis/router.py 与本机 /docs。新建返回 id，确认草案按 issue_id、version、status=pending、action、note 及 Idempotency-Key。历史和问题首版直接返回列表，未做分页。
- data.py 复用监测 report 和 score，按 answer_id 去重，跨口径不合分。渠道按域名规则粗分，同一回答的来源不自动归属竞品。域名频次跨选定样本汇总。
- Agent 1005 在 backend/app/agents/agent_1005.py。LangGraph State 按节点字母保存结果，Job 持有运行上下文。每次只领取一个诊断任务。并行调用在进程内预留预算，按实际返回用量结算，网络故障时外部账单可能不同。成功节点按编号和轮次缓存。恢复复用完成输出及已落库页面，不支持指定任意节点重跑。已发布报告重做需新建诊断。
- 统计使用完整有效样本，推理限制为每条问题前 250 字、回答前 160 至 1600 字、前六个品牌事实、每个有效页面前 500 字。网页受 robots、网络、同站范围、缓存和静态 HTML 限制。未知不代表未引用，页面片段未覆盖不代表官网没有此内容。
- 任务通过诊断批次关联项目，草案内容用 JSON 保存，确认后独立流转。PDF 来自固定快照，包含指标、研判、审核后建议、引文和样本索引，不含后续任务编辑。

## 回归

```powershell
.venv/Scripts/python -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.venv/Scripts/python -m unittest discover backend/tests
```

使用独立空闲测试库。默认模型和网页为测试替身。显式设置 GEO_LIVE_1005=1 后运行 backend.tests.test_diagnosis 将对基础诊断示例产生真实模型费用，深度分支仍使用测试替身。
