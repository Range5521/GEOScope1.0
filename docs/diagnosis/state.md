# State 与恢复协议

示例为结构说明，标识符仅用于演示。

```json
{
  "task":{"id":42,"project_id":7,"run_ids":[9,12],"mode":"deep","competitor_ids":[]},
  "context":{"snapshot_id":42,"item_ids":[101,109],"answer_ids":[84,92]},
  "statistics":{},
  "exposure":{},
  "competitors":{},
  "sources":{},
  "website":{"status":"pending","page_ids":[]},
  "gaps":[],
  "drafts":{},
  "review":{"round":0,"max_rounds":3,"locked":{},"feedback":{},"manual":[]},
  "execution":{"attempts":{},"reserved":0,"used":0,"limit":150000}
}
```

- task 与 context 在 A 结束后冻结。B、C、D、E 分别只写 exposure、competitors、sources、website；节点状态含 succeeded、partial、failed、skipped 及原因。
- 并行事件按 node + attempt + call_id 合并，避免覆盖同一字段或重放时重复累计。预算预留在数据库事务内完成。审核按 issue_id 覆盖当前反馈，历史保存在节点记录。
- 每个节点提交成功后保存输出及版本。恢复时按依赖关系复用已提交且输入哈希一致的输出。外部请求发出但未记录响应时标 uncertain，提示可能收费，手动确认后再发。
- 原文、官网正文和模型输出按需按 ID 加载。严禁保存密钥、认证头、完整环境变量或模型内部思维过程。
