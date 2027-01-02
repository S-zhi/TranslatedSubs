[简体中文](../../README.md) | English | [हिन्दी](../hi/README.md) | [Español](../es/README.md) | [Français](../fr/README.md) | [Português](../pt/README.md) | [Русский](../ru/README.md)

<div align="center">
  <img src="../assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>More than subtitles. Translate everything heard and seen in a video.</strong></p>
  <p>TranslatedSubs is an open-source, self-hosted bilingual subtitle workbench. The stable subtitle workflow is available on the web, in the native macOS preview, via MCP, and through Grok Bot. Full-frame translation and open-source Agent Skills are in development for v2.0.</p>
  <p>
    <a href="https://github.com/S-zhi/TranslatedSubs/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/S-zhi/TranslatedSubs" /></a>
    <a href="../../LICENSE"><img alt="MIT License" src="https://img.shields.io/github/license/S-zhi/TranslatedSubs" /></a>
    <a href="https://github.com/S-zhi/TranslatedSubs/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/S-zhi/TranslatedSubs?style=flat" /></a>
    <img alt="Python 3.10–3.12" src="https://img.shields.io/badge/Python-3.10--3.12-3776AB?logo=python&logoColor=white" />
    <a href="../zh/README.md#mcp-server"><img alt="MCP Ready" src="https://img.shields.io/badge/MCP-Ready-0F766E" /></a>
  </p>
  <p><a href="#ways-to-use">Ways to use</a> · <a href="#capabilities">Capabilities</a> · <a href="#comparison">Comparison</a> · <a href="#quick-start">Quick start</a> · <a href="#demo">Demo</a> · <a href="#product-video">Product video</a> · <a href="#roadmap">Roadmap</a> · <a href="#build">Build</a> · <a href="#contribute">Contribute</a></p>
</div>

## How it works

```mermaid
flowchart LR
  A["Video input<br/>YouTube / X / local files<br/>GitHub recordings (planned #598)"]
  B["Transcription and text recognition<br/>Whisper model store<br/>+ Vision OCR (v2 in development)"]
  C["Translation and review<br/>Offline CPU / OpenAI / Anthropic<br/>Edit each line and fine-tune timing"]
  D["Delivery<br/>Web workbench · native macOS app · MCP<br/>v2 offline HTML & burned-in MP4"]
  A --> B --> C --> D
```

## Ways to use

