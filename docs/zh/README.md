# TranslatedSubs 使用指南

[项目首页](../../README.md) · [快速启动](#快速启动) · [REST API](#rest-api) · [MCP](#mcp-server) · [Grok Bot](#grok-bot-特供版) · [常见问题](#常见问题)

## 快速启动

工作台和 REST API 共用 `8000` 端口。可在 macOS、Windows 或 Linux 上[从源码运行](#源码运行准备)，也可用 [Docker Compose](#docker-快速启动)。已经启动了工作台？可以直接[用样片做字幕](#从视频到字幕)。

**从旧版升级时**，保留已有的 `config.local.json`。如果配置还在 `.env` 或 SQLite 中，请在首次启动新版 API 前[迁移旧配置](../local-quick-start.md#从旧版-env-迁移)。

### 源码运行准备

准备 Git、Python 3.10 至 3.12、uv、FFmpeg、FFprobe 和运行中的 Redis 服务。下面的命令会安装样片所需的[本地英译中](../local-translation.md)依赖。只想浏览工作台或使用其他翻译引擎时，可以省略 `--extra local-translation`。

首次使用先克隆仓库，后续命令都在仓库根目录执行。

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
```

接下来按系统选择 [macOS](#macos-构建)、[Windows](#windows-构建) 或 [Linux](#linux)。

### macOS 构建

用 Homebrew 安装依赖。如果已有 Redis 服务，可以跳过 Redis 的安装和启动，在复制配置文件后将 `redis.url` 改为现有服务的地址。

```sh
brew install uv
brew tap homebrew-ffmpeg/ffmpeg
brew install ffmpeg-full redis
brew services start redis
redis-cli ping
```

确认 Redis 返回 `PONG` 后，安装 Python 依赖并启动工作台。

```sh
uv sync --locked --extra local-translation
cp -n config.example.json config.local.json
uv run --locked python -m src.cli
```

### Windows 构建

在 Windows 10 或 11 上用 PowerShell 安装 uv，然后在仓库根目录重新打开 PowerShell。

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

在 [FFmpeg 下载页](https://ffmpeg.org/download.html)选择 Gyan 的 Windows 完整版。将解压后的 `bin` 目录加入 `PATH`，重新打开 PowerShell 并检查安装结果。

```powershell
ffprobe -version
ffmpeg -hide_banner -filters | findstr /i subtitles
```

如果已有 Redis 服务，在下一步复制配置文件后设置 `redis.url`。否则先启动 Docker Desktop 并启用 Linux 容器，再运行以下命令。第二条命令应返回 `PONG`。

```powershell
docker run -d --name translatedsubs-redis --restart unless-stopped -p 127.0.0.1:6379:6379 -v translatedsubs-redis-data:/data redis:7-alpine redis-server --appendonly yes
docker exec translatedsubs-redis redis-cli ping
```

安装 Python 依赖并启动工作台。

```powershell
uv python install 3.12
uv sync --python 3.12 --locked --extra local-translation
if (-not (Test-Path config.local.json)) { Copy-Item config.example.json config.local.json }
uv run --locked python -m src.cli --host 127.0.0.1 --port 8000
```

### Linux

在 Ubuntu 或 Debian 服务器上，可按 [Linux 部署指南](../quick-start-linux.md)安装基础依赖和 systemd 服务，用 `systemctl status subtitles-ai` 检查状态。要跑通样片，还需按指南安装本地翻译依赖。

如果已在本机准备好源码运行环境，在仓库根目录执行以下命令。

```sh
redis-cli ping
uv sync --locked --extra local-translation
cp -n config.example.json config.local.json
uv run --locked python -m src.cli
```

### Docker 快速启动

Compose 会启动工作台和 Redis，镜像已包含 FFmpeg 和 Deno。宿主机只需准备仓库源码和带 Compose 的 Docker。

1. 首次安装时，在仓库根目录将 `config.example.json` 复制为 `config.local.json`。
2. 用下面的值替换 `config.local.json` 中的 `redis`、`paths` 和 `http` 三项，保留 `mcp`。容器通过服务名 `redis` 连接 Redis。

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

3. 默认镜像只包含基础依赖。**如果要用样片体验本地英译中**，构建前在 [Dockerfile](../../Dockerfile) 的 `RUN uv sync` 行末加上 `--extra local-translation`。
4. 在仓库根目录启动两个服务。

   ```sh
   docker compose up -d --build
   ```

升级时请保留两个数据卷。`translatedsubs-data` 存放媒体、模型和任务数据库，`translatedsubs-redis` 通过 AOF 持久化保存业务设置。

## 从视频到字幕

打开[工作台](http://127.0.0.1:8000/)。这次练习在本机转写和翻译，无需翻译 API Key。首次下载模型需要联网。完整步骤见[操作视频](../../site/public/media/learn/flower-guide.mp4)。

1. 打开[模型设置](http://127.0.0.1:8000/model-settings)，下载 **Whisper Tiny**，就绪后点击**设为当前**。
2. 在**设置 → 翻译引擎**里找到**本地 CPU 英译中**，点击**下载并转换**。勾选**在任务页启用**并保存，等模型就绪。
3. 上传仓库 `site/public/media/learn/` 下的 [flower.mp4](../../site/public/media/learn/flower.mp4)。源语言明确选**英语**，目标语言选**简体中文**。本地引擎只支持这个语对。展开**高级设置**，选择**双语**，再点**开始处理**。
4. 任务完成后预览视频，对照声音和画面检查第一句。在字幕编辑器里改好错词，保存并重新封装。下载成片和 SRT，与[校对版字幕](../../site/public/media/learn/flower-translated.srt)对照。

想在播放器里开关字幕，选**软字幕**。想把字幕固定在画面上，选**硬烧录**，需要 FFmpeg 提供 `subtitles` 滤镜（libass）。选择**仅下载**会跳过字幕制作。

## 视频来源与界面语言

工作台默认通过 yt-dlp 下载视频，也可在[插件设置](http://127.0.0.1:8000/settings?tab=plugins)中接入获授权的 [cobalt 服务](../cobalt-download.md)。cobalt 不提供完整格式列表，默认关闭回退。

侧栏可以切换简体中文、英语、印地语、西班牙语、阿拉伯语、法语、葡萄牙语和俄语。浏览器会记住选择。首次打开时跟随浏览器语言，也可在 `web/config.js` 中设置 `UI_LOCALE` 指定默认语言。

<details>
<summary>查看视频来源和完整截图</summary>

[![YouTube](https://img.shields.io/badge/YouTube-FF0033?style=plastic&logo=youtube&logoColor=white)](https://www.youtube.com/)
[![Vimeo](https://img.shields.io/badge/Vimeo-1AB7EA?style=plastic&logo=vimeo&logoColor=white)](https://vimeo.com/)
[![Dailymotion](https://img.shields.io/badge/Dailymotion-0066DC?style=plastic&logo=dailymotion&logoColor=white)](https://www.dailymotion.com/)
[![Twitch](https://img.shields.io/badge/Twitch-9146FF?style=plastic&logo=twitch&logoColor=white)](https://www.twitch.tv/)
[![TikTok](https://img.shields.io/badge/TikTok-111111?style=plastic&logo=tiktok&logoColor=white)](https://www.tiktok.com/)
[![X / Twitter](https://img.shields.io/badge/X%20%28Twitter%29-111111?style=plastic&logo=x&logoColor=white)](https://x.com/)
[![Instagram](https://img.shields.io/badge/Instagram-E4405F?style=plastic&logo=instagram&logoColor=white)](https://www.instagram.com/)
[![AcFun](https://img.shields.io/badge/AcFun-FD4C5D?style=plastic)](https://www.acfun.cn/)
[![Niconico](https://img.shields.io/badge/Niconico-252525?style=plastic&logo=niconico&logoColor=white)](https://www.nicovideo.jp/)

[工作台全图](../assets/readme-demo-1.png) · [字幕效果示例](../assets/readme-demo-2.png)

</details>

### 可选依赖

| 功能 | 安装与检查 |
| --- | --- |
| YouTube 下载 | `uv sync` 已安装 yt-dlp 和 yt-dlp-ejs。在后端 `PATH` 中提供 Deno 或 Node.js 22 及以上版本。Docker 已内置 Deno。Linux 安装器在两者都缺失时会安装 Deno，设置 `SUBTRANS_INSTALL_DENO=0` 可跳过。检查 `/api/health/ready` 中的 `checks.js_runtime` 或访问 `/api/tasks/probe/ytdlp-info`。 |
| Hugging Face Whisper 模型 | `uv sync --extra hf-models` |
| [Kokoro 配音](../tts.md) | 执行 `uv sync --extra tts`，安装系统包 `espeak-ng`，再在工作台下载语音模型。 |
| Demucs | 在后端运行环境中单独安装。 |
| [Google Drive 同步](../../drive-service/README.md) | 准备 Go 1.23 及以上版本，配置 Drive OAuth 后用 `./scripts/start.sh` 同时启动 API 和 sidecar，端口分别为 `8000` 和 `8787`。 |

同时启用多个功能时，在同一条命令里列出需要的依赖，例如 `uv sync --extra local-translation --extra hf-models --extra tts`。使用 Docker 时，将对应依赖和系统包加入镜像后重新构建。

## 工作台页面与独立转写服务

[任务队列](http://127.0.0.1:8000/tasks)、[视频预览](http://127.0.0.1:8000/preview)、[字幕编辑](http://127.0.0.1:8000/editor)、[设置](http://127.0.0.1:8000/settings)、[MCP 说明](http://127.0.0.1:8000/mcp)和[开发者工作台](http://127.0.0.1:8000/developer.html)共用同一个 API 服务。

可选用监听 `8010` 端口的 [HTTP 转写服务](../transcriber-service.md)，或支持自定义 Whisper `.pt` 权重的 [Abstract Subtitle](../../module/abstract-subtitle/README.md)。

要在本机运行内置 HTTP 转写服务，在仓库根目录另开终端执行以下命令。

```sh
uv run uvicorn src.transcriber_server:app --host 127.0.0.1 --port 8010
```

## REST API

工作台与业务 API 由同一个进程提供。打开 [FastAPI 交互文档](http://127.0.0.1:8000/docs) 即可直接试用，无需填写令牌。

**共享部署升级前，请先限制 8000 端口的访问范围。** 普通工作台忽略 Redis 中已有的 `api_token`。任何能连接服务的人都能读取媒体、修改设置和删除任务。Compose 和 Linux 安装器默认仅绑定 `127.0.0.1`。远程访问请使用带身份验证的反向代理或私有网络。云端试用和桌面版仍校验各自的会话凭据。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 存活检查。正常响应为 `{"ok": true}` |
| `GET /api/health/ready` | 就绪状态、缺失依赖和能力标志 |
| `POST /api/tasks` | 用 URL 创建任务。返回 HTTP `201`，任务编号在 `id` 字段中 |
| `POST /api/tasks/upload` | 用上传的本地视频创建任务 |
| `GET /api/tasks` | 按创建时间和 ID 倒序列出任务。可组合 `origin`、`q`（标题、URL 或 ID，不区分大小写，% 和 _ 按字面匹配）、`target_lang`（空或 all 不限）和 `status`（all、active、done、failed 或具体状态，非法值返回 422）。failed 包含已取消任务。用 `limit` 指定页大小，下一页保留筛选条件并传入末条任务 ID 作为 `before_id`。 |
| `GET /api/tasks/{task_id}` | 查询任务状态和进度 |
| `GET /api/tasks/{task_id}/stream` | 服务端推送进度事件 |
| `POST /api/tasks/{task_id}/cancel` | 取消排队或运行中的任务 |
| `POST /api/tasks/{task_id}/retry` | 重试失败任务 |
| `GET /api/tasks/{task_id}/download` | 下载成品视频 |
| `GET /api/tasks/{task_id}/subtitle` | 下载原文或译文，支持 SRT、WebVTT 和 ASS |
| `PUT /api/tasks/{task_id}/subtitles` | [提交字幕条目](#提交自己的字幕)，可指定版本 |
| `POST /api/tasks/{task_id}/subtitles/burn` | 用主字幕重新封装视频 |
| `GET /api/tasks/{task_id}/dubbed` | 下载已生成的配音视频 |
| `POST /api/tasks/probe` | 探测 URL，不下载媒体字节 |
| `GET /api/settings/runtime` | 读取运行时业务设置 |
| `PATCH /api/settings/runtime` | 更新运行时业务设置 |
| `GET /api/settings/models` | 读取模型卡片 |
| `GET /api/settings/translation-engines` | 列出翻译引擎 |
| `GET /api/settings/plugins/instances` | 列出流水线插件实例 |

### 提交自己的字幕

已有 SRT 或 VTT 文件时，先把每段字幕转换成带起止秒数的 JSON 条目。向已完成的任务发送 `PUT /api/tasks/{task_id}/subtitles`。下面的请求体把样片第一句另存为 `review` 版本，保留当前主字幕。

```json
{
  "locale": "translated",
  "version": "review",
  "entries": [
    {"index": 1, "start": 0.11, "end": 4.11, "text": "Look closely at the little red bud.\n仔细看看这朵红色的小花苞。"}
  ]
}
```

每次提交一条轨道的**全部条目**。`locale` 可选 `original` 或 `translated`。省略 `version` 会覆盖对应的主字幕。需要同时保存两条轨道时用 `PUT /api/tasks/{task_id}/subtitles/batch`。重新封装使用主字幕，先在编辑器中核对版本再保存。

## MCP Server

先[启动 Web 工作台](#快速启动)。在 [MCP 调用页](http://127.0.0.1:8000/mcp)查看连接示例和助手提交的任务。MCP 服务通过 `mcp.baseUrl` 访问工作台 API，默认地址是 `http://127.0.0.1:8000`。

- **stdio** 是默认方式。在客户端把工作目录设为仓库的绝对路径，由客户端启动下面的命令。
- **Streamable HTTP** 需要先把 `config.local.json` 中的 `mcp.transport` 改为 `streamable-http`。在仓库根目录另开终端运行下面的命令，再让客户端连接 `http://127.0.0.1:3001/mcp`。

```sh
uv run python -m src.mcp_server.server
```

连接后，将「英文视频链接」换成实际网址，把下面的话发给助手。

> 用 `check_subtitle_setup` 检查本地英译中和硬字幕。条件满足后，为「英文视频链接」制作中英双语硬字幕。只提交一次，跟踪进度，完成后给我视频和 SRT 的下载地址。

详见 [MCP 配置](../mcp-server.md)和 [Agent 调用顺序](../mcp-agent-guide.md)。

## Grok Bot 特供版

**首次部署时**，将[部署提示词](../../site/src/content/wiki/grok-bot.md#首次发给-grok-bot)整段发给具备云电脑权限的 Grok Bot。它会按指令在云电脑上启动工作台，准备 Whisper Tiny 和本地英译中模型，用仓库样片试跑。收到 MP4 和 SRT 后，检查双语字幕，并确认 Bot 已保存并启用“视频双语字幕”技能。

**日常使用时**，在同一对话里发送一条有权在云端处理的英文视频链接。Bot 会把成片和字幕作为附件发回。如果只收到任务编号，让 Bot 用原编号取回文件，避免重复提交。

**自行接入 API 时**，按[部署与调用示例](../GROK_BOT.md#quick-local-deployment)启动服务。调用 `POST /api/tasks` 后保存返回的 `id`，用 `GET /api/tasks/{id}` 查询进度。成功后通过 `GET /api/tasks/{id}/download` 取回视频，通过 `GET /api/tasks/{id}/subtitle?locale=translated&format=srt` 取回字幕。轮询无需 Webhook。

需要主动通知时，可设置 `TRANSLATEDSUBS_WEBHOOK_URL` 或给单个任务传 `webhookUrl`。设置 `TRANSLATEDSUBS_WEBHOOK_SECRET` 后，服务会为回调添加 HMAC-SHA256 签名。回调中的 `task_id` 对应提交时的 `id`。详见 [Webhook 配置与示例](../GROK_BOT.md#webhook-configuration)。

## 关键配置与数据

`config.local.json` 保存 Redis 连接、数据路径以及 HTTP 和 MCP 设置。模型凭据和业务设置通过工作台或 API 修改，保存到 Redis 后对新请求生效，无需重启。不要将 `config.local.json`、`.env`、Cookie、OAuth 凭据或测试媒体提交到 Git。

## 常见问题

| 现象 | 先检查什么 |
| --- | --- |
| 工作台打不开 | 查看[健康检查](http://127.0.0.1:8000/api/health)是否返回 `{"ok": true}`。确认 Redis 服务已启动，`uv sync` 只安装 Redis 客户端。 |
| API 可访问，任务却无法开始 | 查看[就绪检查](http://127.0.0.1:8000/api/health/ready)里的 `ok`、`missing` 和 `capabilities`。即使返回 HTTP 200，部分功能也可能尚未就绪。 |
| `MODEL_NOT_READY` | 确认所选 Whisper 模型已下载并就绪，再单独检查翻译引擎状态。 |
| 硬字幕不可用 | 运行 `ffmpeg -hide_banner -filters`，查找 `subtitles`。如果缺少该滤镜，安装带 libass 的 FFmpeg 或改用软字幕。 |
| MCP 返回 `BUSINESS_UNAVAILABLE` | 先启动 API，再启动 MCP Server。 |

**下载测试通过，YouTube 仍返回 HTTP 403**。下载测试只解析页面并列出格式，不会下载视频流。先[检查 yt-dlp、EJS 和 JavaScript 运行时](../local-quick-start.md#youtube-下载检查)，再查看下载警告和代理设置。需要登录的视频请在设置中配置 Cookie。下载中途失败时，参考 [yt-dlp PO Token 指南](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide)。

## 文档

在[文档目录](../README.md)里按场景查找指南，也可以直接查看[本地快速启动](../local-quick-start.md)、[Linux 部署](../quick-start-linux.md)、[Grok Bot 指南](../GROK_BOT.md)和[转写服务协议](../transcriber-service.md)。后两份为英文。

### macOS 桌面应用（社区预览版）

Apple Silicon 版 `TranslateSub.app` 使用 SwiftUI、AppKit 和 AVKit，自带本地后端和 FFmpeg，使用 SQLite 保存设置。首次启动需要联网准备模型。

从 [GitHub Releases](https://github.com/S-zhi/TranslatedSubs/releases/latest) 下载同一版本的 `TranslateSub-macos-arm64.dmg` 和 `TranslateSub-macos-arm64.sha256`。早期版本可能只有 Linux 安装脚本。社区预览版使用 ad-hoc 签名，未经 Developer ID 签名和 Apple 公证。请先按[桌面安装指南](../macos-desktop-install.md)核对来源和校验值。

开发者可用 `bash scripts/desktop/build.sh` 构建并验证 DMG。详见[产品约定](../macos-desktop-v1-product-brief.md)和[发行检查表](../macos-desktop-release.md)。

### 可选：一键云端试用

[产品展示页](../../site/README.md)独立运行在 `5173` 端口。依次运行 `npm ci --prefix site` 和 `npm --prefix site run dev` 即可本地预览。自托管时用 `npm --prefix site run build:no-trial` 构建，去掉试用界面和 `/api/trials` 请求。

官网使用 `8001` 端口的 [InstaBox 控制服务](../instabox-quick-start.md)，安装时需执行 `sudo bash install.sh --with-cloud-trial`。临时工作台仍需准备模型和翻译引擎。使用[固定机器模式](../instabox-quick-start.md#1-准备维护方配置)时，所有访客共享同一个工作台及其数据。

## 开发

FastAPI 后端同时提供 `web/` 下的原生 JavaScript 工作台。本地调试可运行 `uv run python -m src.cli --debug --port 8000` 跳过启动时的连通性检查。主动探测和下载仍会访问网络。

后端测试运行 `uv run pytest -q`。前端测试需要 Node.js，在 `web/` 目录运行 `npm test`。真实云服务和下载测试需按 [AGENTS.md](../../AGENTS.md) 显式启用。提交前阅读[贡献指南](../../.github/CONTRIBUTING.md)，安全问题请[私下报告](../../.github/SECURITY.md)。

## 许可证与合规

本项目采用 [MIT 许可证](../../LICENSE)。请仅处理和分发已获授权的媒体，并遵守来源网站条款和适用法律。
