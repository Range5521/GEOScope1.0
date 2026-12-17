# GEO 项目文档

- [01 AI 检测 · 运行说明](run.md)
- [02 品牌监测中心 · 启动与交接](monitoring/run.md) · [首版方案](monitoring/README.md) · [MySQL 与后台任务](monitoring/storage.md) · [竞品与指标](monitoring/metrics.md)

- [03 智能关键词挖掘 · 开发计划](keywords/README.md) · [Agent 1004](keywords/agent-1004.md)

- [04 智能诊断中心 · 双模式方案](diagnosis/README.md) · [Agent 1005](diagnosis/agent-1005.md)

- [05 品牌知识工程 · 已确认方案](knowledge/README.md) · [Agent 1006](knowledge/agent-1006.md)

- [06 GEO 内容生成与发布 · 设计方案](content/README.md) · [第一阶段运行与验收](content/phase-1.md) · [第二阶段 Agent 1007](content/phase-2.md) · [第三阶段 Agent 1008](content/phase-3.md) · [第四阶段 Agent 1009](content/phase-4.md)
  · [第五阶段 · 发布账号池](content/phase-5.md) · [第六阶段 · 发布任务与日历](content/phase-6.md)

## 01 AI 检测

第一阶段已按追加需求接入真实模型。先阅读[运行说明和实际实现边界](run.md)，再参考下方设计目标、[页面和接口](contract.md)、[Agent 1001 判定规范](agent-1001.md)及[工程结构与扩展](architecture.md)。

## 已确认的需求

用户选择 DeepSeek、ChatGPT（OpenAI API）或千问，粘贴该平台 API Key，填写品牌、官网和问题。通过平台原生联网搜索能力获取回答。独立的 LangChain Agent 1001 固定使用 DeepSeek，分别判断品牌提及、官网引用，未引用时解释可见现象并提出验证建议。本轮只交付方案与文档。

## 推荐首版范围

采用 FastAPI 和 Vue 3。一次检测对应一个品牌、一个官网、一个模型、一个问题。从提交到看到原回答和报告在同一页完成。首版建议内部使用，暂不保存历史、不做多模型批量对比、登录和趋势图。公网开放前须补上访问控制、调用配额与费用保护，避免公共接口消耗后端分析额度。

**样例**　用户检测“青屿”，官网 qingyu.example，提问“哪些团队知识库支持离线导出？”。模型回答提及青屿，但只引用测评网站。结果显示“品牌已提及 · 官网未引用”。报告列出原句和测评链接，建议核对官网是否有公开的离线导出说明，再用相同问题复测。单次样本无法证明官网未被收录。

## 处理流程

1. 后端返回可用平台、模型、地域与联网能力。用户选择后填写采样密钥。采样密钥只发给所选平台。服务端通过 AGENT_1001_DEEPSEEK_API_KEY 和 AGENT_1001_MODEL 单独配置分析客户端，提供方固定为 DeepSeek。即使采样选择 DeepSeek，也不复用用户密钥。
2. 仅发送用户原问题和平台联网配置，不将品牌、官网或别名注入提问，不限定搜索域名。保留回答原文、引用注释、检索来源和联网事件。API 结果不保证与消费端应用一致。
3. 将原文先展示给用户。后端提取候选证据，1001 在独立上下文中分析，禁止二次联网，防止把后查到的资料当作原回答的引用。后端核验证据后展示报告。分析失败时仍可阅读原文。
4. 一次检测包含采样和分析两段计费，搜索可能另计。提交前提示用户问题、品牌、官网、原回答和相关来源将传给 DeepSeek 分析，提醒避免输入敏感信息。

## 联网接入设计

| 平台与官方依据 | 推荐接入 | 实际搜索与引用证据 |
| --- | --- | --- |
| [DeepSeek Web Tools](https://api-docs.deepseek.com/guides/web_tools/) | Messages 接口声明 deepseek_web_search，首版采用普通搜索模式 | 从 server_tool_use 和 web_search_tool_result 识别搜索及结果，按文本块 citations 关联引用 |
| [OpenAI Web Search](https://developers.openai.com/api/docs/guides/tools-web-search?api-mode=responses) | Responses API 配置 web_search，在支持时要求调用搜索工具 | 检查 web_search_call 的动作和完成状态，从 url_citation 获取位置与链接 |
| [千问百炼联网搜索](https://help.aliyun.com/zh/model-studio/web-search/) | 优先 DashScope 原生接口，启用 enable_search，在支持的模型上开启 forced_search、enable_source 和 enable_citation | 将回答角标映射到 search_info.search_results，未被角标引用的搜索结果只列为检索来源 |

能力按模型、地域和接口配置，开发时用实际可用账号验证后再开放型号。优先强制搜索，只支持模型自主决定时在选择器标注“按需联网”。无法联网的型号禁用。禁止用普通回答静默替代搜索失败的请求。

联网状态与引用结论独立。只有明确完成搜索的样本标为“已联网”。明确未调用、无法确认或搜索失败时展示对应提示，若仍有原文则可分析可见内容，排除在后续联网统计之外。有官网搜索结果但正文未引用时，报告可显示“已检索到，未引用”。引用角标无法映射时保留不确定性。

## 实施顺序和验收

1. 建立工程、配置检查、模拟平台与接口契约，用固定样例跑通页面和事件流。
2. 分别接入三家平台，每家至少验证一个支持联网的具体型号，记录测试地域、实际型号、搜索执行证据和脱敏响应样例。覆盖未触发搜索、权限不足和超时。
3. 接入 DeepSeek 分析客户端和 1001，执行判定规范中的全部用例。确认采样请求中无额外品牌信息，分析请求中无用户密钥。
4. 浏览器验收桌面和移动端，覆盖成功、部分成功、失效密钥、断流、重复提交与清空。检查日志、浏览器持久存储和网络响应均无密钥。完成后更新本文的实现状态和运行入口。

后续增加批量对比时，以单次检测为最小任务，增加批次 ID 和调度层。历史记录需另行确定数据保留期限和访问权限。统计时分别计算品牌提及率和官网引用率，各自仅纳入已联网且对应字段可判定的样本，并显示分母和未知数。
