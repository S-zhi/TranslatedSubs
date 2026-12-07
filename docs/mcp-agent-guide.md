# TranslatedSubs MCP Agent 使用指南

这份文档是 MCP Resource `subtitles://agent-guide` 的内容，描述 Agent 调用字幕处理工具时必须遵循的行为。
服务级 instructions 和每个工具的 description 也包含同一套关键约束，Host 可以选择读取本 Resource 获取完整说明。

## 服务边界

MCP Server 是业务 FastAPI 的适配层，只通过业务 API 编排任务。Agent 不应尝试直接访问业务 SQLite、业务数据目录，
也不应调用底层下载、识别、翻译或烧录函数。

## 必须遵循的调用顺序

```text
check_subtitle_setup
        ↓ setup 就绪
probe_video（可选，但推荐）
        ↓ URL 可解析
start_subtitle_pipeline（可选 engine / quality）
        ↓ 得到 task_id
get_task_status（轮询；运行/排队中可按需 cancel_task）
        ↓ 字幕已生成 / status=SUCCESS
get_task_subtitles（按 locale 与 offset/limit 分页读取字幕正文）
get_task_artifacts（仅 status=SUCCESS，获取视频与字幕下载地址）
```

调用 `start_subtitle_pipeline` 后，任务在后台执行。保存返回的 `task_id`，根据 `status` 和 `progress` 轮询，
不要因为任务已创建就假定视频或字幕已经可以下载。

## 初始化和密钥处理

第一次调用 `check_subtitle_setup` 时，先读取返回的 `ok`、`initialized`、`config_file`、`missing`、`agent_action` 和
`restart_required`：

- `agent_action=continue`：可以继续调用后续工具。
- `agent_action=ask_user_to_configure`：不要调用处理工具。根据 `missing` 的内容安装本地翻译依赖/模型，或通过业务设置页面/API 补齐配置；保存后无需重启业务 FastAPI 服务。
- `agent_action=use_soft_burn_or_install_libass`：基础流水线已就绪，但硬字幕不可用。询问用户是否改用 `burn=soft`，或提示用户安装带 libass 字幕滤镜的 FFmpeg。
- `error_code=BUSINESS_UNAVAILABLE`：业务 API 没有运行，请用户先启动业务服务。

Agent 不得：

- 要求用户把 API Key 作为 MCP 工具参数传入；
- 在对话、工具结果或日志中打印密钥实际内容；
- 自行生成、猜测或覆盖密钥；
- 在 setup 未就绪时反复调用 `start_subtitle_pipeline`。

配置完成并重启业务服务后，再次调用 `check_subtitle_setup` 验证，不要仅根据用户口头确认继续执行。

## 工具参数默认值

`start_subtitle_pipeline` 的默认值为：

- `source_lang=en`：默认本地翻译引擎使用英语源语言；
- `target_lang=zh-CN`：翻译为简体中文；
- `mode=mono`：单语字幕；
- `burn=hard`：将字幕烧录进视频，需要 FFmpeg 的 libass；
- `model=local:tiny`：使用本地 faster-whisper tiny 语音识别模型；
- `need_subtitle=true`：执行识别和翻译；
- `engine=null`（可选）：显式指定翻译引擎 ID；留空时英译中默认优先本地引擎，非英译中优先自动选用 `capabilities.default_multilingual_translation_engine`（已就绪的云端引擎或统一托管 LLM）；
- `quality=null`（可选）：视频下载画质，支持 `best`、`1080p`、`720p`、`480p`、`360p`、`audio_only` 或 `<height>p`，留空时由业务服务决定默认画质。

默认翻译引擎在英译中场景下优先使用本地 CPU 引擎；处理日语、西语、中译英等非英译中语言对且未显式传 `engine` 时，若已配置并验证通过云端翻译引擎或统一托管 LLM（`capabilities.default_multilingual_translation_engine` 非空），`start_subtitle_pipeline` 会自动切换至该多语种引擎。若未安装本地模型但已配置可用云端引擎或统一托管 LLM（`capabilities.default_translation_engine` 非空），同样会自动使用就绪引擎。若两者均未就绪，不要静默切换或猜测密钥，先提示用户安装 `uv sync --extra local-translation` 并在 Web 设置中下载本地模型，或配置并检测通过云端翻译引擎。

用户没有明确指定时使用这些默认值。用户明确指定 `burn=hard` 时，不要在硬字幕不可用时悄悄改成 soft，应先说明并请求确认。

## 任务状态处理

常见状态包括：`PENDING`、`DOWNLOADING`、`EXTRACTING`、`TRANSCRIBING`、`TRANSLATING`、`BURNING`、`SUCCESS`、`FAILED`、`CANCELLED`。

- `PENDING` 到 `BURNING`：继续间隔轮询 `get_task_status`，可向用户报告当前阶段和进度；如需中止可调用 `cancel_task`；
- `SUCCESS`：可调用 `get_task_subtitles`（按 `locale=original|translated` 与 `offset`/`limit` 分页读取，默认 `limit=50`，上限 `200`，根据 `has_more` 决定是否继续翻页）阅读字幕正文，并调用 `get_task_artifacts` 把下载地址和文件类型交给用户；
- `FAILED`：展示错误信息，只有用户确认后才调用 `retry_task`；
- `CANCELLED`：任务已取消，无需继续轮询或重复取消；
- `RESOURCE_MISSING`：产物已经不存在，提示用户重新运行任务；
- `TASK_NOT_READY`：不要把结果当作可下载产物或可用字幕；读取字幕时可检查返回的 `has_original`/`has_translated` 决定改查另一语种或继续等待，取消任务时说明任务已处于终态或正在保存字幕/重烧。
- `TASK_ALREADY_RUNNING`：同一 URL 已有近 10 分钟内的运行中任务；复用返回的 `task_id` 调用 `get_task_status`，不要再次创建。

## 常见错误与下一步

| 错误码 | Agent 下一步 |
| --- | --- |
| `INVALID_URL` | 请求用户提供合法的 `http://` 或 `https://` 视频页面地址。 |
| `PROBE_FAILED` | 把预检查错误告知用户，请求新的 URL；不要直接启动流水线。 |
| `NOT_INITIALIZED` | 根据 `missing` 安装本地依赖/模型或通过业务设置/API 配置；无需重启业务服务。 |
| `LOCAL_TRANSLATION_MODEL_NOT_READY` | 提示用户在设置中下载并转换本地模型。 |
| `LOCAL_TRANSLATION_DEPENDENCY_MISSING` | 运行 `uv sync --extra local-translation`，无需重启服务。 |
| `HARD_BURN_UNAVAILABLE` | 询问是否改用 `burn=soft`，或提示安装带 libass 的 FFmpeg。 |
| `BUSINESS_UNAVAILABLE` | 提示用户启动业务 FastAPI，并重新检查 setup。 |
| `TASK_NOT_FOUND` | 确认 task_id 是否正确，必要时用 `list_tasks` 查找。 |
| `UNSUPPORTED_TRANSLATION_LANGUAGE` | 当前引擎不支持所选语言对；改传支持多语种的云端引擎 `engine` 或引导用户配置云端翻译引擎/统一托管 LLM。 |
| `ENGINE_NOT_FOUND` / `ENGINE_DISABLED` | 指定的 `engine` 不存在或已停用；确认引擎 ID 或省略 `engine` 使用自动选择。 |
| `RESOURCE_MISSING` | 提示用户重新运行任务。 |
