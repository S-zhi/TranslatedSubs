[English](../../README.md) | 简体中文 | [हिन्दी](../hi/README.md) | [Español](../es/README.md) | [Français](../fr/README.md) | [Português](../pt/README.md) | [Русский](../ru/README.md)

<div align="center">
  <img src="../assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>解析视频中的语音与画面文字，支持语音转写、字幕翻译和板书内容识别，让视频中的讲述与书写信息得到全面理解。</strong></p>
  <p>支持快速部署，MCP接入</p>
</div>

TranslatedSubs 是视频与音频信息理解工作台，支持媒体下载、语音转写、字幕翻译，以及识别视频中的书写内容。

- **多源视频获取**：支持从多种视频平台直接下载内容，无需用户先下载文件再手动上传。
- **灵活的本地部署与模型配置**：支持快速启动和轻量运行，并可按需接入更高级的模型以提升匹配效果，也支持配置社区模型。
- **高效任务管理**：支持多任务并行处理，并提供清晰的任务状态与资源使用情况查看能力。Google Drive 同步。
- **可替换转写后端**：可使用进程内 faster-whisper、内置 HTTP 转写服务，或兼容的自定义 HTTP 服务。
- **多端使用**：可在 Windows、macOS 和 Linux 上从源码运行 Web 工作台。Apple Silicon 桌面版正在开发，目前没有已签名的桌面正式版。

## 使用入口

按使用方式选择入口。业务 API 与 Web 工作台由同一进程提供，默认监听 `8000` 端口。其余入口大多调用同一套业务 API。

