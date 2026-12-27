English | [简体中文](./docs/zh/README.md) | [हिन्दी](./docs/hi/README.md) | [Español](./docs/es/README.md) | [Français](./docs/fr/README.md) | [Português](./docs/pt/README.md) | [Русский](./docs/ru/README.md)

<div align="center">
  <img src="./docs/assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>Understand both speech and on-screen text in video, from transcription and subtitle translation to handwritten board recognition.</strong></p>
  <p>Quick deployment with MCP integration.</p>
</div>

TranslatedSubs is a video and audio understanding workbench for downloading media, transcribing speech, translating subtitles, and recognizing written content in videos.

- **Video from multiple sources**: Download directly from supported video platforms, without downloading and re-uploading files by hand.
- **Flexible local deployment and model choices**: Start quickly or run a lightweight setup; configure more capable models for better matching, including community models.
- **Parallel tasks and resource visibility**: Run multiple jobs at once and review their status and resource use. Google Drive sync is also available.
- **Replaceable transcription backends**: Use in-process faster-whisper, the bundled HTTP transcriber, or a compatible custom HTTP service.
- **Use across devices**: Run the web workbench from source on Windows, macOS, and Linux. The Apple Silicon desktop app is in development; no signed desktop release is available yet.

## Ways to use TranslatedSubs

Start with the path that matches how you want to work. The business API and web workbench share one process on port `8000`. Most other entry points call that same API.

