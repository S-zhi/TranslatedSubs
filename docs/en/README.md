[简体中文](../../README.md) | English | [हिन्दी](../hi/README.md) | [Español](../es/README.md) | [Français](../fr/README.md) | [Português](../pt/README.md) | [Русский](../ru/README.md)

<div align="center">
  <img src="../assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>Turn a video link or local file into bilingual subtitles.</strong></p>
  <p>Review subtitles line by line or ask an AI assistant to deliver a subtitled video and an SRT file.</p>
  <p><a href="#ways-to-use-translatedsubs">Ways to use</a> · <a href="#capabilities">Capabilities</a> · <a href="#demo">Demo</a> · <a href="#product-video">Product video</a> · <a href="#quick-start">Quick start</a></p>
</div>

## Ways to use TranslatedSubs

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
- **Job management** supports parallel processing, per-stage plugins, and Google Drive sync.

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

[![Watch the TranslatedSubs product video](../assets/translatedsubs-promo.webp)](../assets/translatedsubs-promo.mp4?raw=true)

[▶ Watch the 40-second video](../assets/translatedsubs-promo.mp4?raw=true) · MP4 · 720p

## Quick start

On macOS or Linux, install Git, Python 3.10–3.12, uv, FFmpeg with FFprobe and libass, and start Redis. For Windows, see the [PowerShell instructions](../zh/README.md#windows-构建).

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp -n config.example.json config.local.json
uv run --locked --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

Open the [workbench](http://127.0.0.1:8000/), download and select Whisper Tiny, then enable the [local translation model](../local-translation.md). Upload the [sample clip](../../site/public/media/learn/flower.mp4), select English to Simplified Chinese and bilingual subtitles, then start the job.

The self-hosted workbench no longer checks API tokens. Keep it on localhost or restrict remote access with an authenticated reverse proxy or private network.

## Build

- [Source setup](../zh/README.md#源码运行准备) · [Docker Compose](../zh/README.md#docker-快速启动) · [macOS installation and development](../macos-desktop-install.md) · [Product site](../../site/README.md)

The macOS community preview uses an ad-hoc signature and has no Apple notarization. Verify the DMG against the SHA-256 file from the same release. Older releases may only include the Linux installer.

## Contribute

[Report an issue](https://github.com/S-zhi/TranslatedSubs/issues) or fork the repository and branch from `main`. Run the relevant tests and open a pull request against `main` with a summary and test results.

[Contributing guide](../../.github/CONTRIBUTING.md) · [Security policy](../../.github/SECURITY.md) · [MIT license](../../LICENSE)
