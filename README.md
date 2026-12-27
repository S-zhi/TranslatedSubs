English | [简体中文](./docs/zh/README.md) | [हिन्दी](./docs/hi/README.md) | [Español](./docs/es/README.md) | [Français](./docs/fr/README.md) | [Português](./docs/pt/README.md) | [Русский](./docs/ru/README.md)

<div align="center">
  <img src="./docs/assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>An AI-native workbench for video language understanding</strong></p>
  <p>Paste a video link or drop in a local file. TranslatedSubs transcribes, translates, and builds bilingual subtitles, then lets you proofread, restyle, reburn, or dub.<br/>Run fully local with zero API cost, plug in the LLM you choose, or let an AI agent drive it over MCP.</p>
  <p>
    <a href="#who-its-for">Who It's For</a> ·
    <a href="#how-to-use">How to Use</a> ·
    <a href="#core-capabilities">Core Capabilities</a> ·
    <a href="#language--understanding-capabilities">Capability Matrix</a> ·
    <a href="#documentation">Docs</a>
  </p>
</div>

![Bilingual output: English talk with Simplified Chinese subtitles](./site/public/media/subtitle-result.webp)

---

## Who It's For

| You are | What TranslatedSubs does for you |
| --- | --- |
| 🎓 **Language learners / technical researchers** | Turn foreign tech talks and lectures into bilingual hard-subtitle videos and study alongside the original. Transcription and English → Chinese translation can both run on your machine: **no API key, zero API cost**, and offline once the models are ready. |
| 🎬 **Video creators / localization and remix teams** | Connect an LLM and translate video into any of **38 target languages**; choose from **3 bilingual style presets** for hard subtitles; proofread in the web editor while watching and reburn in one click; or produce a **Chinese or English dubbed** version. |
| 🤖 **AI agent developers / automation builders** | Use the **9 MCP tools** so Claude Desktop, Codex, and others can submit videos, track progress, and page through subtitle text; or submit a link with a **signed webhook** and walk away, then continue with summaries, notes, or knowledge-base work when the callback arrives. |
| 🔒 **Privacy- and cost-conscious batch users** | Local Whisper plus local English → Chinese translation run entirely on your machine; run jobs in parallel with live progress, and archive outputs through the Google Drive sidecar. |

---

## How to Use

### Option 1: Web workbench (for people, 3 steps to a finished video)

1. **Add a video.** Paste a video page link (YouTube, Vimeo, TikTok, X, and more) or upload a local video. Use the download probe first to check that a link can be fetched.
2. **Choose languages and engine.** Pick the source and target languages and a translation engine — free local English → Chinese, or an LLM you have configured — then translated-only or bilingual, soft or hard subtitles.
3. **Get the result and proofread.** Follow download, transcription, translation, and packaging in the queue. When it finishes, preview the video, proofread and restyle in the web subtitle editor, reburn in one click, and download the video and subtitle files.

![Web workbench: paste a link, pick languages, follow the queue](./site/public/media/workbench-detail.webp)

### Option 2: For AI agents (MCP / webhooks)

- **MCP.** Connect the TranslatedSubs MCP server (stdio or Streamable HTTP) to Claude Desktop, Codex, or another client, then say: "Make bilingual English–Chinese subtitles for this video." The agent checks setup, probes the link, starts the job, follows progress, and pages through the original or translated subtitle text.
- **Webhooks (fire and forget).** Call `POST /api/tasks` with a video link; the API returns a `task_id` immediately. When the task reaches `SUCCESS`, `FAILED`, or `CANCELLED`, the service sends an HMAC-SHA256 signed notification to your callback URL, so nothing needs to keep polling.

See [MCP Server](./docs/mcp-server.md), the [MCP Agent guide](./docs/mcp-agent-guide.md), and the [automation edition guide](./docs/GROK_BOT.md).

### Option 3: Deploy and run it (fastest start)

<details open>
<summary><strong>Docker (recommended)</strong></summary>

```bash
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp config.example.json config.local.json
```