| Entry point | What it is | Who it is for | How to start | Guide |
| --- | --- | --- | --- | --- |
| **Web workbench** | Browser UI for jobs, preview, subtitle editing, settings, and downloads | People who want to process a video by hand | `uv run python -m src.cli`, then open <http://127.0.0.1:8000/> | [Local quick start](./docs/local-quick-start.md) (Chinese) |
| **REST API** | FastAPI for task submit, status, health, and settings | Scripts, integrations, and operators | Same API process. Interactive docs: <http://127.0.0.1:8000/docs> | [Key endpoints](#rest-api) |
| **MCP Server** | Adapter that lets AI clients create and track jobs over the business API | Codex, Claude Desktop, and other MCP hosts | Start the API, then `uv run python -m src.mcp_server.server` | [MCP Server](./docs/mcp-server.md) (Chinese) |
| **Grok Bot edition** | Fire-and-forget `POST /api/tasks` plus HMAC-SHA256 terminal webhooks | Grok Bot and other automation that should submit a URL and wait | Same API. Set `TRANSLATEDSUBS_WEBHOOK_URL` and `TRANSLATEDSUBS_WEBHOOK_SECRET` | [Grok Bot guide](./docs/GROK_BOT.md) |
| **macOS desktop app** | Native SwiftUI app for Apple Silicon | Desktop users who want a packaged app | [GitHub Releases](https://github.com/S-zhi/TranslatedSubs/releases/latest) · unnotarized community preview | [Desktop install and development](./docs/macos-desktop-install.md) (Chinese) |
| **Standalone transcriber** | HTTP Whisper service on port `8010` | Deployments that isolate transcription from the main API | `uv run uvicorn src.transcriber_server:app --host 0.0.0.0 --port 8010` | [Transcriber protocol](./docs/transcriber-service.md) |
| **Linux installer** | Ubuntu/Debian install with systemd | Server operators | `curl -fsSL https://github.com/S-zhi/TranslatedSubs/releases/latest/download/install.sh \| sudo bash` | [Linux deployment](./docs/quick-start-linux.md) (Chinese) |
| **Docker Compose** | API plus Redis in containers | Hosts that should not install Python, Redis, or FFmpeg | `docker compose up -d --build` | [Docker quick start](#docker-quick-start) |
| **Google Drive sidecar** | Optional local Drive sync on port `8787` | Shared file workflows | `./scripts/start.sh` after Drive OAuth setup | [Drive sidecar](./drive-service/README.md) (Chinese) |
| **Product site** | Independent marketing page on port `5173` | Visitors and site maintainers | `npm --prefix site run dev` | [Product site](./site/README.md) (Chinese) |
| **Cloud trial launcher** | Optional official-site control service on port `8001` | Maintainers of the trial-enabled product site | `uv run python -m src.instabox_launcher --host 127.0.0.1 --port 8001` | [InstaBox trial deploy](./docs/instabox-quick-start.md) (Chinese) |

The optional [Abstract Subtitle Whisper service](./module/abstract-subtitle/README.md) (Chinese) is a separate HTTP transcriber that can load official Whisper models or a custom Whisper `.pt` checkpoint.

Workbench pages after the API is running:

- `/` and `/tasks` — job queue
- `/preview` — video preview
- `/editor` — subtitle editor
- `/model-settings` — model cards
- `/settings` — translation engines, audio, download probe, Drive, and plugins (`/settings?tab=plugins`)
- `/mcp` — MCP usage notes in the UI
- `/developer.html` — standalone developer workbench

Supported video platforms:
[![YouTube](https://img.shields.io/badge/YouTube-FF0033?style=plastic&logo=youtube&logoColor=white)](https://www.youtube.com/)
[![Vimeo](https://img.shields.io/badge/Vimeo-1AB7EA?style=plastic&logo=vimeo&logoColor=white)](https://vimeo.com/)
[![Dailymotion](https://img.shields.io/badge/Dailymotion-0066DC?style=plastic&logo=dailymotion&logoColor=white)](https://www.dailymotion.com/)
[![Twitch](https://img.shields.io/badge/Twitch-9146FF?style=plastic&logo=twitch&logoColor=white)](https://www.twitch.tv/)
[![TikTok](https://img.shields.io/badge/TikTok-111111?style=plastic&logo=tiktok&logoColor=white)](https://www.tiktok.com/)
[![X / Twitter](https://img.shields.io/badge/X%20%28Twitter%29-111111?style=plastic&logo=x&logoColor=white)](https://x.com/)
[![Instagram](https://img.shields.io/badge/Instagram-E4405F?style=plastic&logo=instagram&logoColor=white)](https://www.instagram.com/)
[![AcFun](https://img.shields.io/badge/AcFun-FD4C5D?style=plastic)](https://www.acfun.cn/)
[![Niconico](https://img.shields.io/badge/Niconico-252525?style=plastic&logo=niconico&logoColor=white)](https://www.nicovideo.jp/)
[![Pornhub](https://img.shields.io/badge/Pornhub-FF9900?style=plastic)](https://www.pornhub.com/)

![TranslatedSubs](./docs/assets/readme-demo-1.png)

![TranslatedSubs](./docs/assets/readme-demo-2.png)

## Quick start

The source, Redis, and Docker steps below start the server and browser workbench. Desktop mode uses its own SQLite configuration and does not ask ordinary users to run Redis.

Required for source installs: Python 3.10–3.12, `uv`, Git, FFmpeg/FFprobe (with the `subtitles`/libass filter for hard subtitles), and a running Redis service. `uv sync` installs Python packages, including the Redis client (`redis>=5`); it does not install or start the Redis server.

Install optional dependencies only for the features you use:

- Local English → Simplified Chinese translation: `uv sync --extra local-translation` (then download and convert the model in Settings). See the [local translation guide](./docs/local-translation.md) (Chinese).
- Hugging Face Whisper models: `uv sync --extra hf-models`.
- Kokoro TTS: `uv sync --extra tts`, plus the system `espeak-ng` package; download models at runtime. See the [TTS guide](./docs/tts.md) (Chinese).
- Demucs must be installed separately. Go 1.23 or later is only needed for the Google Drive sidecar; Node.js is only needed for frontend tests.
- Optional cobalt downloads: connect a self-hosted or otherwise authorized cobalt API (for example `ghcr.io/imputnet/cobalt:11`). `httpx` is already a base dependency. When cobalt is not configured, downloads still use yt-dlp. See the [cobalt download guide](./docs/cobalt-download.md) (Chinese).
- YouTube downloads: `uv sync` includes yt-dlp's default dependencies and its matching `yt-dlp-ejs` package. The official `Dockerfile` bundles a pinned Deno binary at `/usr/local/bin/deno`, and `install.sh` installs Deno there by default when neither Deno nor Node.js 22+ is present in the service `PATH` (set `SUBTRANS_INSTALL_DENO=0` to skip). For manual local setups, install Deno or Node.js 22 or later on the backend machine; both runtimes are enabled for downloads and probes and reported via `/api/tasks/probe/ytdlp-info` and `/api/health/ready` (`checks.js_runtime`).

If enabling multiple Python extras, include them in one `uv sync` command, for example `uv sync --extra local-translation --extra hf-models --extra tts`.

### macOS

To run the project locally on macOS, you need Python 3.10–3.12, `uv`, and FFmpeg built with libass support. The API also serves the web workbench. YouTube downloads additionally need Deno or Node.js 22 or later; see the [download checks](./docs/local-quick-start.md#youtube-下载检查) (Chinese).

Run these commands in a suitable directory:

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

The Redis check should print `PONG`. If Redis is already running elsewhere, you can use it by setting `redis.url` in `config.local.json`; you do not need to install another Redis server.

`config.local.json` stores this machine's Redis connection and filesystem/listener paths. Configure models and API credentials from Settings after startup; saved settings apply to new requests without restarting the service.

Start the API and web workbench:

```sh
uv run python -m src.cli
```

For local debugging, use the dedicated launcher to skip the fixed website
availability probe that normally runs during API startup:

```sh
uv run python -m src.cli --debug --port 8000
```

Debug mode only skips that startup probe. Explicit probes, downloads, and
other business requests still run normally and report their failures.

Open <http://127.0.0.1:8000/>. Check the service and confirm FFmpeg has the hard-subtitle filter with:

```sh
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/health/ready
ffmpeg -hide_banner -filters | grep " subtitles "
```

### Windows

On Windows 10 or 11, you can run TranslatedSubs from source in PowerShell. The project supports Python 3.10–3.12; these steps use Python 3.12 and install the versions pinned in `uv.lock`. The API serves the web workbench. For YouTube downloads, install Deno or Node.js 22 or later and make it available on the backend's `PATH`.

1. Install `uv`:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   Reopen PowerShell after installation.

2. Install FFmpeg. On the [FFmpeg download page](https://ffmpeg.org/download.html), choose a Windows build and download Gyan's full build. Extract it and add its `bin` directory (for example, `C:\ffmpeg\bin`) to `PATH`, then reopen PowerShell. Check that `ffmpeg`, `ffprobe`, and the hard-subtitle filter are available:

   ```powershell
   ffprobe -version
   ffmpeg -hide_banner -filters | findstr /i subtitles
   ```

3. Clone the project, install dependencies, and create the local configuration:

   ```powershell
   git clone https://github.com/S-zhi/TranslatedSubs.git
   cd TranslatedSubs
   uv python install 3.12
   uv sync --python 3.12 --locked
   Copy-Item config.example.json config.local.json
   ```

   Start Docker Desktop with Linux containers, then run this single PowerShell command to start Redis as a separate service:

   ```powershell
   docker run -d --name translatedsubs-redis --restart unless-stopped -p 127.0.0.1:6379:6379 -v translatedsubs-redis-data:/data redis:7-alpine redis-server --appendonly yes
   ```

   Check that Redis responds with `PONG`:

   ```powershell
   docker exec translatedsubs-redis redis-cli ping
   ```

   If you already use a Redis service elsewhere, set `redis.url` in `config.local.json` to its address instead. `uv sync` installs the Python Redis client, not the Redis server.

Start the API and web workbench:

```powershell
uv run --locked python -m src.cli --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/>. Check the service with:

```powershell
curl.exe http://127.0.0.1:8000/api/health
curl.exe http://127.0.0.1:8000/api/health/ready
```

### Linux

On Ubuntu or Debian, the recommended path is the one-click installer in the [Linux deployment guide](./docs/quick-start-linux.md) (Chinese). After install, check `systemctl status subtitles-ai` and `curl http://127.0.0.1:8000/api/health`. Source installs on Linux follow the same `uv sync`, `config.local.json`, and `uv run python -m src.cli` steps as macOS.

### Docker quick start

Run this from the repository root:

```bash
cp config.example.json config.local.json
docker compose up -d --build
```

Before starting Compose, edit `config.local.json` so the API container can reach the Redis service and use its persistent data volume. Replace its `redis`, `paths`, and `http` values with:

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

Compose pulls and starts Redis automatically, so the host does not need Redis, Python, `uv`, or FFmpeg installed for this deployment. The API and Redis use separate persistent volumes; Redis AOF persistence is enabled. Keep both volumes when upgrading so tasks, media, and configuration survive container replacement.

The Docker image installs the base Python dependencies only. To use local translation, Hugging Face Whisper, Kokoro TTS, or Demucs in Docker, add the corresponding optional Python packages and required system tools to the image build before rebuilding; TTS also needs `espeak-ng`. Download model files separately through the workbench as needed.

Open <http://localhost:8000/>. Run `curl http://127.0.0.1:8000/api/health` to check that the API is running; a healthy response contains `"ok":true`. `/api/health/ready` also reports whether the translation key, FFmpeg, storage paths, and hard-subtitle filter are ready. See the [documentation index](./docs/README.md) (Chinese) for local development, Linux deployment, and extensions.

## REST API

The workbench and its API share a process. Open the [interactive API docs](http://127.0.0.1:8000/docs) to try a request without credentials.

**Before upgrading a shared installation**, restrict access to port 8000. The workbench ignores any existing Redis `api_token`. Anyone who can reach it can read media, change settings and delete tasks. Compose and the Linux installer now bind to `127.0.0.1` by default. For remote access, use an authenticated reverse proxy or a private network. Cloud trials and the desktop app still require session credentials.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health` | Liveness. A healthy response is `{"ok": true}` |
| `GET /api/health/ready` | Readiness, missing dependencies, and capability flags |
| `POST /api/tasks` | Create a URL task. Returns `201` and a `task_id` |
| `POST /api/tasks/upload` | Create a task from an uploaded local video |
| `GET /api/tasks` | List tasks |
| `GET /api/tasks/{task_id}` | Task status and progress |
| `GET /api/tasks/{task_id}/stream` | Server-sent progress events |
| `POST /api/tasks/{task_id}/cancel` | Cancel a queued or running task |
| `POST /api/tasks/{task_id}/retry` | Retry a failed task |
| `GET /api/tasks/{task_id}/download` | Download the finished video |
| `GET /api/tasks/{task_id}/subtitle` | Download subtitle files |
| `POST /api/tasks/probe` | Probe a URL without downloading media bytes |
| `GET /api/settings/runtime` | Read runtime business settings |
| `PATCH /api/settings/runtime` | Update runtime business settings |
| `GET /api/settings/models` | Read model cards |
| `GET /api/settings/translation-engines` | List translation engines |
| `GET /api/settings/plugins/instances` | List pipeline plugin instances |

Grok Bot and other automation can submit with `POST /api/tasks` and wait for a signed webhook. See the [Grok Bot guide](./docs/GROK_BOT.md).

## MCP Server

The MCP server is an adapter over the business API. It does not read the task database or media directories directly. Start the API first, then run:

```sh
uv run python -m src.mcp_server.server
```

Desktop MCP hosts typically use stdio. For Streamable HTTP, set `mcp.transport` to `streamable-http` in `config.local.json` and connect clients to <http://127.0.0.1:3001/mcp>. Tool order, error codes, and setup checks are in the [MCP Server guide](./docs/mcp-server.md) and [MCP Agent guide](./docs/mcp-agent-guide.md) (both Chinese).

## Grok Bot edition

Grok Bot can submit a video URL, leave the local pipeline running, and receive a signed callback when the task reaches `SUCCESS`, `FAILED`, or `CANCELLED`. Configure a global callback with `TRANSLATEDSUBS_WEBHOOK_URL` and `TRANSLATEDSUBS_WEBHOOK_SECRET`, or send `webhookUrl` on a single `POST /api/tasks` request. When a secret is set, callbacks include `X-TranslatedSubs-Signature` with an HMAC-SHA256 digest. Full setup, payload fields, and a sample request are in the [Grok Bot guide](./docs/GROK_BOT.md).

## macOS desktop app (in development)

For the Apple Silicon preview, open [GitHub Releases](https://github.com/S-zhi/TranslatedSubs/releases/latest) and download `TranslateSub-macos-arm64.dmg` and `TranslateSub-macos-arm64.sha256` from the same release. Older releases may only include the Linux installer. The app targets macOS 14 and uses SwiftUI, AppKit and AVKit.

**The preview uses an ad-hoc signature and has no Developer ID signature or Apple notarization.** In the download directory run `shasum -a 256 -c TranslateSub-macos-arm64.sha256`. A matching checksum verifies the file against the download, not the developer's identity. If you trust the source, drag the app to Applications. If macOS blocks first launch because it cannot verify the developer, see [Apple’s guidance](https://support.apple.com/102445) and the [installation guide](./docs/macos-desktop-install.md) (Chinese).

The development DMG includes Python and FFmpeg. It uses SQLite and requires no Redis server or API key. On first launch it downloads models for local transcription and English to Simplified Chinese translation. It burns both subtitle tracks into the output video. Model download still needs network access and time. Public YouTube downloads depend on the user's network path to the video; local-video processing can run independently. Machine-generated subtitles still need human review.

Closing the window continues background work. An explicit quit asks for confirmation when jobs are active. Interrupted jobs can be retried after reopen; resume from the interrupted point is not guaranteed. Updates only check versions, show notes, and point to a new DMG for the user to install. That flow still needs full acceptance testing. The M1 / 8 GB, 60-minute 1080p two-hour processing target, minimum macOS version, network reachability, and signing/notarization have not passed acceptance. See the [release checklist](./docs/macos-desktop-release.md) and [product brief](./docs/macos-desktop-v1-product-brief.md) (both Chinese).

On Apple Silicon with Swift 6, `uv`, and the macOS command-line tools installed, run these commands from the repository root to build and check a local development DMG.

```sh
uv sync --locked --python 3.12 --group desktop-build --extra local-translation
bash scripts/desktop/build.sh
```

The script fetches hash-pinned ARM64 FFmpeg, FFprobe and Noto Sans SC assets with system `curl`, extracts the Zstandard archive with system `tar`, and writes the app, DMG and SHA-256 file to `dist/desktop`. It mounts the image read-only, copies the app to a temporary directory and tests subtitle rendering and backend startup without downloading models. Pass a fresh output directory for a second build. Automated patch releases run this build with the release tag and attach the verified image and checksum alongside the Linux installer.

## Optional one-click cloud trials

**Official-site-only capability.** The product site builds with the trial entry point by default, but self-hosted marketing pages should use `npm --prefix site run build:no-trial` (`SUBTRANS_ENABLE_CLOUD_TRIAL=0`), which removes the trial UI, the `#cloud-start` anchor, and every `/api/trials` request from the artifact. The control service is likewise opt-in at install time: `sudo bash install.sh --with-cloud-trial`.

The independent [product website](./site/README.md) can create short-lived workbenches using the maintainer's InstaBox account through `python -m src.instabox_launcher`. The control service holds the API key, reserves capacity, verifies per-instance authentication, and reclaims machines after expiry. Visitors need no InstaBox account or terminal commands. See the [deployment guide](./docs/instabox-quick-start.md) (Chinese) for same-origin routing, persistent SQLite, server secrets, and launch verification. A `build:no-trial` deployment shows no trial UI at all; only the trial-enabled build displays the trial as unavailable until the control service is configured. The base trial still requires model/engine preparation for subtitle processing; real-account provisioning must be verified before release.

## Capabilities

- **Subtitle pipeline**: Download, transcribe, translate, and produce soft or hard subtitles for faster understanding and cross-language viewing.
- **Web workbench**: Queue jobs, follow progress, preview video, edit subtitles, and download results in a browser.
- **Localized interface**: Switch between Simplified Chinese, English, Hindi, Spanish, Arabic, French, Portuguese, and Russian from the sidebar. The choice is saved in the browser; on first visit, the browser language is used unless the deployment has set a default. Set the default with `UI_LOCALE` in `web/config.js`.
- **MCP integration**: Let Codex, Claude Desktop, and other AI clients create and track jobs from natural language.
- **Grok Bot edition**: Submit a video URL fire-and-forget, run the local zero-LLM-cost pipeline, and receive a signed webhook when the task finishes. See the [Grok Bot guide](./docs/GROK_BOT.md).
- **Google Drive extension**: Upload, download, and organize task files when results need to move through a shared file workflow.
- **Replaceable transcription backends**: Choose local faster-whisper or a compatible HTTP service for different cost, speed, and privacy needs.
- **Plugin instances**: Manage instances, defaults, and model/engine bindings for seven pipeline stages at `/settings?tab=plugins`. Advanced task options can pin an instance; creation preflights and freezes the execution plan. Eight built-in implementations include optional cobalt download and probe. The initial download default remains yt-dlp. Cobalt does not provide a full format list, and fallback stays off by default. See the [plugin instance guide](./docs/plugin-instances.md) and [cobalt download guide](./docs/cobalt-download.md) (both Chinese).

## From video to subtitles

1. Paste a video page URL into the Web workbench or upload a local video. You can use the download probe to check a URL first.
2. Choose the source and target languages, translated-only or bilingual subtitles, and soft or hard subtitles. The default transcription backend is local faster-whisper. Before the first subtitle job, download the selected model in the Local Models settings and wait until it is ready.
3. Submit the job and follow download, audio extraction, transcription, translation, and packaging in the queue. When it succeeds, preview the video, edit subtitles, package it again, and download the video and SRT. A video-only job produces no subtitles.

Soft subtitles can be toggled in a player. Hard subtitles are written into the picture and require FFmpeg's `subtitles` (libass) filter. The first run may need a model download and access to external services, so allow enough network bandwidth and disk space. AI clients can use the same pipeline through the [MCP Agent guide](./docs/mcp-agent-guide.md) (Chinese).

## Key configuration and data

Copy `config.example.json` to `config.local.json` and start Redis. The default translator is the local CPU English → Simplified Chinese model; install it with `uv sync --extra local-translation`, then download and convert it from Settings → Translation engines. Add model credentials and business settings in Settings or through the configuration API. They are saved to Redis and apply to new requests without a service restart. The bootstrap template lists machine-local Redis, data path, and listener defaults.

For an existing installation, prepare Redis and `config.local.json`, then run the explicit migration before the new API's first startup; the app does not import old `.env` or SQLite settings automatically. Follow the [migration steps](./docs/local-quick-start.md#从旧版-env-迁移) (Chinese).

Keep the configured data and Redis volumes when upgrading. Do not commit `config.local.json`, `.env`, cookies, OAuth credentials, or generated test media. Google Drive requires a separate sidecar; see the [local quick start](./docs/local-quick-start.md) (Chinese).

## Troubleshooting

- The API responds, but jobs cannot start: inspect `checks` and `capabilities` from `/api/health/ready` for the key, FFmpeg/FFprobe, yt-dlp, and storage status.
- `MODEL_NOT_READY`: download and verify the selected Whisper model in Local Models before creating a subtitle job.
- Hard subtitles are unavailable: install FFmpeg with libass or choose soft subtitles. Check with `ffmpeg -hide_banner -filters | grep ' subtitles '`.
- A URL fails to download, or YouTube returns HTTP 403: follow the [YouTube download checks](./docs/local-quick-start.md#youtube-下载检查) (Chinese) to verify yt-dlp, EJS, and the backend's JavaScript runtime, then inspect the service's yt-dlp warnings and proxy route. The download probe only checks whether yt-dlp can parse the page and list media formats; it does not request the media bytes, so a successful probe does not prove that the selected media stream can be downloaded. Configure a cookie file in Settings when the video requires login. For YouTube downloads that start but fail partway through, see the [yt-dlp PO Token guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) for GVS token requirements and supported provider plugins.
- MCP tools return `BUSINESS_UNAVAILABLE`: start the business API with `uv run python -m src.cli` before launching the MCP server.

## Documentation

Most detailed guides below are in Chinese; the Grok Bot guide and transcriber protocol are in English.

- [Documentation index](./docs/README.md) (Chinese)
- [Local quick start](./docs/local-quick-start.md) (Chinese)
- [macOS desktop install and development (in development)](./docs/macos-desktop-install.md) (Chinese)
- [macOS desktop release checklist](./docs/macos-desktop-release.md) (Chinese)
- [Linux deployment](./docs/quick-start-linux.md) (Chinese)
- [MCP Server](./docs/mcp-server.md) (Chinese)
- [MCP Agent guide](./docs/mcp-agent-guide.md) (Chinese)
- [Grok Bot edition](./docs/GROK_BOT.md)
- [Transcriber service protocol](./docs/transcriber-service.md)
- [Plugin instances and task selection](./docs/plugin-instances.md) (Chinese)
- [Cobalt download, self-hosting, and fallback](./docs/cobalt-download.md) (Chinese)
- [Local English → Chinese translation](./docs/local-translation.md) (Chinese)
- [TTS guide](./docs/tts.md) (Chinese)
- [InstaBox cloud trial deploy](./docs/instabox-quick-start.md) (Chinese)
- [Google Drive sidecar](./drive-service/README.md) (Chinese)
- [Product site](./site/README.md) (Chinese)
- [Abstract Subtitle Whisper service](./module/abstract-subtitle/README.md) (Chinese)

## Development

The project uses Python 3.10–3.12, FastAPI, FFmpeg, and vanilla JavaScript. For local development, run `uv sync` and then `uv run python -m src.cli`; the same service hosts the frontend. Run backend tests with `uv run pytest -q` and frontend tests with `npm test` from `web/`. Tests that use real cloud services and downloads require explicit opt-in; see [AGENTS.md](./AGENTS.md) (Chinese).

The independent product landing page lives in [`site/`](./site/README.md). It uses React and Vite, with a GhostFibers hero blending into a shared Particles background for the video and product advantages. The video heading uses React Bits SplitText with GSAP. The video is currently a locally hosted CC0 placeholder. Run `npm ci --prefix site` and `npm --prefix site run dev` to open it at <http://127.0.0.1:5173/>; verify the static build with `npm --prefix site run build`. This page needs Node.js 20.19+ or 22.12+ and does not require the Python API or Redis.

The cloud workbench controller also supports an explicit fixed-machine mode. Set `SUBTRANS_LAUNCHER_MODE=fixed` and `SUBTRANS_LAUNCHER_MACHINE_ID`; the machine starts only after a page click, while status checks remain read-only. Visitors share the existing workbench and its data. This mode never creates or deletes machines. See the [InstaBox deployment guide](docs/instabox-quick-start.md#1-准备维护方配置) (Chinese).

`src/handler/` serves the HTTP API; `src/core/` handles downloads, transcription, and subtitles; `src/service/` and `src/store/` manage jobs and persistence; `src/mcp_server/` provides MCP; and `web/` is the browser workbench. See [CONTRIBUTING.md](.github/CONTRIBUTING.md) (Chinese) for development guidelines. Report security issues privately through [SECURITY.md](.github/SECURITY.md), not a public issue.

## License and compliance

Released under the [MIT License](./LICENSE). Process only media you are authorized to access, download, transcribe, translate, and redistribute, and comply with the source site's terms, copyright restrictions, and applicable laws.
