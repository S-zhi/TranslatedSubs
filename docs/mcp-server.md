# MCP Server

MCP Server 是业务 FastAPI 的适配层，只通过 HTTP 调用业务 API，不直接访问业务 SQLite、任务目录或处理流水线。

## 启动服务

先安装并启动 Redis，复制机器本地引导配置，再启动业务 API：

```bash
cp config.example.json config.local.json
uv run python -m src.cli
```

`config.local.json` 的 `redis.url` 与 `redis.namespace` 标识配置 Redis；`mcp.baseUrl` 和 `mcp.timeout` 用于 MCP 连接业务 API，`mcp.transport`、`host`、`port`、`path` 控制 MCP 监听。MCP 直接请求工作台，不再转发 Redis 中的旧令牌。模型密钥和其他业务设置通过 Web 工作台设置页面或配置 API 保存到 Redis；修改后即时用于新请求，无需重启。

桌面 MCP Host 通常使用 stdio：

```bash
uv run python -m src.mcp_server.server
```

在本机切换到 Streamable HTTP 时，将下面四项合并进 `config.local.json` 中已有的 `mcp` 对象。保留该对象里的 `baseUrl`、`timeout`、`logLevel`，以及文件中的其他配置。

```json
{
  "mcp": {
    "transport": "streamable-http",
    "host": "127.0.0.1",
    "port": 3001,
    "path": "/mcp"
  }
}
```

然后从仓库根目录启动 MCP 服务。

```bash
uv run python -m src.mcp_server.server
```

启动后，将 MCP 客户端连接到 <http://127.0.0.1:3001/mcp>。`mcp.baseUrl` 是 MCP 服务调用业务 FastAPI 的地址，默认是 <http://127.0.0.1:8000>。如果已配置自定义业务 API 地址，继续使用该值。

生产环境请在受控网络中暴露 MCP，并按部署环境配置认证和 TLS。

## MCP 工具

- `check_subtitle_setup`：检查业务服务、本地模型/可选依赖、兼容密钥、FFmpeg 和存储目录。
- `probe_video`：预检测 URL，不下载文件。
- `start_subtitle_pipeline`：异步启动完整流水线并返回 `task_id`；支持可选 `engine`（翻译引擎 ID，未指定时非英译中优先自动选用就绪的多语种云端引擎或统一托管 LLM）与 `quality`（`best`/`1080p`/`720p`/`480p`/`360p`/`audio_only` 或 `<height>p`）。
- `get_task_status`：查询任务状态和进度。
- `get_task_subtitles`：按 `locale`（`original` / `translated`）与 `offset`/`limit`（1–200，默认 50）分页读取任务已生成的结构化字幕正文。
- `get_task_artifacts`：获取成功任务的视频和字幕下载地址。
- `list_tasks`：查看最近任务。
- `cancel_task`：取消排队或运行中的任务。
- `retry_task`：在用户确认后重试失败任务。

常见错误码及处理方式：`BUSINESS_UNAVAILABLE` 表示业务 API 未启动，`NOT_INITIALIZED` 表示流水线条件尚未满足，`LOCAL_TRANSLATION_MODEL_NOT_READY` 表示先下载本地模型，`LOCAL_TRANSLATION_DEPENDENCY_MISSING` 表示先安装 `local-translation` 可选依赖，`INVALID_URL`/`PROBE_FAILED` 表示需要修正视频地址，`HARD_BURN_UNAVAILABLE` 表示应改用软字幕或安装带 libass 的 FFmpeg，`UNSUPPORTED_TRANSLATION_LANGUAGE`/`ENGINE_NOT_FOUND`/`ENGINE_DISABLED` 表示目标语言或指定引擎不可用，需切换至支持该语种的已就绪引擎，`TASK_NOT_READY` 表示任务或目标语种字幕尚未就绪（或终态任务无法取消），`RESOURCE_MISSING` 表示重新运行任务。`TASK_ALREADY_RUNNING` 返回已有任务 ID 时应复用该任务，不要重复创建。

## Agent 调用顺序

```text
check_subtitle_setup → probe_video → start_subtitle_pipeline
→ get_task_status（轮询，可按需 cancel_task）→ get_task_subtitles（分页读取字幕正文）/ get_task_artifacts（仅 SUCCESS）
```

`check_subtitle_setup` 返回 `agent_action=ask_user_to_configure` 时，根据 `config_file` 和 `missing` 提示用户通过业务设置页面或 API 配置。模型依赖、模型文件或 API 配置完成后无需重启业务服务，再调用检查工具验证就绪状态。

Agent 不应把 API Key 作为工具参数传递，也不应直接读写业务数据库或底层流水线。完整行为规范见 [MCP Agent 指南](./mcp-agent-guide.md)。

创建字幕任务时可省略 `subtitle_style` 使用业务实例的默认样式，也可指定 `classic_bilingual`、`dark_box` 或 `mobile_large`。任务创建后保留当时的选择。硬字幕环境需[验证可用字体](./subtitle-styles.md)。
