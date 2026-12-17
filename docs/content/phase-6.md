# 第六阶段 · 发布任务、日历和人工回执

## 本机使用

按[账号池](phase-5.md)配置监测项目和平台账号。升级前备份 MySQL 与 storage/content，根目录运行下列命令。新版监测 Worker 自动启动内容与排期循环。若旧 Worker 还在处理任务，可临时运行 `.\.venv\Scripts\python.exe -m backend.app.content.publications`，完整重启后退出临时进程。回退时停止调度并保留新增表和迁移标记，旧版迁移器无法识别新版本。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

打开[发布任务](http://127.0.0.1:5173/publications)。本阶段为人工辅助发布。系统不会调用第三方发布接口、替用户切换浏览器身份或自动点击提交。

1. 在[内容创作](http://127.0.0.1:5173/content)中确认母稿并生成平台稿，替换全部模拟底图。平台稿复审通过后，核对图文、权限和声明，点击“确认平台稿”。只有完成这些步骤的稿件才能安排发布。
2. 点击“安排发布”，或在发布任务中点“新增计划”。选择已确认的平台稿和北京时间。时间留空表示立即准备。列表和月历支持按平台、账号、状态筛选，日历按计划日期展示，点日期查看当天任务。
3. 本机 Worker 每 3 秒检查队列，关机时暂停，恢复后处理逾期任务。到期时重新检查图文，再从当前品牌和平台的池中预留账号 10 分钟。没有可用账号时等待 2 分钟再试。页面打开时轮询更新。关闭页面不停止调度，也不会发送站外通知。
4. 待确认阶段可以改期、取消、复制文案和下载 ZIP。图文包包含 title.txt、body.md、01.png 封面及 02.png 插图。知乎另提供基础富文本复制。在页面核对账号、图文与权限后勾选确认，再打开官方编辑入口。在平台核实登录身份、补齐必要标识、排版并手动提交。返回工作台点击“已在平台提交”。
5. 作品公开后，请打开公开页面核对作者身份、发布时间与内容，填写完整作品链接、实际发布时间并勾选确认。系统校验链接格式、作品 ID 和任务状态。人工核验由操作人负责，系统未联网抓取作品证明。仅成功结算后才计算配额和轮转。
6. 支持知乎 `https://zhuanlan.zhihu.com/p/数字ID` 和小红书 `https://www.xiaohongshu.com/explore/24位十六进制ID` 或 discovery/item 路径。短链应先在浏览器打开。保存时去除跟踪参数。

## 异常处理

| 场景 | 操作与结果 |
| --- | --- |
| 预留 10 分钟未确认 | 释放预留并标记预留过期。重新准备或改期，原有顺序不前进 |
| 版本变更、知识失效或图片受损 | 到期、打包与人工确认前重新验证。先修复并重新确认稿件，再取消或替换失效计划 |
| 已确认准备提交后断线 | 30 分钟无进一步记录转结果待核实。已提交等待公开超过 24 小时也转待核实 |
| 验证码、限流、拒绝、结果不明 | 记录原因并暂停该池。同一账号跨品牌保留占用。禁止直接换号重发 |
| 核实尚未提交且无审核中作品 | 填写核实依据，可用原账号重新准备并重新确认，或结束任务。原账号不可用时保持冻结 |
| 核实已公开 | 即使原稿后来变动，仍可为已确认的发布快照登记真实回执。重复通知不会重复扣减或推进 |
| 项目归档 | 必须先处理活动任务和未决回执。已发布记录与图文快照仍保留在数据库 |

## 工程交接

- backend/app/content/publications.py 负责接口、任务状态和定时调度，复用 variants.access、artwork.read 和第五阶段的 pools.reserve / settle。frontend/src/content/Publications.vue 提供列表、日历与工作台。路由为 /publications?project=项目ID&task=任务ID。
- content_014 新增 publish_task、publish_event、publish_record。调度时间、唤醒时间、当前状态保存在任务表。任务唯一键为母稿 ID 和平台，取消后新建计划复用任务 ID，旧事件保留。任务引用不可变平台稿版本。行锁、版本号和请求键防止重复操作，发布记录按平台作品 ID 去重。
- 计划到期后，预留和等待确认同一事务提交。确认时计算包含账号、图文哈希和任务版本的确认摘要，并把预留切换到提交中。公开回执、配额、轮转游标、任务与事件在同一事务完成。服务端存 UTC，前端按照 UTC+8 展示。发布配额按实际发布时间归属。
- 后续效果追踪应从 publish_record 读取已核实的标准链接、发布时间和平台作品 ID。不得把打开创作中心、导出素材或等待审核计入成功。当前阶段尚未运行自动复测。

### API

统一前缀 /api/content/publications，必传查询参数 project_id，写入传 Idempotency-Key。时间输入需带时区，响应时间为 UTC。

| 方法和相对路径 | 说明 |
| --- | --- |
| GET /options | 列出完成确认、仍匹配当前知识快照且未重复安排的稿件 |
| POST 根路径 | variant_id、revision 和可选 due_at，返回任务 ID |
| GET 根路径、GET /{id} | 项目任务列表及单条任务快照、账号、事件和回执 |
| GET /{id}/images/{slot}、GET /{id}/package | 顺序图片 0、1 和 ZIP |
| POST /{id}/actions | revision、action。提交后操作须携带 account_id。支持 reschedule、cancel、confirm、submitted、unknown、blocked、retry、not_sent、verify。核验时传 checked、url、published_at，异常操作传 note |

## 验收

在独立测试库执行 `.\.venv\Scripts\python.exe -m backend.app.monitoring.db --test`，设置 GEO_TEST_MYSQL=1 后运行 `.\.venv\Scripts\python.exe -m unittest backend.tests.test_publications -v`。构建前端并安装 Playwright 与 Edge 后可另设 GEO_TEST_BROWSER=1。测试通过本地 TestClient 处理浏览器请求，生成临时素材和模拟回执，不打开外部发布平台。
