# 第一阶段运行与交接

用户已将范围调整为真实模型调用。当前实现以本文为准，其他文档中的未实现部分保留为后续设计目标。

## 本机启动

在项目根目录使用 PowerShell。当前机器已安装依赖、配置 backend/.env 并构建前端。停止服务后重新启动只需最后一行。浏览器访问 http://127.0.0.1:8765/detection 。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8765
```

新机器需在启动前按 backend/.env.example 创建 backend/.env，设置独立分析密钥 AGENT_1001_DEEPSEEK_API_KEY。默认分析型号 deepseek-flash。ALLOW_LOCAL_DEEPSEEK=true 时本机 DeepSeek 采样可共用此密钥，用户填写时优先使用用户密钥。只允许在个人测试环境启用。文件已被 Git 忽略，勿打包上传。切换密钥后重启后端。没有用户认证、配额和持久化，不要公网部署或转发端口。

开发热更新时后端改用端口 8000 并加 --reload，另开终端运行 npm.cmd --prefix frontend run dev。前端代码在 frontend/src/App.vue，流读取在 api.ts。生产构建后由 FastAPI 提供前端静态资源。接口文档在 /docs。

## 当前代码路径

- backend/app/main.py 负责参数校验、路由、请求级事件和本地配置。暂未拆出模块注册表。当前流按阶段发送，尚无心跳。
- backend/app/providers.py 管理平台清单、原问题采样和引用归一化。DeepSeek 由平台决定是否搜索。搜索无明确完成证据时统一显示未确认。OpenAI 和千问已写适配器，尚无对应密钥做实测，型号与区域需联调确认。
- backend/app/agents/agent_1001.py 使用 LangChain 提示模板、DeepSeek JSON 输出和 Pydantic 解析器。程序先匹配品牌、别名及平台标注的官网引用，1001 使用这些事实解释可能原因和建议。暂不做同名实体消歧和未标注 Markdown 引用识别。缺少来源时，未引用只表示未发现平台明确标注的官网引用。
- 已验证 DeepSeek Flash 联网采样、DeepSeek 分析和浏览器端完整流程。无模拟成功回退。每次提交都会实际调用，重置不会撤销已计费的请求。

## 测试

```powershell
.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
python frontend/tests/smoke.py
```

浏览器脚本使用安装了 Playwright 的系统 Python 与本机 Chrome，要求 8765 服务运行且开启本机密钥。默认只测试页面、校验和重置，追加 --live 将发起一次真实示例检测。实际回答随时间变化，不应断言固定品牌命中。

