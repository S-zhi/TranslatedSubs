简体中文 | [English](./docs/en/README.md) | [हिन्दी](./docs/hi/README.md) | [Español](./docs/es/README.md) | [Français](./docs/fr/README.md) | [Português](./docs/pt/README.md) | [Русский](./docs/ru/README.md)

<div align="center">
  <img src="./docs/assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs 标志" />
  <h1>TranslatedSubs</h1>
  <p><strong>不止字幕。把视频里听到的和看到的都翻译出来。</strong></p>
  <p>开源自托管双语字幕工作台（Web 工作台 · macOS 原生应用 · MCP · Grok Bot）现已稳定可用；v2.0 全画面多元素翻译与开源 Agent Skills 正在演进中。</p>
  <p>
    <a href="https://github.com/S-zhi/TranslatedSubs/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/S-zhi/TranslatedSubs" /></a>
    <a href="./LICENSE"><img alt="MIT License" src="https://img.shields.io/github/license/S-zhi/TranslatedSubs" /></a>
    <a href="https://github.com/S-zhi/TranslatedSubs/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/S-zhi/TranslatedSubs?style=flat" /></a>
    <img alt="Python 3.10–3.12" src="https://img.shields.io/badge/Python-3.10--3.12-3776AB?logo=python&logoColor=white" />
    <a href="./docs/zh/README.md#mcp-server"><img alt="MCP Ready" src="https://img.shields.io/badge/MCP-Ready-0F766E" /></a>
  </p>
  <p><a href="#使用入口">使用入口</a> · <a href="#能力概览">能力概览</a> · <a href="#方案对比">方案对比</a> · <a href="#快速开始">快速开始</a> · <a href="#效果展示">效果展示</a> · <a href="#宣传视频">宣传视频</a> · <a href="#路线图">路线图</a> · <a href="#构建">构建</a> · <a href="#参与贡献">参与贡献</a></p>
</div>

## 架构流程图

```mermaid
flowchart LR
  A["视频输入<br/>YouTube / X / 本地文件<br/>GitHub 录屏（规划中 #598）"]
  B["音频转写与画面识别<br/>Whisper 模型商店<br/>+ Vision OCR（v2 开发中）"]
  C["双语翻译与人工校对<br/>本地 CPU 离线 / OpenAI / Anthropic<br/>逐句校对与时间轴微调"]
  D["多形态交付物<br/>Web 工作台 · macOS 原生 · MCP<br/>v2 离线 HTML & 硬字幕 MP4"]
  A --> B --> C --> D
```

## 使用入口