Edit `config.local.json` and set `redis`, `paths`, and `http` to:

```json
{
  "redis": { "url": "redis://redis:6379/0", "namespace": "translatedsubs-local" },
  "paths": { "dataDir": "/data", "dbPath": "/data/db/app.db" },
  "http": { "host": "0.0.0.0", "port": 8000 }
}
```

```bash
docker compose up -d --build
```

Open <http://localhost:8000/>. The image contains base dependencies only; local translation, Hugging Face models, Kokoro, or Demucs inside the container require adding those dependencies and rebuilding.

</details>

<details>
<summary><strong>From source (macOS / Windows / Linux)</strong></summary>

Requires Python 3.10–3.12, `uv`, Git, FFmpeg/FFprobe (with the libass `subtitles` filter for hard subtitles), and Redis.

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
uv sync
cp config.example.json config.local.json
uv run python -m src.cli
```

Open <http://127.0.0.1:8000/>. Full macOS and Windows steps are in the [build guides](./docs/zh/README.md#从源码构建) (Chinese); Linux servers are covered in [Linux deployment](./docs/quick-start-linux.md).

</details>

<details>
<summary><strong>Optional extras</strong></summary>

- Local English → Chinese: `uv sync --extra local-translation`, then download and convert the model under Settings → Translation engines.
- Hugging Face Whisper models: `uv sync --extra hf-models`.
- Kokoro dubbing: `uv sync --extra tts`, plus the system `espeak-ng` package.
- Demucs vocal separation: installed separately.
- Combine extras in one command, e.g. `uv sync --extra local-translation --extra tts`.

</details>

Before the first subtitle job, download the selected Whisper model under Settings → Local Models.

---

## Core Capabilities

- **Hears the speech.** Local faster-whisper transcription, from Tiny up to Large-v3-turbo, or your own imported Hugging Face Whisper model. Source language can be auto-detected. Optionally separate vocals with Demucs before recognition.
- **Translates your way.** The default is a local CPU English → Simplified Chinese model: no API key, and your data stays on the machine. Or connect DeepSeek, an OpenAI-compatible endpoint, or an Anthropic-compatible endpoint and translate into any of 38 target languages. LLM translation is prompted as a professional subtitle translator, keeping lines aligned, concise, and natural.
- **Reads well on screen.** Translated-only or bilingual, soft or hard subtitles. Hard subtitles offer three ASS style presets (Classic Cinema Bilingual, Dark Immersive Box, Mobile Large) with resolution-aware sizing. Export SRT, WebVTT, or ASS.
- **Speaks it.** Optional local Kokoro dubbing in Chinese and English, aligned line by line to the subtitle timeline. With Demucs, keep, lower, or replace the original voice.
- **Stays editable.** A built-in subtitle editor with an audio-video proofing player, search and replace, and subtitle versions. Reburn in one click after editing.
- **Scales and syncs.** Run multiple jobs in parallel with SSE live progress; the storage dashboard shows artifact usage and cleans up safely; the Google Drive sidecar uploads, downloads, and manages task files.

---

## Language & Understanding Capabilities

| Capability | Scope | Notes |
| --- | --- | --- |
| **Speech recognition (ASR)** | Local faster-whisper: Tiny / Base / Small / Medium / Large-v1 / v2 / v3 / Large-v3-turbo (including .en variants); import local Hugging Face Whisper model folders (.bin / .safetensors) | Source language: auto-detect, or English, Chinese, Hindi, Spanish, Arabic, French, Portuguese, Russian, German, Korean, Japanese. Word-level timestamps. Optional CUDA / Apple MPS acceleration |
| **Remote transcription** | Compatible HTTP transcription service | Ships a standalone Whisper HTTP service (`module/abstract-subtitle`) that can load custom fine-tuned `.pt` checkpoints |
| **Vocal separation** | Demucs (`htdemucs` / `mdx_q`) | Extract vocals before recognition; manage the original voice for dubbing |
| **Local translation** | `Helsinki-NLP/opus-mt-en-zh`, CTranslate2 INT8, CPU | English → Simplified Chinese only; no API key; works offline once the model is ready |
| **LLM translation** | DeepSeek, OpenAI-compatible, Anthropic-compatible, custom services | 38 target languages, including Simplified/Traditional Chinese, English, Japanese, Korean, Spanish, French, German, Russian, Arabic, Hindi |
| **Subtitle formats** | Translated-only / bilingual; soft / hard | Three ASS bilingual style presets; export SRT / WebVTT / ASS |
| **Proofreading** | Web subtitle editor | Synced playback, single-line loop, search and replace, version switching, atomic bilingual save, mode and style selection on reburn |
| **Dubbing (TTS)** | Kokoro, local CPU, Chinese and English | Chinese voices `zf_001`, `zm_010`; English voices `af_maple`, `af_sol`; original voice: keep / lower / replace |
| **Agent access** | MCP (stdio / Streamable HTTP), REST API, signed webhooks | 9 MCP tools: `check_subtitle_setup`, `probe_video`, `start_subtitle_pipeline`, `get_task_status`, `get_task_subtitles`, `get_task_artifacts`, `list_tasks`, `cancel_task`, `retry_task` |
| **Extensions & deployment** | Plugin instances, yt-dlp / cobalt downloads, Google Drive sidecar, Docker | Reusable plugin instances for 7 pipeline stages; hard-subtitle burning can use NVIDIA NVENC or Apple VideoToolbox; interface in 8 languages |

> Machine-generated subtitles should be reviewed before publishing.

<!--
Recommended new promo assets (not in the repository yet):
1. ~10 s before/after GIF: original clip → bilingual hard subtitles → proofread and reburned.
2. Subtitle editor screenshot: synced proofing + search/replace + style preset switch.
3. Agent demo: one sentence in Claude Desktop / Codex starts a video translation and reads back the subtitles.
4. Dubbing demo: short clip comparing original audio and Chinese dubbing.
-->

---

## Current Status & Roadmap

<details>
<summary><strong>Platforms and development status</strong></summary>

- **Web workbench:** runs from source on macOS, Windows, and Linux, or via Docker.
- **macOS desktop app (Apple Silicon):** in development; no signed, notarized release is available yet. The first release aims to need no Python, Redis, or FFmpeg setup and to produce bilingual English–Chinese hard subtitles with local transcription and translation. Performance, minimum OS version, and signing/notarization have not passed acceptance. See the [desktop install guide](./docs/macos-desktop-install.md) and [release checklist](./docs/macos-desktop-release.md).
- **Plugin system:** manages instances of built-in implementations; third-party plugin installation, discovery, sandboxing, and hot loading are not supported.
- **"Handwritten board / on-screen text recognition"**, mentioned in the previous README tagline: no implementation was found in the current code, so this draft does not list it as a delivered capability.

</details>

---

## Documentation

- [Documentation index](./docs/README.md)
- [Local quick start](./docs/local-quick-start.md) · [Linux deployment](./docs/quick-start-linux.md)
- [Local translation](./docs/local-translation.md) · [TTS guide](./docs/tts.md) · [Transcriber service protocol](./docs/transcriber-service.md)
- [MCP Server](./docs/mcp-server.md) · [MCP Agent guide](./docs/mcp-agent-guide.md) · [Automation edition](./docs/GROK_BOT.md)
- [Plugin instances](./docs/plugin-instances.md) · [cobalt downloads](./docs/cobalt-download.md) · [Google Drive sidecar](./drive-service/README.md)

## Development

Python 3.10–3.12, FastAPI, and FFmpeg on the backend; vanilla JavaScript on the frontend. Tests: `uv run pytest -q`; frontend tests: `npm test` in `web/`. See [CONTRIBUTING.md](./.github/CONTRIBUTING.md); report security issues privately via [SECURITY.md](./.github/SECURITY.md).

## License and Compliance

Released under the [MIT License](./LICENSE). Process only media you are authorized to access, download, transcribe, translate, and redistribute, and comply with the source site's terms, copyright restrictions, and applicable laws.
