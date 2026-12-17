# 第五阶段 · 发布平台与账号池

## 使用方式

在项目根目录按[第一阶段](phase-1.md)配置本机 MySQL。升级前先备份，在 PowerShell 运行下列命令。已在运行的旧服务需要重新加载代码。回退时保留新增表和迁移标记，避免旧迁移器误读新版本。

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db
.\start-monitoring.ps1
```

1. 打开[发布账号池](http://127.0.0.1:5173/accounts)，选择项目及平台。每个主品牌在当前项目下分别维护小红书、知乎两个池。没有项目时先建立监测项目。
2. 添加账号时只填公开主页 ID、昵称与每日配额。建议使用稳定 ID，避免把同一账号重复登记。默认配额为 3，可改为 1–1000，属于本机调度设置，不代表平台额度。已登记的账号可从同平台已有账号中选择并绑定其他品牌。
3. 用上移、下移调整轮转顺序。暂停只作用于本池，编辑中的总开关和配额影响相同身份绑定的所有项目。解绑仅移除当前池的关联，保留共享账号及历史。首次授权和重新授权将使用返回的用户 ID 匹配，手动登记的自定义别名不会自动与其他 ID 合并。
4. “下一候选”显示当前可分配顺序，列表中的上次成功时间和今日次数随已核实回执更新。页面不提供模拟成功入口，打开创作中心不会改变计数，也不会自动登录。第六阶段的发布工作台将接入预留和核验。

## 官方能力与配置

- [小红书开放平台](https://agora.xiaohongshu.com/)及[分享 SDK](https://agora.xiaohongshu.com/doc)以客户端分享为主。本阶段提供公开账号登记与创作中心入口，未验证桌面会话或发布接口权限。
- [知乎 OAuth](https://developer.zhihu.com/docs?key=zhihu_oauth_integrated)用于身份核验。默认关闭，取得应用资料后在 backend/.env 设置 ZHIHU_APP_ID、ZHIHU_APP_KEY、ZHIHU_REDIRECT_URI 和 ZHIHU_PROFILE_URL，再重启后端。回调地址需与申请时一致，本机支持 127.0.0.1 或 localhost 的 5173 / 8000 端口，路径为 /accounts。必须从相同站点发起。
- 用户信息接口地址应使用平台实际授予的 HTTPS openapi.zhihu.com 路径。适配器假定 Bearer GET，响应对象或 data 应有 id，可含 name。回调需返回原 state 及 authorization_code 或 code。未能确认接口契约时保持人工模式。当前仅用模拟响应验收，真实应用联调需核对 state 回传和用户信息字段。
- 服务端只保留身份、核验时间和到期时间。一次性授权状态有效 10 分钟，校验浏览器 HttpOnly Cookie 及 MySQL 中的随机值摘要，消费后不可重用。交换令牌只在后端请求期间使用，不持久化。过期账号停止分配。禁止录入密码、复制 Cookie 或把密钥提交 Git。部署代理时避免记录回调查询参数。
- 平台配置展示本系统已启用的能力。会话留存、写草稿、媒体上传、自动发布及查回执均关闭。没有有效授权时继续使用人工工作台。未实现自动切换浏览器登录身份。

## 接口与调度

后端位于 backend/app/content/pools.py 与 zhihu.py，前端为 frontend/src/content/Accounts.vue。content_013 新增 publish_account、publish_account_pool、publish_account_binding、publish_reservation、publish_oauth 五张表。当前按本机 owner_id=1 隔离，平台字典由后端代码维护。

前缀 /api/content。code 使用 xiaohongshu 或 zhihu。

| 路径 | 用途 |
| --- | --- |
| GET /platforms | 创作入口、授权配置可用性和已开放能力 |
| GET /pools/{code}?project_id=… | 初始化并读取池、账号、绑定候选、轮转顺序及阻塞状态 |
| POST /pools/{code}/accounts?project_id=… | 登记并绑定，字段 external_id、name、quota |
| POST /pools/{code}/bindings?project_id=… | 提交 revision 和 action，可选 account_id。动作包括 platform、bind、detach、toggle、up、down、settings |
| POST /zhihu/start?project_id=… | 设置一次性 Cookie，返回授权链接 |
| POST /zhihu/finish | 提交 state 和 authorization_code，后端交换并核验身份 |

第六阶段在 MySQL 短事务中调用 reserve(s,pid,code,task_key)，为同一发布意图使用稳定的 task_key。锁池和候选账号后检查共享占用及北京时间自然日配额，预留 10 分钟。提交前必须调用 settle(...,"submitted") 并提交事务，才可发起外部操作，严禁跨网络持有事务。超时未知转 unknown，平台限制转 blocked，两者冻结该池并占用账号。只有明确未发才能 cancelled。只有可靠回执或人工核实后才可 success 并传入全局唯一、包含平台的 receipt。相同回执重复结算不推进第二次。母稿级防重复、回执真实性校验和未决任务操作由第六阶段负责，禁止把 settle 直接开放给前端。

## 验收

```powershell
.\.venv\Scripts\python.exe -m backend.app.monitoring.db --test
$env:GEO_TEST_MYSQL='1'
.\.venv\Scripts\python.exe -m unittest backend.tests.test_pools -v
```

额外设置 GEO_TEST_BROWSER=1 并构建前端可用 Edge 与 Playwright 运行交互测试。测试只使用独立数据库、模拟知乎响应和模拟发布回执，不发布作品。
