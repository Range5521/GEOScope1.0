# 第三阶段 · Agent 1008 母稿审核

## 使用和运行

在[内容创作](http://127.0.0.1:5173/content)打开已保存的文章，展开“内容审核 1008”。默认仅审阅。勾选自动修订后，1007 可以追加新版本并交给 1008 复审，单次提交最多三次自动修订。原版本及报告可从版本记录回看。若页面提示有新版，点击打开最新稿。复核意见可退回作者，AI 通过后才允许确认母稿。平台稿、图片、发布与平台声明检查留待后续阶段。

从仓库根目录运行。升级前先备份 MySQL。原先启动的后端和 Worker 需重新加载代码，已有服务占用端口时启动脚本不会替换旧进程。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

新版监测 Worker 在 content.worker.loop 中同时启动生成和审核两个循环。如果旧 Worker 尚在执行任务，可临时运行 `.\.venv\Scripts\python.exe -m backend.app.content.reviews`，完整服务重启后退出临时进程。回退时先停止新任务，保留 content_011 表与迁移记录，旧迁移器无法识别新版本。

可在 backend/.env 设置 AGENT_1008_MODEL 和 AGENT_1008_DEEPSEEK_API_KEY。默认读取 AGENT_1001_MODEL 和已有 DeepSeek 凭据。修订使用 Agent 1007 模型配置。审核会将选题、标题、正文、公开依据和相似片段发给 DeepSeek。正文上限 12000 字，提交前检查常见密钥、手机号及身份信息格式，仍需使用者核对脱敏。每次审核遇到输出格式错误最多补试一次，单次开启自动修订最多四次审核和三次修订。用量只统计模型返回的文字 tokens，向量用量另计。

## 处理规则

- backend/app/content/reviews.py 从文章版本重新查询项目、主品牌、有效公开且允许模型使用的知识、原生成任务和参考来源。对原稿使用的 W 证据重新读取网页，无法读取时阻断。生成时的网页摘要不能直接作为审核凭据。快照在保存结论和人工确认时复核，知识变化后请重新审核。
- backend/app/content/originality.py 使用连续十字符片段集合计算本篇与同项目其他稿件的重合率。对比最近 200 篇其他稿件的当前版本和本篇关联的竞品片段。正文至少 50 字且重合率达到 65% 时阻断。可选千问向量查重按 700 字分段，只为勾选过的版本生成向量。独立 Milvus 集合按库名、模型和维度区分，项目过滤后回查 MySQL，余弦相似度至少 0.82 的候选仅作提示。服务不可用时标注降级。检查范围不包括全网版权检索。
- backend/app/agents/agent_1008.py 用 LangGraph 独立提取事实并核验。事实准确、证据覆盖、意图匹配、结构、原创性、品牌一致性、合规分别为 25、20、15、10、10、10、10 分。总分由服务端求和，存在阻断项时即使满分也不能确认。校验引文定位、来源键、品牌依据、重复、缺失披露及导购链接。语义判断依赖模型，仍需人工核对。
- 至少 90 分且无阻断项进入待确认。其他稿件在授权自动修订时，75 分起定向修改，低于 75 分重新规划。无有效证据、知识冲突或无法核实网页直接交人工。修订只写新版本，复审独立重新提取事实。修订失败保留已取得的报告。报告中的行号以正文首行为 1，标题为 0。
- MySQL content_review 每次审核一行。previous_id 连接自动修订链。行锁和版本检查防止并发覆盖。租约 12 分钟，超时后需核对用量再手动重试。自动链状态为 queued → running → revised → 下一次审核，终态包括 passed、manual、failed 和 outdated。人工结论为 approved 或 returned。修改、恢复均重置草稿状态，再次审核旧确认失效。后续发布模块必须复查当前版本、最新审核与知识快照，不可直接依赖列表状态。

## 接口

前缀 /api/content，均需 project_id 查询参数。仅允许当前项目及主品牌范围的版本。

| 请求 | 参数与结果 |
| --- | --- |
| POST /versions/{vid}/review | 必传 Idempotency-Key，请求体 auto_revise、semantic 均为布尔值，默认关闭。202 返回审核 id |
| GET /versions/{vid}/reviews | 当前版本 ID 和最近 20 次报告，包含节点、分数、问题、依据、查重和人工意见 |
| POST /reviews/{rid}/decision | decision 为 approve 或 return，退回时 note 必填。旧版本、过期快照和未通过的批准请求返回 409 |

## 测试

按[第一阶段](phase-1.md)初始化独立测试库并设置 GEO_TEST_MYSQL=1。执行 `.\.venv\Scripts\python.exe -m unittest backend.tests.test_review backend.tests.test_content backend.tests.test_1007 -v`。前端在 frontend 执行 `npm.cmd run build`。浏览器测试沿用第一阶段说明。付费模型和项目数据不作为离线回归的前提。
