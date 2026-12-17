# 第四阶段 · Agent 1009 平台适配与配图

## 本机使用

升级前备份 MySQL。在项目根目录执行以下命令，确保旧后端和旧监测进程重新加载代码。content_012 仅新增表。若旧监测服务仍在处理业务，可临时运行 `.\.venv\Scripts\python.exe -m backend.app.content.variants`，新版监测 Worker 已集成此循环。回退时先停止新任务，保留新增表、迁移标记和 storage/content 下的文件。

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

1. 在内容资产库打开一篇已保存母稿，完成[第三阶段审核与人工确认](phase-3.md)。仅 AI 通过时仍需人工确认。修改母稿、恢复版本、重新审核或变更知识快照均会使原适配失去确认资格。
2. 在“平台适配与配图”勾选小红书笔记或知乎文章，选择模拟、上传或万相。每个平台独立后台执行，重复创建返回同一份平台稿。关闭页面后任务继续。
3. 每份稿件包含标题、正文、封面和正文插图。默认小红书 20 / 1000 字、1080 × 1440，知乎 60 / 8000 字、1440 × 900。这些是本地编辑预设，接入发布平台时应重新核对平台限制。
4. 可编辑文案、图片文字与下次重绘用的提示词。改叠字仅重新排版，万相重绘按单图操作。可以上传有权使用的静态 PNG、JPEG 或 WebP 替换单图。最短边 240 像素，最大 1600 万像素、12 MB。点成品图可查看大图，也可下载 PNG。
5. 两张图齐备后自动交给 1008 复审。编辑、替图或重绘后独立复审，母稿保持不变。自动核验覆盖文案和程序叠加的标题、要点。底图内容、授权、示意图真实性和最终平台披露需人工检查。含模拟图时无法确认。真实图文通过后可确认平台稿，尚未发布，也未绑定账号。

## 配置与费用

- 1009 使用 AGENT_1009_MODEL 和可选 AGENT_1009_DEEPSEEK_API_KEY，未配置时复用现有 DeepSeek 配置。每平台调用文案与配图规划节点，随后调用 1008。即使选择本地模拟底图，文字模型也有费用。
- 默认使用带明确模拟字样的本地测试底图。模拟不会发起万相请求。真实出图需在 backend/.env 配置独立 WAN_API_KEY，默认 WAN_MODEL 为 wan2.6-t2i。建议按照[阿里云百炼万相文生图接口](https://help.aliyun.com/zh/model-studio/text-to-image-v2-api-reference)将 WAN_BASE_URL 设置成账号对应工作空间和地域的根路径，包含 /api/v1。修改后重新启动 API 和 Worker。不会自动读取向量密钥。
- 真实出图会把图片视觉描述发送至万相，每次适配每平台两张，每次重绘一张。开启服务水印。异步提交成功保存任务 ID，结果链接仅用于下载。任务已提交但查询失败时优先用“续查”复用任务号。原始素材按 SHA-256 落盘，成品中保留原图画面和原图哈希，重新编码后需另核对平台要求的隐式标识。
- 可设置 CONTENT_FONT_PATH 指向已授权中文字体。Windows 优先选择本机 Noto Sans SC，使用 Pillow 在底图之外排版。文字过长或缺字可编辑后保存重排。素材位于项目根目录下被 Git 忽略的 storage/content，备份时同时备份 MySQL 与此目录。

## 开发交接

backend/app/agents/agent_1009.py 定义 LangGraph 平台文案和插图计划节点，backend/app/content/artwork.py 负责异步万相、素材校验及排版，backend/app/content/variants.py 负责 API 与后台队列，frontend/src/content/Variants.vue 是工作台面板。每个分支排队前、运行时、保存前均验证项目和母稿确认状态。

content_variant 对 review_id 与 platform 唯一。content_variant_version 保存每次图文变化的独立 JSON 快照、内容哈希和复审报告。content_variant_job 保存请求键、耗时任务状态、节点、文字 tokens 和服务任务号。超时转失败，核实计费后再试。状态包括 queued、running、needs_images、manual、passed、approved、failed。后续发布模块还需绑定最终素材哈希、披露设置与目标账号并取得发布确认。

接口统一使用 /api/content，携带 project_id 查询参数，写入使用 Idempotency-Key。

| 路径 | 操作 |
| --- | --- |
| POST /versions/{vid}/adapt | targets 支持 xiaohongshu 和 zhihu，mode 为 demo、upload 或 wan，返回平台稿 IDs |
| GET /versions/{vid}/variants | 返回允许适配状态、出图配置可用性、编辑限制、当前平台稿、过期标识、任务和报告 |
| POST /variants/{id}/actions | 携带 revision，operation 为 edit、regenerate、resume、retry、review 或 approve。编辑传 copy_text 与两项 cards。重绘或续查传 slot 和 mode |
| POST /variants/{id}/images/{slot} | multipart file 与查询参数 revision。0 为封面，1 为正文插图 |
| GET /variants/{id}/assets/{sha} | 仅按项目和稿件归属读取当前成品 |

## 验收

先执行独立测试库迁移，设置 GEO_TEST_MYSQL=1 后运行 `.\.venv\Scripts\python.exe -m unittest backend.tests.test_variants -v`。协议测试模拟远端调用。功能测试检查人工确认门槛、幂等、编辑、跨项目隔离、单图重排、上传和失效。实际测试项目 4 的母稿 6 使用真实文字模型和模拟图片。真实万相付费生成未经本次验收。
