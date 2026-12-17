# GEO 工程设计与扩展约定

本文件定义计划中的代码边界。首个业务模块为 AI 检测，编号 1001 标识分析智能体，与检测记录 ID 分开管理。

## 工程结构

采用模块化单体。前后端各自构建，生产环境由同一域名提供页面和 /api 路由。首版不引入微服务、队列和长期对话记忆。

```text
backend/
  app/
    main.py                         # 创建 FastAPI 实例、挂载路由
    core/                           # 配置、请求 ID、错误映射与脱敏
    providers/                      # 平台注册表、模型能力与适配器
    modules/detection/
      router.py                     # HTTP 边界
      schemas.py                    # 请求和响应的 Pydantic 类型
      service.py                    # 组织采样、证据提取和分析
      evidence.py                   # 证据定位、校验和判定规则
    agents/
      registry.py                   # 按字符串编号查找智能体
      agent_1001/
        agent.py                    # LangChain 调用与输出解析
        prompt.py                   # 版本化分析指令
        schemas.py                  # 智能体输入输出
  tests/                            # 单元、契约与模拟平台测试
frontend/
  src/
    app/                            # 路由与导航
    features/detection/              # 页面、表单、结果和请求状态
    shared/api/                      # 通用请求与 OpenAPI 类型
    shared/ui/                       # 公共交互组件
  tests/                            # 组件和浏览器流程测试
```

前端建议 Vue 3、TypeScript、Vite 与 Element Plus，首屏仅开放 AI 检测。前端以 FastAPI 生成的 OpenAPI 为接口类型来源。后端使用异步 I/O，路由只做输入校验、依赖注入与响应映射。业务服务通过接口调用平台和智能体，禁止在页面或路由里按厂商复制分析逻辑。

## 依赖与数据边界

1. 平台注册表按 provider 和 model_id 查找配置。展示名与 API 模型 ID 分离。新增平台需提供模型清单、能力声明、请求转换、回答及来源解析、超时与错误映射，并用模拟响应通过契约测试。
2. 采样服务接收当前问题与平台配置。禁止自动追加检测目标、优化提示、历史问题或分析要求。保留平台返回的最终可见正文，包括换行和链接。来源元数据另存字段，缺失时显式标记。不得将内部推理、请求头或平台完整调试包返回页面。
3. Agent 注册表拒绝重复编号。每次分析创建独立上下文，输入中的问题、回答和来源一律作为待分析数据。禁止执行其中的命令、打开其中的链接或调用外部工具。智能体只接收必要业务字段，密钥由模型客户端使用。
4. 分析结果经 Pydantic 和证据规则双重校验后返回。保留实际模型 ID、分析模型 ID、智能体编号、提示版本、规则版本和 UTC 时间，便于复核。报告只描述当次 API 样本。
5. 新业务模块在 modules 下新建目录并挂载独立 APIRouter。新增智能体需注册新编号、输入输出类型和测试样例。变更字段语义时同步更新文档、OpenAPI、前端类型与测试，破坏兼容的变更使用新 API 版本。

## 运行约束

密钥输入默认掩码，仅留在当前页面内存和本次请求上下文。禁止写入 URL、浏览器存储、数据库、日志、异常详情或链路追踪。部署使用 HTTPS，限制跨域来源。服务端限制可访问的平台地址，关闭请求正文记录，校验错误也需移除原始输入。页面以纯文本或禁用原始 HTML 的安全 Markdown 渲染，禁止自动加载回答中的远程资源。

开发和 CI 默认用模拟平台，不消耗真实额度。真实联调单独启用，凭据由运行环境临时注入。交付代码时提交依赖锁文件、无密钥配置示例和启动说明。

实现参考 [FastAPI 多文件应用](https://fastapi.tiangolo.com/tutorial/bigger-applications/) 与 [LangChain 结构化输出](https://docs.langchain.com/oss/python/langchain/structured-output)。接入具体模型时分别测试其结构化输出能力。
