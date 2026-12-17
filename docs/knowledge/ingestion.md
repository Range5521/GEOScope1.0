# 第二阶段 · LangGraph 采集和清洗

## 使用方式

从 F:\GEOselectDemo 打开 PowerShell。升级旧环境先等待任务结束并关闭旧 Worker，避免旧进程不认识新队列。

```powershell
.venv/Scripts/python -m pip install -r backend/requirements.txt
.venv/Scripts/python -m backend.app.monitoring.db
.venv/Scripts/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"
.\start-knowledge.ps1
```

分词表首次使用需要下载，缓存后本地处理。打开 http://127.0.0.1:5173/knowledge ，选择库、保存资料，勾选要处理的资料版本，点击「预览任务」再「开始处理」。默认只显示最新版，可切换全部版本。每次 1–30 份，指定网址只处理当前页，官网默认 5 页、可调 1–20 页，每批网页上限合计 60。网页请求仅用于获授权公开站点。A/B 不调用 DeepSeek 或千问，不生成正式知识或向量。Token 数使用 cl100k_base 估算分块长度，与模型实际计费无关。

## 工作流和存储

- backend/app/knowledge/pipeline.py 定义接口与任务调度。monitoring/worker.py 持有单实例锁，独立线程串行处理资料，避免阻塞心跳。每份资料通过 agents/agent_1006.py 的 StateGraph 执行 START → A → B → END。A 失败则跳过当前 B，继续处理下一份。MySQL 在节点边界保存状态，当前不依赖 LangGraph 人工中断。
- knowledge_005 增加 kb_pipeline_run（请求快照、幂等键、执行状态）、kb_pipeline_node（每文档 A/B 各一行）、kb_capture（不可变来源、原件路径、哈希、采集时间）及 kb_chunk（正文、标题、来源定位、风险提示和估算 Tokens）。文件复用已上传原件，网页按内容哈希保存原始 HTML。保存新采集任务时不覆盖历史文档或旧任务。
- A 对文件重新校验 SHA-256。官网和单页共享 diagnosis/web.py 的公开读取函数，遵循 robots、站点范围、重定向检查、限速和 1.5 MB 页面上限。官网优先产品与方案页。未执行 JavaScript，静态内容可能不完整。
- B 使用 knowledge/parse.py 和 clean.py。PDF 提取页码及文字行并识别重复页边文本；扫描件提示 OCR。DOCX 读取正文标题、段落和表格；DOC 仅支持部分 Word 97–2003 主文本，特殊编码或加密格式请转 DOCX。Excel 取可见表首个非空行为表头，XLSX 标记公式而不执行，XLS 只读缓存值。长表行不截断，超限提示拆分。TXT、MD 和粘贴文本保留行号。
- 清洗折叠空白，保留原始数字、单位及否定词。按章节、表格行和段落分块，约 1200 Tokens 上限，可复用前一块末尾完整短行。重复长行和同一快照同章节的相同块合并位置。近似重复按邻近块启发式标记，不跨资料删除。手机号、邮箱为提示，不能视作完成脱敏。
- locations 内 start/end 是清洗正文左闭右开偏移，source_offset 是规范化单元内起点。label 对应原文页、行、表格范围或网页正文节点，不是原件字节偏移。后续 C 应以块 ID + 清洗原句引用，结合 capture_id 回溯原件，再校验外发权限。禁止直接把采集内容当作已发布知识。

## 接口与恢复

统一前缀 /api/v1/knowledge。POST /spaces/{k}/runs/preview 传 document_ids、page_limit。POST /spaces/{k}/runs 追加 preview_hash 及 Idempotency-Key，请求返回 202 和 id。GET 同一路径查询历史。GET /runs/{r} 返回快照、节点统计及采集记录。GET /runs/{r}/nodes 可单独查询节点。GET /runs/{r}/chunks?after=0 每次最多 20 条，下一页传最后一个块 ID。

POST /runs/{r}/cancel 协作取消，长文件解析或当前 HTTP 请求可能需要等待。POST /runs/{r}/retry 在原任务内重置失败、跳过和取消节点，复用已完成步骤。仅部分网页告警时需另建任务以重新采集。进程中断后恢复未完成节点，A 可能重新访问未提交的页面。正式任务历史按批次保留，重试会更新当前节点结果。

验收使用独立库，运行方式见[第一阶段说明](run.md)。测试入口 backend/tests/test_ingest.py。不可将空扫描件标记为成功，不可把网络失败误认为无品牌内容。