| Interface | What you can do | Get started |
| --- | --- | --- |
| **Web workbench** | Preview the video, edit subtitles, and export the result in your browser on Windows, macOS, or Linux. | [Set up the workbench](#quick-start), then [open it](http://127.0.0.1:8000/) |
| **macOS desktop app** | Create subtitles with a native Apple Silicon app. Models and jobs stay on your Mac. | [Release assets](https://github.com/S-zhi/TranslatedSubs/releases/latest) · [Installation and verification](../macos-desktop-install.md) |
| **MCP** | Ask Codex, Claude Desktop, or another AI assistant to submit jobs, track progress, or read existing subtitles. | [Connect an assistant](../mcp-server.md) |
| **Grok Bot** | Have the Bot deploy the workbench on its cloud computer. Send English video links in the same chat and receive bilingual MP4 and SRT attachments. | [Set up and use Grok Bot](../GROK_BOT.md) |

## Capabilities

- **Whisper model store** lets you download official models, import Hugging Face models, and choose a model per job.
- **Local translation** runs offline on CPU for English to Simplified Chinese without an API key.
- **Custom services** support HTTP transcription and OpenAI-compatible or Anthropic-compatible translation.
- **Subtitle editing** lets you submit your own cues via API, compare both languages, adjust timing, and save versions.
- **Exports** include SRT, WebVTT, ASS, and MP4 with selectable or burned-in subtitles.
- **Dubbing** pairs Kokoro speech in English or Chinese with optional Demucs vocal separation.
- **[Downloads and networking](../local-quick-start.md#下载与网络)** let you manage sessions, test proxies, and resume failed downloads on the web or macOS. `uv sync` installs HTTPX and httpx-socks.
- **Job management** supports parallel processing, per-stage plugins, and Google Drive sync.

## Comparison

| Workflow | TranslatedSubs | VideoLingo | VideoCaptioner | OpenCreator (ex-KrillinAI) |
| --- | --- | --- | --- | --- |
| How it runs | Self-hosted web workbench, native Apple Silicon Mac preview, REST API and MCP. A CLI for individual pipeline steps is in development for v2 | Streamlit web UI and Python pipeline | Cross-platform PyQt desktop app | Self-hosted web service or desktop app with a Go backend |
| Offline translation without an API key | Built-in offline English-to-Chinese CPU engine. Also supports OpenAI- and Anthropic-compatible APIs | Primarily cloud LLM APIs or self-hosted models via services such as Ollama | Key-free online translation or a custom LLM API | Primarily OpenAI-compatible APIs or local LLM endpoints |
| On-screen text | v2.0 work covers subtitles, on-screen text and cards (#609 / #610) | Focuses on translating dialogue and dubbing | Focuses on speech recognition, line breaks, translation and subtitle rendering | Focuses on multilingual subtitles, dubbing and landscape or portrait video |
| Review before burn-in | Review both languages line by line on the web or Mac, keep revisions and render again | Automated pipeline with manual adjustments between stages | Built-in timeline and bilingual editor for review before rendering | Automated jobs with subtitle export for external editing |
| AI agents and Skills | Native MCP server and Grok Bot workflow. Open-source Skills planned for Codex, Claude Code and Grok Bot in v2 | Native MCP and Agent Skills are outside its stated focus | Primarily a desktop GUI | Primarily web, desktop and API jobs |

This comparison summarizes each project’s public documentation and stated focus. It makes no claims about relative speed or accuracy.

## Quick start

Choose either Linux or macOS below, then go to step 3.

### 1) One-command Linux install (recommended)

```sh
curl -fsSL https://github.com/S-zhi/TranslatedSubs/releases/latest/download/install.sh | sudo bash
```

[Linux installation guide](../quick-start-linux.md)

### 2) Native macOS app for Apple Silicon (DMG)

Download `TranslateSub-macos-arm64.dmg` and `TranslateSub-macos-arm64.dmg.sha256` from the [latest release](https://github.com/S-zhi/TranslatedSubs/releases/latest). Follow the [installation guide](../macos-desktop-install.md) to verify the checksum. The community preview is ad-hoc signed and hasn’t been notarized by Apple. It bundles Python, FFmpeg and SQLite. Local English-to-Chinese translation needs no Redis or API key.

### 3) Make your first bilingual video in three steps

1. Open the [workbench](http://127.0.0.1:8000/). In Model Settings, download **Whisper Tiny** and select it as the active model.
2. Under Settings → Translation Engine, download and convert the local CPU English-to-Chinese model. Once ready, enable it and save.
3. Upload the [sample clip](../../site/public/media/learn/flower.mp4), choose English → Simplified Chinese and bilingual subtitles, then start processing. Preview the result and export the MP4 and SRT.

### Run from source with uv

On macOS or Linux, install Git, Python 3.10–3.12, uv, FFmpeg with FFprobe and libass, and start Redis. For Windows, see the [PowerShell instructions](../zh/README.md#windows-构建).

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp -n config.example.json config.local.json
uv run --locked --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

### Docker

Configure Redis and the data directory using the [Docker Compose guide](../zh/README.md#docker-快速启动).

```sh
docker compose up -d --build
```

> The self-hosted workbench does not check API tokens. Keep it on localhost or [restrict remote access](../zh/README.md#rest-api) with an authenticated reverse proxy or private network.

## Demo

<table>
  <tr>
    <th width="50%">Workbench views (click to enlarge)</th>
    <th width="50%">10 bilingual videos (click to enlarge)</th>
  </tr>
  <tr>
    <td width="50%"><a href="../assets/workbench-grid.png"><img src="../assets/workbench-grid.png" width="460" alt="Four workbench views showing job setup, video preview, bilingual editing, and Whisper model settings" /></a></td>
    <td width="50%"><a href="../assets/subtitle-grid.webp"><img src="../assets/subtitle-grid.webp" width="460" alt="16 frames from 10 videos with Chinese and English subtitles, including space station footage, speeches, and news briefings" /></a></td>
  </tr>
</table>

In this [12.5-second clip](../../site/public/media/learn/flower.mp4), Whisper heard "red bird" where the narrator said "red bud". Compare the [machine draft](../../site/public/media/learn/flower-draft.srt) with the [corrected SRT](../../site/public/media/learn/flower-translated.srt) or watch the [finished video](../../site/public/media/learn/flower-final.mp4).

<details>
<summary>View the model store, translation settings, and subtitle editor</summary>

| [Whisper model store](../transcriber-service.md#configuration) | [Local English to Chinese translation](../local-translation.md) |
| --- | --- |
| [![Whisper Tiny ready for selection in the model store](../../site/public/media/learn/tiny.webp)](../../site/public/media/learn/tiny.webp) | [![The local translation model and its offline check](../../site/public/media/learn/engine.webp)](../../site/public/media/learn/engine.webp) |

Select Whisper Tiny in [model settings](http://127.0.0.1:8000/model-settings?kind=whisper) and use the [local translation model](../local-translation.md) for the clip. Loop the first line, correct both languages, and render again without repeating transcription or translation.

![Correcting bird to bud in the bilingual subtitle editor](../../site/public/media/learn/editor.webp)

You can also [submit timed cues via the API](../zh/README.md#提交自己的字幕) or connect an [HTTP transcription service](../transcriber-service.md#configuration) that returns SRT or timestamped text.

</details>

### Export options

| Format | Samples |
| --- | --- |
| SRT | [Original](../../site/public/media/learn/flower-original.srt) · [Translation only](../../site/public/media/learn/flower-zh.srt) · [Bilingual](../../site/public/media/learn/flower-translated.srt) |
| WebVTT | [Original](../../site/public/media/learn/flower-original.vtt) · [Bilingual](../../site/public/media/learn/flower-translated.vtt) |
| ASS via API | [Styled bilingual subtitles](../../site/public/media/learn/flower-translated.ass) |
| MP4 | [Selectable subtitles](../../site/public/media/learn/flower-soft.mp4) · [Cinema](../../site/public/media/learn/flower-final.mp4) · [Dark background](../../site/public/media/learn/flower-dark.mp4) · [Large mobile text](../../site/public/media/learn/flower-large.mp4) |

## Product video

https://github.com/user-attachments/assets/82191676-d7cf-45a3-b30a-22bf60ba1179

## Roadmap

### v2.0 full-frame translation and open-source Skills

The goal is to let agents translate dialogue alongside on-screen text and cards. None of the following work has merged into `main`.

| Project | Tracker | Status |
| --- | --- | --- |
| `subtrans-media` CLI for individual media operations (fetch / transcribe / vision / render) | [#609](https://github.com/S-zhi/TranslatedSubs/issues/609) · [PR #611](https://github.com/S-zhi/TranslatedSubs/pull/611) | In development (PR under review) |
| `full-frame-translate` Skill for translating subtitles and on-screen elements, with standalone static HTML and MP4 output | [#610](https://github.com/S-zhi/TranslatedSubs/issues/610) | In development / Preview |
| `demo-to-playbook` Skill for turning technical demos or bug recordings into step-by-step guides | [#612](https://github.com/S-zhi/TranslatedSubs/issues/612) | Planned |
| `video-knowledge-pack` Skill for organizing long videos into structured knowledge packs | [#613](https://github.com/S-zhi/TranslatedSubs/issues/613) | Planned |
| Video link parsing on public GitHub pages (README, issue, PR or release) | [#598](https://github.com/S-zhi/TranslatedSubs/issues/598) | Planned / Roadmap (#598) |

## Build

- **Source setup** · [macOS](../zh/README.md#macos-构建) · [Windows](../zh/README.md#windows-构建) · [Linux](../zh/README.md#linux)
- **Product site** · Run `npm ci --prefix site` and `npm --prefix site run build:no-trial`. See the [site guide](../../site/README.md).

## Contribute

1. [Open an issue](https://github.com/S-zhi/TranslatedSubs/issues) with reproduction steps or a proposal.
2. Fork the repository and branch from `main`. Run relevant tests, such as `uv run pytest -q tests/test_config.py` for the backend or `npm --prefix web test` for the frontend.
3. Follow the [contributing guide](../../.github/CONTRIBUTING.md) and open a PR against `main` with a summary and test results. [Report security issues privately](../../.github/SECURITY.md).

[Chinese documentation](../README.md) · [API reference](../zh/README.md#rest-api) · [FAQ](../zh/README.md#常见问题) · [MIT license](../../LICENSE)

Only process and distribute media you have permission to use.
