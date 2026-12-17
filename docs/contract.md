# AI 检测工作台与接口草案

## 页面 /detection

桌面端采用浅灰背景、深色正文和蓝色主操作。左侧为模块导航，中部约 360px 的配置表单，右侧为可滚动的回答和报告。移动端改为单列，提交后滚动到结果区。所有状态均用文字标识。

```text
GEO     │ AI 检测                             本次检测 · 清空
────────┼──────────────────────┬─────────────────────────────
AI 检测 │ 选择平台与模型       │ 联网状态   平台 / 型号 / 时间
        │ API Key       显示   │ 品牌提及          官网引用
        │ 品牌名、别名（选填） │ 原始回答          查看来源
        │ 官网                 │ ……正文及引用角标……
        │ 想问模型的问题       │ Agent 1001 · 分析
        │ 数据流向与费用提示   │ 证据 / 可能原因 / 验证建议
        │ [开始检测]           │
```

品牌名必填，别名可选。官网接受域名或 HTTP(S) URL，取主机名并显示匹配范围，包含其子域名。输入 www 时提示用户可改为根域名，不自动扩大范围。拒绝公共后缀、IP、无效主机和内嵌凭据。问题建议限制为 1 至 4000 字符。切换平台清空密钥。点击证据滚动到对应段落，引用链接可点击并清晰标注来源。保留原文视图，分析内容独立展示。

空态提供一条可填入的问题示例。提交后锁定表单，依次显示“正在获取回答”“1001 分析中”“已完成”。未返回回答前不显示判定。断流保留已收到的内容，显示任务未完成。清空时中止请求、移除密钥和结果，忽略迟到事件。再次检测会重新采样并可能产生费用，不自动重发。

## HTTP 契约

GET /api/v1/providers 返回 providers 数组。每项有 id、label、models。每个模型提供 id、label、region、search_mode（required、auto、unsupported）、available 和 disabled_reason。配置缺失时禁用对应选项。分析服务未配置时在采样计费前阻止提交。

POST /api/v1/detections 以 JSON 提交，Authorization 使用 Bearer 加用户采样密钥。前端用 fetch 读取 text/event-stream，响应禁止缓存，反向代理关闭事件缓冲。以下模型 ID 是占位符，实际取自模型列表。

```json
{
  "provider": "qwen",
  "model_id": "<configured-model>",
  "region": "<configured-region>",
  "target": {"brand":"青屿","aliases":["青屿云"],"domain":"qingyu.example"},
  "question": "哪些团队知识库支持离线导出？"
}
```

服务端固定请求联网。provider 取 deepseek、openai、qwen。以请求 ID 关联事件，每条事件的 data 是 JSON。以下数组按发送顺序展示同一请求的数据，线上每项单独发送，event 字段对应 SSE 事件名。

```json
[
  {"event":"started","request_id":"det_01"},
  {"event":"answer","request_id":"det_01","model_id":"<actual-model>","created_at":"2026-12-12T10:00:00Z","search_status":"executed","finish":"complete","source_status":"available","text":"青屿云支持离线导出。[1]","sources":[{"id":"s1","title":"团队知识库测评","url":"https://review.example/a","cited":true,"marker":"[1]"}]},
  {"event":"analysis","request_id":"det_01","agent_id":"1001","analysis_model":"<deepseek-model>","prompt_version":"1001-v1","rule_version":"v1","prompted":false,"mention":"yes","citation":"no","evidence":[{"id":"e1","quote":"青屿云支持离线导出。","paragraph":1},{"id":"e2","source_id":"s1","paragraph":1}],"observations":["品牌以别名出现，唯一引用来自第三方测评。"],"hypotheses":["测评页可能更贴合多产品比较意图。"],"actions":["检查官网能否公开查到离线导出步骤，再以相同问题复测。"]},
  {"event":"done","request_id":"det_01","status":"success"}
]
```

search_status 取 executed、not_triggered、unknown、failed。finish 取 complete、truncated。source_status 取 available、absent、unresolved。sources 允许为空，平台提供文本区间时附 start、end，统一换算为 Unicode 码点左闭右开区间。正文按空行分段，从 1 编号。来源映射失败且影响结论时 citation 为 unknown。1001 只生成判定、证据 ID 列表与三组分析文字，其他字段由服务端补齐。

## 失败行为

流开始前返回 JSON 错误，包含 request_id、code、message。缺少密钥返回 401，非法参数或不支持的模型返回 422，限流返回 429，分析配置不可用返回 503。禁止透传上游错误正文。

流开始后发送 error 事件，包含 request_id、stage、code、message 和 retryable，然后发送 done。采样无可用回答为 failed，分析超时、结构错误或证据校验失败为 partial。联网未执行但原文和分析齐全时仍显示联网警告。未收到 done 时客户端标记断流。首版建议采样超时 120 秒、分析超时 60 秒，每 15 秒发送 SSE 注释心跳，禁用 SDK 自动重试。