| 使用方式 | 可以做什么 | 从哪里开始 |
| --- | --- | --- |
| **Web 工作台** | 在浏览器里预览视频、逐句校对字幕，导出成片和 SRT。 | [部署工作台](#快速开始)后[打开网页](http://127.0.0.1:8000/) |
| **macOS 桌面端** | 在 Apple Silicon Mac 上用原生应用制作字幕，模型和任务保存在本机。 | [查看 Release 附件](https://github.com/S-zhi/TranslatedSubs/releases/latest) · [安装与校验](./docs/macos-desktop-install.md) |
| **MCP 调用** | 让 Codex、Claude Desktop 等助手提交任务、跟踪进度，或读取已有字幕。 | [连接 AI 助手](./docs/zh/README.md#mcp-server) |
| **Grok Bot** | 让 Bot 在云电脑上部署工作台。之后在同一对话发英文视频链接，收取双语 MP4 和 SRT 附件。 | [首次部署与日常调用](./docs/zh/README.md#grok-bot-特供版) |

## 能力概览

- **Whisper 模型商店**　下载官方模型或导入 Hugging Face 模型，按任务切换。
- **本地翻译**　用 CPU 离线英译中，无需 API Key。
- **兼容协议**　接入 [HTTP 转写服务](./docs/zh/README.md#工作台页面与独立转写服务)，以及兼容 OpenAI 或 Anthropic 的翻译接口。
- **字幕校对**　通过 [API 提交自己的字幕](./docs/zh/README.md#提交自己的字幕)，双语对照、调整时间轴、保存版本。
- **多格式导出**　导出 SRT、WebVTT、ASS 或软硬字幕 MP4，改稿后可直接重新封装。
- **配音与人声分离**　用 Kokoro 生成中英文配音，用 Demucs 分离人声和背景音。
- **[下载与网络](./docs/local-quick-start.md#下载与网络)**　在 Web 或 macOS 管理登录态、测试代理、续传失败的下载。基础依赖包含 HTTPX 和 httpx-socks，使用 `uv sync` 安装。
- **任务管理**　并行处理视频，按阶段配置插件，同步文件到 Google Drive。

## 方案对比

| 维度 | TranslatedSubs | VideoLingo | VideoCaptioner | OpenCreator (ex-KrillinAI) |
| --- | --- | --- | --- | --- |
| 运行形态 | 自托管 Web 工作台、macOS Apple Silicon 原生预览版、REST API / MCP。v2 原子 CLI 开发中 | Streamlit Web UI + Python 流水线 | 跨平台桌面客户端（PyQt） | 自托管 Web 服务 / 桌面端（Go 后端） |
| 离线本地翻译（无需 API Key） | 内置本地 CPU 英译中离线引擎，也支持 OpenAI / Anthropic 兼容接口 | 以云端 LLM API 或自建本地 LLM 服务（如 Ollama）为主 | 支持免 Key 在线翻译或接入自定义 LLM API | 以接入 OpenAI 兼容或本地 LLM 接口为主 |
| 画面文字与全画面翻译路线 | v2.0 正在推进字幕与画面文字、卡片的联合翻译（#609 / #610） | 聚焦音轨字幕翻译与配音流水线 | 聚焦音轨字幕识别、断句优化与翻译压制 | 聚焦多语言字幕翻译、配音与横竖屏成片 |
| 先核对再烧录 | 浏览器与 macOS 端均可逐句校对双语字幕，改稿后直接重封并保留版本 | 支持全自动流水线，也可在步骤间手动调整 | 内置字幕时间轴与双语编辑，确认后再压制 | 支持任务化自动生成与字幕文件导出编辑 |
| AI Agent / Skill 接入 | 原生 MCP Server + Grok Bot 工作流，v2 规划开源 Agent Skills（Codex / Claude Code / Grok Bot） | 无原生 MCP / Agent Skill 协议定位 | 以本地桌面 GUI 操作为主 | 以 Web / 桌面端与 API 任务调用为主 |

对比基于各项目公开文档与仓库定位整理，不涉及未实测的速度或准确率评判。

## 快速开始

Linux 和 macOS 用户任选一种安装方式，然后跳到第 3 步。

### 1) Linux 一键安装（推荐）

```sh
curl -fsSL https://github.com/S-zhi/TranslatedSubs/releases/latest/download/install.sh | sudo bash
```

[Linux 安装指南](./docs/quick-start-linux.md)

### 2) macOS Apple Silicon 原生应用（DMG）

从 [Latest Release](https://github.com/S-zhi/TranslatedSubs/releases/latest) 下载 `TranslateSub-macos-arm64.dmg` 和 `TranslateSub-macos-arm64.dmg.sha256`，按[安装指南](./docs/macos-desktop-install.md)校验。社区预览版使用 ad-hoc 签名，未经 Apple 公证。应用内置 Python、FFmpeg 和 SQLite，本地英译中无需 Redis 或 API Key。

### 3) 打开工作台完成首条双语视频（3 步）

1. 打开[工作台](http://127.0.0.1:8000/)，在「模型设置」下载 **Whisper Tiny** 并设为当前模型。
2. 在「设置 → 翻译引擎」找到「本地 CPU 英译中」，点击「下载并转换」，就绪后启用并保存。
3. 上传[样片](./site/public/media/learn/flower.mp4)，选择「英语 → 简体中文」和「双语」，点击「开始处理」。完成后即可预览并下载 MP4 和 SRT。

### 源码运行（uv）
在 macOS 或 Linux 上准备好 Git、Python 3.10–3.12、uv、FFmpeg（含 FFprobe 和 libass），并启动 Redis。[Windows 用户请看 PowerShell 步骤](./docs/zh/README.md#windows-构建)。

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp -n config.example.json config.local.json
uv run --locked --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

### Docker

按[容器配置说明](./docs/zh/README.md#docker-快速启动)设置 Redis 和数据目录。

```sh
docker compose up -d --build
```

> 自托管工作台不再校验 API 令牌。请仅在本机使用，远程访问时[配置访问控制](./docs/zh/README.md#rest-api)。

## 效果展示

<table>
  <tr>
    <th width="50%">工作台界面（点击放大）</th>
    <th width="50%">10 条双语成片（点击放大）</th>
  </tr>
  <tr>
    <td width="50%"><a href="./docs/assets/workbench-grid.png"><img src="./docs/assets/workbench-grid.png" width="460" alt="快速开始、视频预览、双语字幕编辑和 Whisper 模型设置四宫格" /></a></td>
    <td width="50%"><a href="./docs/assets/subtitle-grid.webp"><img src="./docs/assets/subtitle-grid.webp" width="460" alt="10 条视频的 16 个中英双语字幕画面，涵盖空间站、历史演讲和新闻发布会" /></a></td>
  </tr>
</table>

这段 [12.5 秒的样片](./site/public/media/learn/flower.mp4)里，Whisper 把“red bud”（红色花苞）听成了“red bird”（小红鸟）。对照[机器初稿](./site/public/media/learn/flower-draft.srt)和[校对后的 SRT](./site/public/media/learn/flower-translated.srt)，或直接看[双语成片](./site/public/media/learn/flower-final.mp4)。

<details>
<summary>查看模型商店、翻译设置和字幕编辑器</summary>

| [Whisper 模型商店](./docs/zh/README.md#从视频到字幕) | [本地 CPU 英译中](./docs/local-translation.md) |
| --- | --- |
| [![Whisper Tiny 已就绪，可设为当前模型](./site/public/media/learn/tiny.webp)](./site/public/media/learn/tiny.webp) | [![本地英译中模型的下载、转换和离线检测](./site/public/media/learn/engine.webp)](./site/public/media/learn/engine.webp) |

在[模型设置](http://127.0.0.1:8000/model-settings?kind=whisper)选择 Whisper Tiny，配合[本地英译中模型](./docs/local-translation.md)处理样片。用单句循环核对第一句，修正原文和译文后重新封装。

![字幕编辑器中对照画面把 bird 改为 bud](./site/public/media/learn/editor.webp)

</details>

### 字幕与视频导出

| 格式 | 样例 |
| --- | --- |
| SRT | [原文](./site/public/media/learn/flower-original.srt) · [仅译文](./site/public/media/learn/flower-zh.srt) · [双语](./site/public/media/learn/flower-translated.srt) |
| WebVTT | [原文](./site/public/media/learn/flower-original.vtt) · [双语](./site/public/media/learn/flower-translated.vtt) |
| ASS（通过 API 导出） | [双语样式字幕](./site/public/media/learn/flower-translated.ass) |
| MP4 | [可开关软字幕](./site/public/media/learn/flower-soft.mp4) · [经典影院双语](./site/public/media/learn/flower-final.mp4) · [黑底沉浸框](./site/public/media/learn/flower-dark.mp4) · [移动端大字](./site/public/media/learn/flower-large.mp4) |

## 宣传视频

https://github.com/user-attachments/assets/82191676-d7cf-45a3-b30a-22bf60ba1179

## 路线图

### v2.0 全画面翻译与开源 Skills

目标是让 Agent 在翻译对白的同时处理画面中的文字和卡片。以下工作尚未合入 `main`。

| 项目 | 跟踪 | 状态 |
| --- | --- | --- |
| `subtrans-media` 原子媒体 CLI（fetch / transcribe / vision / render） | [#609](https://github.com/S-zhi/TranslatedSubs/issues/609) · [PR #611](https://github.com/S-zhi/TranslatedSubs/pull/611) | 开发中（PR 审查中） |
| `full-frame-translate` 全画面多元素翻译 Skill（单文件静态 HTML + MP4 交付） | [#610](https://github.com/S-zhi/TranslatedSubs/issues/610) | 开发中 / Preview |
| `demo-to-playbook` 技术演示或 Bug 录屏转实操文档 Skill | [#612](https://github.com/S-zhi/TranslatedSubs/issues/612) | 规划中 |
| `video-knowledge-pack` 长视频结构化知识包 Skill | [#613](https://github.com/S-zhi/TranslatedSubs/issues/613) | 规划中 |
| 公开 GitHub 页面视频链接解析（README / Issue / PR / Release） | [#598](https://github.com/S-zhi/TranslatedSubs/issues/598) | 规划中 / 路线图 (#598) |

## 构建

- **源码运行**　[macOS](./docs/zh/README.md#macos-构建) · [Windows](./docs/zh/README.md#windows-构建) · [Linux](./docs/zh/README.md#linux)
- **产品展示页**　运行 `npm ci --prefix site` 和 `npm --prefix site run build:no-trial`，详见[展示页说明](./site/README.md)。

## 参与贡献

1. 在 [Issues](https://github.com/S-zhi/TranslatedSubs/issues) 描述问题、复现步骤或改进建议。
2. Fork 仓库，从 `main` 新建分支。修改后运行相关测试，例如后端用 `uv run pytest -q tests/test_config.py`，前端用 `npm --prefix web test`。
3. 按[贡献指南](./.github/CONTRIBUTING.md)向 `main` 提交 PR，说明改动和验证结果。安全问题请[私下报告](./.github/SECURITY.md#简体中文)。

[中文文档](./docs/README.md) · [API 参考](./docs/zh/README.md#rest-api) · [常见问题](./docs/zh/README.md#常见问题) · [MIT 许可证](./LICENSE)

请仅处理和分发已获授权的媒体。
