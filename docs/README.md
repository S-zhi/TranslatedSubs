# TranslatedSubs 文档

[中文首页](../README.md)展示产品能力、样片和宣传视频。[使用指南](./zh/README.md)介绍安装、字幕制作和 API 调用。另有[英文版](./en/README.md)。

- [产品宣传页开发](../site/README.md)：独立 React 宣传页、连续背景、视频与核心优势、本地预览及静态构建。
- [InstaBox 一键云端试用（可选，仅官网部署）](./instabox-quick-start.md)：用维护方账号自动创建独立工作台，控制服务配置、同源转发、鉴权与到期回收。宣传页默认开启试用入口，自托管用 `npm --prefix site run build:no-trial` 关闭；控制服务需 `install.sh --with-cloud-trial` 显式安装。
- [本地快速启动](./local-quick-start.md)：macOS/Linux 本地运行、Redis/bootstrap 配置和 Google Drive sidecar。
- [Linux 部署](./quick-start-linux.md)：Ubuntu/Debian 一键安装、systemd、反向代理、更新和排障。
- [MCP Server](./mcp-server.md)：启动 MCP、stdio/Streamable HTTP 配置和工具列表。
- [MCP Agent 指南](./mcp-agent-guide.md)：调用顺序、任务状态、错误码和安全约束。
- [Grok Bot 特供版](./GROK_BOT.md)：fire-and-forget 提交、签名终态 webhook，以及本地零 LLM 成本流水线。
- [转写服务协议](./transcriber-service.md)：本地 faster-whisper 和 HTTP 转写后端。
- [配音指南](./tts.md)：Kokoro 可选依赖、`espeak-ng` 和模型准备。
- [Google Drive sidecar](../drive-service/README.md)：OAuth、任务级同步和 sidecar API。
- [机器引导配置模板](../config.example.json)：Redis 地址、数据路径、HTTP 与 MCP 监听默认值。

后续规划见 [macOS 桌面首版产品约定与交付计划](./macos-desktop-v1-product-brief.md)：记录已确认的零配置使用流程、验收标准、三天交付顺序与发行条件；其中目标不代表已交付能力。
