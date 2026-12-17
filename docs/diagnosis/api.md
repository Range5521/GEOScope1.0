# FastAPI 契约草案

前缀 /api/v1/diagnosis。沿用本机访问检查和 owner_id=1。创建、重试、确认任务需 Idempotency-Key，同键不同参数返回 409。接口返回可展示的错误原因，不返回服务端密钥。

| 方法和路径 | 行为 |
| --- | --- |
| GET /projects/{p}/sources | 返回候选批次、签名、有效数、可用竞品及配置缺失项 |
| POST /projects/{p}/preview | 返回去重数量、排除原因、域名范围、预计调用与预算、preview_hash。不调用模型或抓取网站 |
| POST /projects/{p}/runs | 携带原参数及 preview_hash，重新核验，202 返回 diagnosis_id、status |
| GET /projects/{p}/runs | 历史列表，按时间倒序分页 |
| GET /runs/{r}、GET /runs/{r}/nodes | 状态、节点、用量、告警、允许操作和版本号 |
| POST /runs/{r}/cancel、POST /runs/{r}/retry | 协作取消或确认恢复，携带 version、节点范围、额外预算及重复计费确认 |
| GET /runs/{r}/report、GET /runs/{r}/issues | 固定报告、筛选和分页问题明细 |
| GET /issues/{i}/evidence | 返回原回答片段及出处，按归属校验 |
| GET /runs/{r}/report.pdf | 下载已发布快照的中文 PDF，不触发新诊断 |
| POST /issues/{i}/tasks | 传 draft_key、version 和用户确认后的内容，激活已有草案，重复请求不新建 |
| GET /projects/{p}/tasks、PATCH /tasks/{t} | 按状态筛选，带 version 修改内容、忽略或流转 |

预览请求示例，竞品 ID 列表为空即关闭竞品采集。

```json
{"run_ids":[101,102],"mode":"deep","competitor_ids":[],"natural_only":false}
```

mode 仅 basic 或 deep。基础模式拒绝非空 competitor_ids。空批次、无有效样本和配置不合法返回 422。跨项目资源返回 404。预览过期、版本冲突、归档写入或非法状态跳转返回 409。
