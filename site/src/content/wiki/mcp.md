# 用 MCP 接入 AI 助手

让助手先读回花苞练习片的第一句，验证它接到了你的工作台。再用一条有权处理的视频链接练习探测、提交、跟踪进度和取回成片。

## 在工作台和客户端建立连接

按[本地安装与启动](#wiki/install)运行工作台。打开[服务检查](http://127.0.0.1:8000/api/health)，确认能收到响应。进入工作台的 **MCP 调用**，上方有连接示例，下方是助手提交的任务队列。

![工作台的 MCP 调用页，左侧展示三个使用步骤，右侧是客户端配置示例](./media/learn/mcp.webp)

桌面客户端可通过标准输入输出（stdio）启动 MCP 服务。先在项目根目录运行 `pwd`，再把下面的 `cwd` 换成打印出的绝对路径。这份配置与第一课一样启用了本地翻译依赖。若已经有其他服务，只将 `translatedsubs` 这一项加到现有的 `mcpServers` 中。

```json
{
  "mcpServers": {
    "translatedsubs": {
      "command": "uv",
      "args": ["run", "--extra", "local-translation", "python", "-m", "src.mcp_server.server"],
      "cwd": "/path/to/TranslatedSubs"
    }
  }
}
```

保存并重启客户端，检查工具列表是否出现 `check_subtitle_setup`。找不到 `uv` 时，运行 `which uv`，把输出的绝对路径填到 `command`。如果工作台加载了其他可选依赖，保持两处命令的 `--extra` 参数一致。

## 先做一次只读检查

把下面的话发给助手。检查访问和读取已有任务不会重新下载视频。

> 用 check_subtitle_setup 检查本地英译中和硬字幕。列出还缺什么，不要创建任务。若已就绪，用 list_tasks 列出最近 5 个 MCP 任务的标题、状态和 task_id。

本地练习中，`ok` 和 `initialized` 都返回了 `true`。继续之前还要看 `capabilities` 里的 `full_pipeline` 和 `hard_burn`。前者表示完整流水线可用，后者表示能把字幕烧进画面。

如果返回 `ask_user_to_configure`，按 `missing` 提示补齐[模型和引擎](#wiki/models)并重新检查。密钥只填在工作台设置里。返回 `BUSINESS_UNAVAILABLE` 时，先检查工作台进程和根目录 `config.local.json` 里的 `mcp.baseUrl`。

## 实测读回校对好的第一句

先完成[花苞练习](#wiki)并保存校对结果。`list_tasks` 只列出从 MCP 创建的任务。首次使用时返回空列表也正常。

网页上传的练习片可以在**快速开始 → 处理队列 → 打开文件夹**查看任务目录名，也可以打开[网页任务列表](http://127.0.0.1:8000/api/tasks?origin=web&limit=10)，按标题、双语模式和创建时间找到那一条。把对应的 `id` 作为 MCP 的 `task_id` 交给助手。若工作台开启了令牌验证，按 [HTTP API 教程](#wiki/api)带认证头查询。

> 用 get_task_status 查询任务「填入任务 ID」。若已成功，用 get_task_subtitles 读取 translated，offset 为 0，limit 为 1。只返回总段数、第一句起止时间和原始文字，保留换行。

如果自行接入工具，下面是 `get_task_subtitles` 的参数示例。把 `task_example` 替换成实际任务 ID。

```json
{
  "task_id": "task_example",
  "locale": "translated",
  "offset": 0,
  "limit": 1
}
```

这次用本地 stdio 连到工作台，任务返回 `SUCCESS`。校对后的双语任务共 3 段，第一段位于 0.11 至 4.11 秒，字幕内容如下。

```text
Look closely at the little red bud.
仔细看看这朵红色的小花苞。
```

若仍是 `bird`，检查任务 ID 和[字幕编辑器](#wiki/edit)中当前保存的版本。想只读英文，把 `locale` 改为 `original`。要读剩下两段，用 `offset=1` 和 `limit=2`。长视频每页可以取 1 至 200 条，用 `offset + count` 作为下次起点，直到 `has_more=false`。

## 让助手新建一条链接任务

本地文件走工作台上传或 [HTTP API](#wiki/api)。MCP 的 `start_subtitle_pipeline` 接收 HTTP 或 HTTPS 视频地址。下面演示另一条新任务，先把「视频链接」换成你有权处理的英文视频网址。

> 先检查配置，再用 probe_video 探测「视频链接」。只返回标题、时长和可下载格式，等我核对后再提交。

确认标题和时长正确、`capabilities.download` 可用后，再发送下一条。示例使用 480p，可按片源实际提供的清晰度调整。

> 对刚才探测成功的网址调用 start_subtitle_pipeline。源语言 en，目标 zh-CN，双语 bilingual，硬烧录 hard，模型 local:tiny，引擎 local-opus-en-zh，清晰度 480p。只创建一次，保存返回的 task_id。每隔几秒用 get_task_status 查询，遇到失败或取消就停止，并告诉我原因。

使用其他翻译引擎时，换成工作台里已启用且支持该语种的引擎 ID。返回 `TASK_ALREADY_RUNNING` 时复用已有任务。也可以打开工作台的 **MCP 调用 → MCP 处理队列**跟踪进度。

## 验收视频、字幕和下载地址

> 对这个 task_id 调用 get_task_artifacts。列出每个文件的 type、filename 和 download_url。再用 get_task_subtitles 抽查第一段和最后一段，不要重建任务。

本地花苞练习已取回视频和字幕地址。用运行工作台的电脑打开返回的链接，试听开头和结尾，核对文字是否与读到的版本一致。地址里的 `127.0.0.1` 指向当前电脑，跨设备交付请先[下载文件](#wiki/export)。

- **任务仍在运行。** `TASK_NOT_READY` 时先查进度。刚完成识别时可以先读 `original`，等翻译完成后再读 `translated`。需停止时用 `cancel_task` 并核对状态。
- **任务失败。** 根据 `current_step` 和 `error` 排查。确认修复且允许重试后，用 `retry_task` 重排原任务。
- **任务成功但文件缺失。** `RESOURCE_MISSING` 时先检查[资源看板](#wiki/storage)和备份。保留任务记录并不保证文件还在。

需要接入远程客户端时，可继续阅读 [MCP Server 配置](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/mcp-server.md)和 [Agent 调用指南](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/mcp-agent-guide.md)。