| 入口 | 是什么 | 适合谁 | 如何启动 | 文档 |
| --- | --- | --- | --- | --- |
| **Web 工作台** | 浏览器界面：任务、预览、字幕编辑、设置和下载 | 需要手动处理视频的用户 | `uv run python -m src.cli`，然后打开 <http://127.0.0.1:8000/> | [本地快速启动](../local-quick-start.md) |
| **REST API** | FastAPI：提交任务、查询状态、健康检查和设置 | 脚本、集成和运维 | 与工作台同一进程。交互文档：<http://127.0.0.1:8000/docs> | [关键接口](#rest-api) |
| **MCP Server** | 通过业务 API 让 AI 客户端创建和跟踪任务 | Codex、Claude Desktop 及其他 MCP 客户端 | 先启动 API，再运行 `uv run python -m src.mcp_server.server` | [MCP Server](../mcp-server.md) |
| **Grok Bot 特供版** | 即发即走的 `POST /api/tasks`，以及 HMAC-SHA256 终态 webhook | 提交链接后等待结果的 Grok Bot 和其他自动化 | 使用同一 API。设置 `TRANSLATEDSUBS_WEBHOOK_URL` 和 `TRANSLATEDSUBS_WEBHOOK_SECRET` | [Grok Bot 指南](../GROK_BOT.md)（英文） |
| **macOS 桌面应用** | Apple Silicon 原生 SwiftUI 应用 | 希望使用安装包的桌面用户 | [GitHub Releases](https://github.com/S-zhi/TranslatedSubs/releases/latest) · 未公证社区预览版 | [桌面安装与开发](../macos-desktop-install.md) |
| **独立转写服务** | 监听 `8010` 端口的 HTTP Whisper 服务 | 需要把转写与主 API 分开部署的环境 | `uv run uvicorn src.transcriber_server:app --host 0.0.0.0 --port 8010` | [转写服务协议](../transcriber-service.md)（英文） |
| **Linux 安装器** | Ubuntu/Debian 一键安装并注册 systemd | 服务器运维 | `curl -fsSL https://github.com/S-zhi/TranslatedSubs/releases/latest/download/install.sh \| sudo bash` | [Linux 部署](../quick-start-linux.md) |
| **Docker Compose** | 容器中的 API 与 Redis | 宿主机不想安装 Python、Redis 或 FFmpeg 的部署 | `docker compose up -d --build` | [Docker 快速启动](#docker-快速启动) |
| **Google Drive sidecar** | 可选的本机 Drive 同步，默认端口 `8787` | 需要共享文件流转的场景 | 完成 Drive OAuth 配置后运行 `./scripts/start.sh` | [Drive sidecar](../../drive-service/README.md) |
| **产品宣传页** | 独立营销页，默认端口 `5173` | 访客与宣传页维护者 | `npm --prefix site run dev` | [产品宣传页](../../site/README.md) |
| **云端试用控制服务** | 仅官网使用的可选控制服务，默认端口 `8001` | 开启试用的宣传页维护者 | `uv run python -m src.instabox_launcher --host 127.0.0.1 --port 8001` | [InstaBox 试用部署](../instabox-quick-start.md) |

可选的 [Abstract Subtitle Whisper 服务](../../module/abstract-subtitle/README.md) 是独立 HTTP 转写服务，可加载官方 Whisper 模型或自定义 Whisper `.pt` checkpoint。

API 启动后，工作台页面包括：

- `/` 与 `/tasks`：任务队列
- `/preview`：视频预览
- `/editor`：字幕编辑
- `/model-settings`：模型卡片
- `/settings`：翻译引擎、音频、下载探测、Drive 和插件（`/settings?tab=plugins`）
- `/mcp`：界面中的 MCP 使用说明
- `/developer.html`：独立开发者工作台

已经适配支持的网站列表：[![YouTube](https://img.shields.io/badge/YouTube-FF0033?style=plastic&logo=youtube&logoColor=white)](https://www.youtube.com/)
[![Vimeo](https://img.shields.io/badge/Vimeo-1AB7EA?style=plastic&logo=vimeo&logoColor=white)](https://vimeo.com/)
[![Dailymotion](https://img.shields.io/badge/Dailymotion-0066DC?style=plastic&logo=dailymotion&logoColor=white)](https://www.dailymotion.com/)
[![Twitch](https://img.shields.io/badge/Twitch-9146FF?style=plastic&logo=twitch&logoColor=white)](https://www.twitch.tv/)
[![TikTok](https://img.shields.io/badge/TikTok-111111?style=plastic&logo=tiktok&logoColor=white)](https://www.tiktok.com/)
[![X / Twitter](https://img.shields.io/badge/X%20%28Twitter%29-111111?style=plastic&logo=x&logoColor=white)](https://x.com/)
[![Instagram](https://img.shields.io/badge/Instagram-E4405F?style=plastic&logo=instagram&logoColor=white)](https://www.instagram.com/)
[![AcFun](https://img.shields.io/badge/AcFun-FD4C5D?style=plastic)](https://www.acfun.cn/)
[![Niconico](https://img.shields.io/badge/Niconico-252525?style=plastic&logo=niconico&logoColor=white)](https://www.nicovideo.jp/)
[![Pornhub](https://img.shields.io/badge/Pornhub-FF9900?style=plastic)](https://www.pornhub.com/)

![TranslatedSubs](../assets/readme-demo-1.png)

![TranslatedSubs](../assets/readme-demo-2.png)

## 快速启动

下面的源码、Redis 和 Docker 步骤用于启动服务端与浏览器工作台。桌面模式使用独立 SQLite 配置，不要求普通用户运行 Redis。

源码安装需要：Python 3.10–3.12、`uv`、用于克隆源码的 Git、FFmpeg/FFprobe（硬字幕需要含 `subtitles`/libass 滤镜）以及正在运行的 Redis 服务。`uv sync` 会安装 Python 库，包括 Redis 客户端（`redis>=5`），但不会安装或启动 Redis 服务端。

仅为需要使用的功能安装可选依赖：

- 本地英译中：`uv sync --extra local-translation`（之后在设置中下载并转换模型）。见[本地英译中](../local-translation.md)。
- Hugging Face Whisper 模型：`uv sync --extra hf-models`。
- Kokoro 配音：`uv sync --extra tts`，并安装系统包 `espeak-ng`；模型在运行时下载。见[配音指南](../tts.md)。
- Demucs 需单独安装。Google Drive sidecar 才需要 Go 1.23 或更新版本；运行前端测试时才需要 Node.js。
- 可选 cobalt 下载：连接自托管或获授权的 cobalt API（可用 `ghcr.io/imputnet/cobalt:11` 部署）。`httpx` 已在基础依赖中；未配置时仍默认使用 yt-dlp。见 [cobalt 下载指南](../cobalt-download.md)。
- YouTube 下载：`uv sync` 会安装 yt-dlp 默认依赖及匹配的 `yt-dlp-ejs`。官方 `Dockerfile` 内置固定版本 Deno（`/usr/local/bin/deno`）；`install.sh` 在服务 `PATH` 中既没有 Deno 也没有 Node.js 22+ 时默认安装 Deno（可设 `SUBTRANS_INSTALL_DENO=0` 跳过）。手动本地部署时，请在后端机器安装 Deno 或 Node.js 22 及以上版本。两者都会用于下载和探测，并通过 `/api/tasks/probe/ytdlp-info` 与 `/api/health/ready`（`checks.js_runtime`）报告。

如果要启用多个 Python extras，请在同一条 `uv sync` 命令中列出，例如 `uv sync --extra local-translation --extra hf-models --extra tts`。

### macOS 构建

macOS 本地运行需要 Python 3.10–3.12、`uv` 和启用 libass 的 FFmpeg。网页工作台由 API 一并提供。YouTube 下载还需要 Deno 或 Node.js 22 及以上版本，见[下载检查](../local-quick-start.md#youtube-下载检查)。

在合适目录执行：

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
brew install uv
brew tap homebrew-ffmpeg/ffmpeg
brew install ffmpeg-full
brew install redis
brew services start redis
redis-cli ping
uv sync
cp config.example.json config.local.json
```

Redis 检查应输出 `PONG`。如果已有其他 Redis 服务正在运行，可将其地址写入 `config.local.json` 的 `redis.url`，无需另装 Redis。

`config.local.json` 保存本机 Redis 连接以及文件系统和监听路径。云端模型凭据和业务设置在服务启动后通过 Web 工作台配置；保存后无需重启即可用于新请求。

启动业务 API 和网页工作台：

```sh
uv run python -m src.cli
```

本地调试时可跳过 API 启动时的网站连通性检查：

```sh
uv run python -m src.cli --debug --port 8000
```

调试模式只跳过这次启动探测。显式探测、下载和其他业务请求仍按正常规则执行并报告失败。

然后打开 <http://127.0.0.1:8000/>。可用下面的命令检查服务状态，以及 FFmpeg 是否支持硬字幕：

```sh
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/health/ready
ffmpeg -hide_banner -filters | grep " subtitles "
```

### Windows 构建

在 Windows 10/11 上，可使用 PowerShell 从源码启动 TranslatedSubs。项目使用 Python 3.10–3.12；以下步骤固定使用 Python 3.12，并通过 uv.lock 安装已锁定的依赖。网页工作台由 API 服务提供。YouTube 下载需要在后端 `PATH` 中提供 Deno 或 Node.js 22 及以上版本。

1. 安装 `uv`：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

安装完成后，重新打开 PowerShell。

2. 安装 FFmpeg：在 [FFmpeg 下载页](https://ffmpeg.org/download.html)选择 Windows builds，下载 Gyan 的 full build。解压后将其中的 `bin` 目录（例如 `C:\ffmpeg\bin`）加入 Windows `PATH`，然后重新打开 PowerShell。检查 `ffmpeg`、`ffprobe` 是否可用，以及 FFmpeg 是否包含硬字幕所需的 `subtitles` 滤镜：

```powershell
ffprobe -version
ffmpeg -hide_banner -filters | findstr /i subtitles
```

3. 克隆项目、安装依赖并创建本地配置：

```powershell
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
uv python install 3.12
uv sync --python 3.12 --locked
Copy-Item config.example.json config.local.json
```

请先启动启用 Linux 容器的 Docker Desktop，再在 PowerShell 中用这一行启动独立 Redis 服务：

```powershell
docker run -d --name translatedsubs-redis --restart unless-stopped -p 127.0.0.1:6379:6379 -v translatedsubs-redis-data:/data redis:7-alpine redis-server --appendonly yes
```

检查 Redis 返回 `PONG`：

```powershell
docker exec translatedsubs-redis redis-cli ping
```

如果已有其他 Redis 服务，可将 `config.local.json` 的 `redis.url` 改为对应地址。`uv sync` 安装的是 Python Redis 客户端，不是 Redis 服务端。云端模型凭据和业务设置在服务启动后通过 Web 工作台或配置 API 管理。

启动 API 和网页工作台：

```powershell
uv run --locked python -m src.cli --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/> 使用工作台。可通过以下命令检查服务：

```powershell
curl.exe http://127.0.0.1:8000/api/health
curl.exe http://127.0.0.1:8000/api/health/ready
```

### Linux

在 Ubuntu 或 Debian 上，推荐使用 [Linux 部署文档](../quick-start-linux.md)中的一键安装。安装后可用 `systemctl status subtitles-ai` 和 `curl http://127.0.0.1:8000/api/health` 检查。Linux 源码安装与 macOS 相同：`uv sync`、准备 `config.local.json`，再运行 `uv run python -m src.cli`。

### Docker 快速启动

在仓库根目录执行：

```bash
cp config.example.json config.local.json
docker compose up -d --build
```

启动 Compose 前，先编辑 `config.local.json`，让 API 容器连接 Compose Redis 并使用持久化数据卷。将其中的 `redis`、`paths` 和 `http` 值改为：

```json
{
  "redis": {
    "url": "redis://redis:6379/0",
    "namespace": "translatedsubs-local"
  },
  "paths": {
    "dataDir": "/data",
    "dbPath": "/data/db/app.db"
  },
  "http": {
    "host": "0.0.0.0",
    "port": 8000
  }
}
```

Compose 会自动拉取并启动 Redis，因此宿主机部署 Compose 时无需安装 Redis、Python、`uv` 或 FFmpeg。API 和 Redis 使用独立持久化卷，Redis 已启用 AOF 持久化。升级时保留这两个卷。

Docker 镜像只安装基础 Python 依赖。若要在容器中使用本地翻译、Hugging Face Whisper、Kokoro 配音或 Demucs，需要在 Docker 镜像中添加对应可选依赖和系统工具后重新构建；配音还需要 `espeak-ng`。模型文件仍需在工作台中单独下载。

打开 <http://localhost:8000/>。用 `curl http://127.0.0.1:8000/api/health` 检查 API 是否启动，正常响应包含 `"ok":true`；`/api/health/ready` 还会列出翻译密钥、FFmpeg、存储目录和硬字幕滤镜的就绪状态。本地开发、Linux 部署和容器升级说明见[文档目录](../README.md)。

## REST API

工作台与业务 API 由同一个进程提供。打开 [FastAPI 交互文档](http://127.0.0.1:8000/docs) 即可直接试用，无需填写令牌。

**共享部署升级前，请先限制 8000 端口的访问范围。** 普通工作台忽略 Redis 中已有的 `api_token`。任何能连接服务的人都能读取媒体、修改设置和删除任务。Compose 和 Linux 安装器默认仅绑定 `127.0.0.1`。远程访问请使用带身份验证的反向代理或私有网络。云端试用和桌面版仍校验各自的会话凭据。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 存活检查。正常响应为 `{"ok": true}` |
| `GET /api/health/ready` | 就绪状态、缺失依赖和能力标志 |
| `POST /api/tasks` | 用 URL 创建任务。返回 `201` 和 `task_id` |
| `POST /api/tasks/upload` | 用上传的本地视频创建任务 |
| `GET /api/tasks` | 列出任务 |
| `GET /api/tasks/{task_id}` | 查询任务状态和进度 |
| `GET /api/tasks/{task_id}/stream` | 服务端推送进度事件 |
| `POST /api/tasks/{task_id}/cancel` | 取消排队或运行中的任务 |
| `POST /api/tasks/{task_id}/retry` | 重试失败任务 |
| `GET /api/tasks/{task_id}/download` | 下载成品视频 |
| `GET /api/tasks/{task_id}/subtitle` | 下载字幕文件 |
| `POST /api/tasks/probe` | 探测 URL，不下载媒体字节 |
| `GET /api/settings/runtime` | 读取运行时业务设置 |
| `PATCH /api/settings/runtime` | 更新运行时业务设置 |
| `GET /api/settings/models` | 读取模型卡片 |
| `GET /api/settings/translation-engines` | 列出翻译引擎 |
| `GET /api/settings/plugins/instances` | 列出流水线插件实例 |

Grok Bot 和其他自动化可通过 `POST /api/tasks` 提交任务，并等待签名 webhook。详见 [Grok Bot 指南](../GROK_BOT.md)（英文）。

## MCP Server

MCP Server 是业务 API 的适配层，不直接读取任务数据库或媒体目录。请先启动 API，再运行：

```sh
uv run python -m src.mcp_server.server
```

桌面 MCP Host 通常使用 stdio。如需 Streamable HTTP，在 `config.local.json` 中将 `mcp.transport` 设为 `streamable-http`，客户端连接到 <http://127.0.0.1:3001/mcp>。工具顺序、错误码和就绪检查见 [MCP Server](../mcp-server.md) 与 [MCP Agent 指南](../mcp-agent-guide.md)。

## Grok Bot 特供版

Grok Bot 可以提交视频链接后离开，由本地流水线完成处理，并在任务到达 `SUCCESS`、`FAILED` 或 `CANCELLED` 时收到签名回调。全局回调用 `TRANSLATEDSUBS_WEBHOOK_URL` 和 `TRANSLATEDSUBS_WEBHOOK_SECRET` 配置，也可以在单次 `POST /api/tasks` 中传入 `webhookUrl`。配置了密钥时，回调会带上 `X-TranslatedSubs-Signature` 的 HMAC-SHA256 摘要。完整步骤、载荷字段和示例请求见 [Grok Bot 指南](../GROK_BOT.md)（英文）。

## macOS 桌面应用（开发中）

在 [GitHub Releases](https://github.com/S-zhi/TranslatedSubs/releases/latest) 的同一版本中下载 `TranslateSub-macos-arm64.dmg` 和 `TranslateSub-macos-arm64.sha256`。早期版本可能只有 Linux 安装脚本。社区预览版面向 Apple Silicon，使用 SwiftUI、AppKit 和 AVKit，构建目标为 macOS 14。**应用使用 ad-hoc 签名，未经 Developer ID 签名和 Apple 公证。** 请先核对来源和校验值，按[桌面安装与开发指南](../macos-desktop-install.md)处理首次打开提示。

首版目标是安装 DMG 后无需配置 Python、Redis、FFmpeg 或 API Key，首次联网自动准备模型，再用本地转写、英文到简体中文翻译和压制生成中英双语硬字幕 MP4，并可单独导出字幕。模型下载仍需要网络与等待。YouTube 公开视频下载取决于用户网络能否访问目标视频，本地视频流程独立可用。字幕由机器生成，需要人工核对。

关闭窗口继续后台处理；主动退出在有任务时提示确认，中断任务重开后可重试，不保证断点续处理。更新仅检查版本、展示说明并引导下载新版 DMG，由用户安装。上述流程仍需完整验收：M1／8GB 的 60 分钟、1080p 样本两小时处理目标、最低 macOS 支持版本、国内外网络和签名公证均未验收通过。见[发行检查表](../macos-desktop-release.md)与[产品约定](../macos-desktop-v1-product-brief.md)。

开发者可查看 `desktop/macos` 中的原生应用，用 `bash scripts/desktop/build.sh` 构建并验证 DMG。桌面后端入口为 `python -m src.desktop --session-file <absolute-path>`。

## 可选：一键云端试用

**仅官网部署能力。** 产品宣传页默认构建会带上试用入口；自托管宣传页应使用 `npm --prefix site run build:no-trial`（`SUBTRANS_ENABLE_CLOUD_TRIAL=0`），从产物中去掉试用界面、`#cloud-start` 锚点和全部 `/api/trials` 请求。控制服务同样需要安装时显式开启：`sudo bash install.sh --with-cloud-trial`。

独立的[产品宣传页](../../site/README.md)可通过 `python -m src.instabox_launcher`，使用维护方 InstaBox 账号创建短期工作台。控制服务保存 API Key、预留容量、校验每个实例的鉴权，并在到期后回收机器。访客无需 InstaBox 账号或终端命令。同源转发、持久化 SQLite、服务端密钥和启动验证见[部署指南](../instabox-quick-start.md)。`build:no-trial` 部署完全不显示试用界面；只有开启试用的构建会在控制服务未配置时显示试用暂不可用。基础试用仍需准备模型和引擎才能处理字幕；正式发布前必须用真实账号验证开通流程。

## 能力概览

- **字幕流水线**：下载视频、提取音频、语音识别、翻译，并生成软字幕或硬字幕成品，解决视频内容快速理解和跨语言观看问题。
- **Web 工作台**：提供任务队列、实时进度、视频预览、字幕编辑和结果下载，适合直接在浏览器中处理媒体。
- **多语言界面**：可在侧栏切换简体中文、英语、印地语、西班牙语、阿拉伯语、法语、葡萄牙语和俄语。用户选择会保存在浏览器中；首次访问时，除非部署方设置了默认值，否则会跟随浏览器语言。部署方可通过 `web/config.js` 中的 `UI_LOCALE` 设置默认界面语言。
- **MCP 接入**：让 Codex、Claude Desktop 等 AI 客户端通过自然语言创建和跟踪处理任务，适合把媒体处理接入 Agent 工作流。
- **Grok Bot 特供版**：提交视频链接后即可离开，运行本地零 LLM 成本流水线，并在任务结束时收到签名 webhook。见 [Grok Bot 指南](../GROK_BOT.md)（英文）。
- **Google Drive 扩展**：按任务上传、下载和管理云端文件，适合将处理结果接入团队文件流转。
- **可替换转写后端**：支持本地 faster-whisper 和兼容 HTTP 服务，适合在成本、速度、隐私之间选择。
- **插件实例**：在 `/settings?tab=plugins` 管理七类流水线阶段的实例、默认项与模型/引擎绑定；任务高级选项可指定实例，创建时预检并固定执行计划。八个内置实现包含可选 cobalt 下载与探测，初始下载默认仍为 yt-dlp；cobalt 不提供完整格式列表，回退默认关闭。详见[插件实例指南](../plugin-instances.md)与 [cobalt 下载指南](../cobalt-download.md)。

## 从视频到字幕

1. 在 Web 工作台粘贴视频页面链接，或上传本地视频；也可以先用“下载测试”检查链接是否可获取。
2. 选择源语言和目标语言，以及仅译文或双语字幕、软字幕或硬字幕。默认转写后端是本地 faster-whisper；首次使用前，在设置中的“本地模型”下载并等待所选模型显示为就绪。
3. 提交任务后，在队列中查看下载、提取音频、转写、翻译和封装进度。完成后可预览视频、编辑字幕、重新封装，并下载视频和 SRT；选择“仅下载视频”时不会生成字幕。

软字幕可在播放器中开关；硬字幕写入画面，要求 FFmpeg 提供 `subtitles`（libass）滤镜。首次处理会用到外部服务或模型下载，请确认网络和磁盘空间可用。需要由 AI 客户端发起任务时，可按 [MCP Agent 指南](../mcp-agent-guide.md) 接入同一条流水线。

## 关键配置与数据

将 `config.example.json` 复制为 `config.local.json` 并启动 Redis。默认翻译引擎是本地 CPU 英译中；先执行 `uv sync --extra local-translation`，再在“设置 → 翻译引擎”中下载并转换模型。模型凭据和业务设置通过 Web 工作台的设置页面或配置 API 管理，保存到 Redis 后会立即用于新请求，无需重启服务。引导文件只保存本机 Redis、数据路径和监听设置。

已有部署首次启动新版 API 前，应先启动并检查 Redis、准备好 `config.local.json`，再执行显式迁移；应用不会自动导入旧版 `.env` 或 SQLite 配置。请按[迁移步骤](../local-quick-start.md#从旧版-env-迁移)操作。

升级时保留数据卷与 Redis 卷；不要提交 `config.local.json`、旧版 `.env`、Cookie、OAuth 凭据或测试媒体。Google Drive 需要单独启动 sidecar，见[本地快速启动](../local-quick-start.md)。

## 常见问题

- API 可访问但任务无法开始：查看 `/api/health/ready` 的 `checks` 和 `capabilities`，确认密钥、FFmpeg/FFprobe、yt-dlp 与数据目录状态。
- 提示 `MODEL_NOT_READY`：先在“本地模型”下载并检查所选 Whisper 模型，再提交字幕任务。
- 硬字幕不可用：安装带 libass 的 FFmpeg，或在任务中选择软字幕；检查命令为 `ffmpeg -hide_banner -filters | grep ' subtitles '`。
- 链接下载失败，或 YouTube 返回 HTTP 403：按[YouTube 下载检查](../local-quick-start.md#youtube-下载检查)确认 yt-dlp、EJS 和后端 JavaScript 运行时，再查看服务中的 yt-dlp 警告和代理路径。下载探测只检查 yt-dlp 能否解析页面并列出媒体格式，不会请求媒体字节，因此探测成功不能证明所选媒体流可以下载。需要登录的视频请在设置中配置 cookie 文件。YouTube 下载开始后中途失败时，见 [yt-dlp PO Token 指南](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide)。
- MCP 工具返回 `BUSINESS_UNAVAILABLE`：先用 `uv run python -m src.cli` 启动业务 API，再启动 MCP Server。

## 文档

- [文档目录](../README.md)：按场景查找部署和扩展说明
- [本地快速启动](../local-quick-start.md)：macOS/Linux 本地运行、Redis/机器引导配置和 Google Drive sidecar
- [macOS 桌面安装与开发（开发中）](../macos-desktop-install.md)
- [macOS 桌面发行检查表](../macos-desktop-release.md)
- [Linux 部署](../quick-start-linux.md)：Ubuntu/Debian 一键安装、systemd、反向代理和排障
- [MCP Server](../mcp-server.md)：stdio、Streamable HTTP 和工具说明
- [MCP Agent 指南](../mcp-agent-guide.md)：Agent 调用顺序、状态处理和错误处理
- [Grok Bot 特供版](../GROK_BOT.md)：即发即走提交与签名终态 webhook（英文）
- [转写服务协议](../transcriber-service.md)：本地和 HTTP 转写后端（英文）
- [插件实例与任务选择](../plugin-instances.md)
- [cobalt 下载、自托管与回退](../cobalt-download.md)
- [本地英译中](../local-translation.md)
- [配音指南](../tts.md)
- [InstaBox 云端试用部署](../instabox-quick-start.md)
- [Google Drive sidecar](../../drive-service/README.md)：云端文件同步 API 与配置
- [产品宣传页](../../site/README.md)
- [Abstract Subtitle Whisper 服务](../../module/abstract-subtitle/README.md)

## 开发

项目使用 Python 3.10–3.12、FastAPI、FFmpeg 和原生 JavaScript 前端。本地开发可运行 `uv sync` 安装依赖，再运行 `uv run python -m src.cli`；前端由同一服务提供。后端测试使用 `uv run pytest -q`，前端测试在 `web/` 目录运行 `npm test`。真实云服务和下载测试需显式启用，参见 [AGENTS.md](../../AGENTS.md)。

独立产品宣传页位于 [`site/`](../../site/README.md)。它使用 React 和 Vite。运行 `npm ci --prefix site` 和 `npm --prefix site run dev` 后打开 <http://127.0.0.1:5173/>；静态构建用 `npm --prefix site run build` 验证。该页面需要 Node.js 20.19+ 或 22.12+，不需要 Python API 或 Redis。

云端工作台控制服务也支持显式固定机器模式。设置 `SUBTRANS_LAUNCHER_MODE=fixed` 和 `SUBTRANS_LAUNCHER_MACHINE_ID`；机器只在页面点击后启动，状态检查保持只读。访客共享现有工作台及其数据。该模式不会创建或删除机器。见 [InstaBox 部署指南](../instabox-quick-start.md#1-准备维护方配置)。

`src/handler/` 提供 HTTP API，`src/core/` 处理下载、转写与字幕，`src/service/` 和 `src/store/` 管理任务与持久化，`src/mcp_server/` 提供 MCP 接入，`web/` 是浏览器工作台。开发规范见 [CONTRIBUTING.md](../../.github/CONTRIBUTING.md)；安全问题请按 [SECURITY.md](../../.github/SECURITY.md) 私下报告，不要提交公开 Issue。

## 许可证与合规

本项目基于 [MIT License](../../LICENSE) 发布。请仅处理你有权访问、下载、转写、翻译和再发布的内容，并遵守目标网站条款、版权限制及所在地法律。
