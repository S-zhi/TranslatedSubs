[English](../../README.md) | 简体中文 | [हिन्दी](../hi/README.md) | [Español](../es/README.md) | [Français](../fr/README.md) | [Português](../pt/README.md) | [Русский](../ru/README.md)

<div align="center">
  <img src="../assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs Logo" />
  <h1>TranslatedSubs</h1>
  <p><strong>AI 原生的视频语言理解工作台</strong></p>
  <p>贴一个视频链接，或拖入本地视频 —— 自动转写、翻译、生成双语字幕，还能配音、校对、重新压制。<br/>本地模型零 API 成本，也能接入你选择的大模型；支持 MCP，让 AI Agent 直接调用。</p>
  <p>
    <a href="#我们能给哪些人提供服务">适用人群</a> ·
    <a href="#怎么用">怎么用</a> ·
    <a href="#核心功能">核心功能</a> ·
    <a href="#语言与理解能力一览">能力一览</a> ·
    <a href="#文档">文档</a>
  </p>
</div>

![双语字幕成品：英文演讲 + 简体中文字幕](../../site/public/media/subtitle-result.webp)

---

## 我们能给哪些人提供服务

| 你是谁 | TranslatedSubs 能帮你做什么 |
| --- | --- |
| 🎓 **外语学习者 / 技术研究者** | 把外语技术演讲、公开课变成中英双语硬字幕视频，边看边对照原文。转写和英译中都可以在本机完成，**不需要 API Key，零 API 成本**，模型就绪后可离线使用。 |
| 🎬 **视频创作者 / 出海与二创团队** | 接入大模型翻译，把视频翻成 **38 种目标语言**之一；硬字幕可选 **3 套双语样式**；在网页编辑器里边看边改，一键重新烧录；还能生成**中文或英文配音**版本。 |
| 🤖 **AI Agent 开发者 / 自动化玩家** | 通过 **MCP 的 9 个工具**让 Claude Desktop、Codex 等直接提交视频、跟踪进度、分页读取字幕正文；或用 **签名 Webhook** 提交链接后离开，完成后自动收到回调，再接着做总结、笔记或知识库整理。 |
| 🔒 **注重隐私与成本的批量处理者** | 本地 Whisper + 本地英译中全程在本机运行；多任务并行、实时查看进度，产物可通过 Google Drive sidecar 同步归档。 |

---

## 怎么用

### 方式一：Web 工作台（给人用，3 步出片）

1. **导入视频**：粘贴视频页面链接（YouTube、Vimeo、TikTok、X 等），或上传本地视频。可以先用“下载测试”检查链接能否获取。
2. **选择语言和引擎**：选源语言、目标语言，以及翻译引擎——本地免费英译中，或你配置好的大模型；再选仅译文或双语、软字幕或硬字幕。
3. **出片与校对**：提交后在队列里查看下载、转写、翻译、封装进度。完成后可预览视频，在网页字幕编辑器里校对、换样式，一键重新烧录，并下载视频和字幕文件。

![Web 工作台：粘贴链接、选择语言、查看处理队列](../../site/public/media/workbench-detail.webp)

### 方式二：给 AI Agent 用（MCP / Webhook）

- **MCP**：把 TranslatedSubs 的 MCP Server（stdio 或 Streamable HTTP）接入 Claude Desktop、Codex 等客户端，然后直接说：“把这个视频翻成中英双语字幕。”Agent 会依次检查环境、预检链接、启动任务、查询进度，并分页读回原文或译文的字幕正文。
- **Webhook（提交即走）**：调用 `POST /api/tasks` 提交视频链接，接口立即返回 `task_id`；任务进入 `SUCCESS` / `FAILED` / `CANCELLED` 时，服务会向回调地址发送带 HMAC-SHA256 签名的通知，无需一直轮询。

详见 [MCP Server](../mcp-server.md)、[MCP Agent 指南](../mcp-agent-guide.md) 和 [自动化版说明](../GROK_BOT.md)。

### 方式三：部署跑起来（最快上手）

<details open>
<summary><strong>Docker（推荐）</strong></summary>

```bash
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp config.example.json config.local.json
```

编辑 `config.local.json`，把 `redis`、`paths`、`http` 改为：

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

打开 <http://localhost:8000/>。镜像只含基础依赖；在容器中使用本地翻译、Hugging Face 模型、Kokoro 或 Demucs，需要自行加入对应依赖后重新构建。

</details>

<a id="从源码构建"></a>

<details>
<summary><strong>从源码运行（macOS / Windows / Linux）</strong></summary>

需要 Python 3.10–3.12、`uv`、Git、FFmpeg/FFprobe（硬字幕需要 libass 的 `subtitles` 滤镜）和 Redis。

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
uv sync
cp config.example.json config.local.json
uv run python -m src.cli
```

打开 <http://127.0.0.1:8000/>。macOS 与 Windows 的完整步骤见[中文版安装说明](#从源码构建)，Linux 服务器部署见 [Linux 部署](../quick-start-linux.md)。

</details>

<details>
<summary><strong>可选功能依赖</strong></summary>

- 本地英译中：`uv sync --extra local-translation`，然后在“设置 → 翻译引擎”下载并转换模型。
- Hugging Face Whisper 模型：`uv sync --extra hf-models`。
- Kokoro 配音：`uv sync --extra tts`，另需系统包 `espeak-ng`。
- Demucs 人声分离：需单独安装。
- 多个可选依赖请写在同一条命令中，例如 `uv sync --extra local-translation --extra tts`。

</details>

首次使用字幕任务前，请在“设置 → 本地模型”下载所选 Whisper 模型。

---

## 核心功能

- **听得懂**：本地 faster-whisper 转写，官方模型从 Tiny 到 Large-v3-turbo 任选，也可导入自己的 Hugging Face Whisper 模型；源语言支持自动检测。可选先用 Demucs 分离人声再识别。
- **翻得准、选得自由**：默认本地 CPU 英译中，不需要 API Key，数据不出本机；也可以接入 DeepSeek、OpenAI 兼容接口或 Anthropic 兼容接口的大模型，覆盖 38 种目标语言。大模型按“专业字幕译者”的要求逐批翻译，保持逐行对应、表达简洁自然。
- **看得舒服**：仅译文或双语字幕，软字幕或硬字幕；硬字幕支持 3 套 ASS 样式预设（经典影院双语 / 黑底沉浸框 / 移动端大字），按分辨率自适应字号。字幕可导出 SRT、WebVTT 或 ASS。
- **说得出**：可选 Kokoro 本地配音（中文、英文），按字幕时间轴逐句对齐；配合 Demucs 可保留、压低或替换原人声。
- **改得动**：内置字幕编辑器，带音画联动校对播放器、查找替换、字幕版本切换；改完一键重新烧录。
- **批量与同步**：多任务并行处理，SSE 实时推送进度；资源看板可查看产物占用并安全清理；Google Drive sidecar 可上传、下载和管理任务文件。

---

## 语言与理解能力一览

| 能力 | 支持范围 | 说明 |
| --- | --- | --- |
| **语音转写（ASR）** | 本地 faster-whisper：Tiny / Base / Small / Medium / Large-v1 / v2 / v3 / Large-v3-turbo（含 .en 英文专用版）；可导入本地 Hugging Face Whisper 模型目录（.bin / .safetensors） | 源语言可选自动检测，或英语、中文、印地语、西班牙语、阿拉伯语、法语、葡萄牙语、俄语、德语、韩语、日语；支持词级时间戳；可选用 CUDA / Apple MPS 加速 |
| **远程转写** | 兼容 HTTP 转写服务 | 仓库附带独立的 Whisper HTTP 服务（`module/abstract-subtitle`），可加载自定义微调后的 `.pt` 权重 |
| **人声分离** | Demucs（`htdemucs` / `mdx_q`） | 识别前先提取人声；配音时用于处理原人声 |
| **本地翻译** | `Helsinki-NLP/opus-mt-en-zh`，CTranslate2 INT8，CPU 运行 | 仅英语 → 简体中文；无需 API Key，模型就绪后可离线使用 |
| **大模型翻译** | DeepSeek、OpenAI 兼容接口、Anthropic 兼容接口、自定义服务 | 38 种目标语言，包括简体/繁体中文、英语、日语、韩语、西班牙语、法语、德语、俄语、阿拉伯语、印地语等 |
| **字幕形态** | 仅译文 / 双语；软字幕 / 硬字幕 | 3 套 ASS 双语样式预设；导出 SRT / WebVTT / ASS |
| **字幕校对** | Web 字幕编辑器 | 音画联动播放、单句循环、查找替换、版本切换、双语一次保存、重新烧录时可选模式与样式 |
| **语音配音（TTS）** | Kokoro 本地 CPU，中文与英文 | 中文音色 `zf_001`、`zm_010`，英文音色 `af_maple`、`af_sol`；原人声可选保留 / 压低 / 替换 |
| **Agent 接入** | MCP（stdio / Streamable HTTP）、REST API、签名 Webhook | 9 个 MCP 工具：`check_subtitle_setup`、`probe_video`、`start_subtitle_pipeline`、`get_task_status`、`get_task_subtitles`、`get_task_artifacts`、`list_tasks`、`cancel_task`、`retry_task` |
| **扩展与部署** | 插件实例、yt-dlp / cobalt 下载、Google Drive sidecar、Docker | 7 个处理阶段可保存为可复用插件实例；硬字幕烧录可用 NVIDIA NVENC 或 Apple VideoToolbox 加速；界面支持 8 种语言 |

> 机器生成的字幕建议人工核对后再发布。

<!--
建议补充的宣传素材（目前仓库中没有）：
1. 约 10 秒前后对比 GIF：原片 → 双语硬字幕 → 校对后重新烧录。
2. 字幕编辑器截图：音画联动校对 + 查找替换 + 样式预设切换。
3. Agent 演示：在 Claude Desktop / Codex 中用一句话发起视频翻译，并读取字幕正文。
4. 配音演示：同一片段的原声 / 中文配音对比短片。
-->

---

## 当前状态与路线

<details>
<summary><strong>平台与开发状态</strong></summary>

- **Web 工作台**：可从源码在 macOS、Windows、Linux 运行，也可用 Docker 部署。
- **macOS 桌面版（Apple Silicon）**：开发中，目前没有已签名、公证的正式安装包。首版目标是安装后免配置 Python、Redis、FFmpeg，用本地转写和英译中生成中英双语硬字幕。性能、最低系统版本与签名公证尚未完成验收。详见[桌面安装与开发指南](../macos-desktop-install.md)和[发行检查表](../macos-desktop-release.md)。
- **插件系统**：目前管理的是内置实现的实例，尚不支持第三方插件安装、自动发现、沙箱或热加载。
- **旧 README 标语中提到的“板书 / 画面文字识别”**：当前代码中没有对应实现，本稿未将其列为已交付能力。

</details>

---

## 文档

- [文档目录](../README.md)
- [本地快速启动](../local-quick-start.md) · [Linux 部署](../quick-start-linux.md)
- [本地英译中](../local-translation.md) · [配音指南](../tts.md) · [转写服务协议](../transcriber-service.md)
- [MCP Server](../mcp-server.md) · [MCP Agent 指南](../mcp-agent-guide.md) · [自动化版说明](../GROK_BOT.md)
- [插件实例](../plugin-instances.md) · [cobalt 下载](../cobalt-download.md) · [Google Drive sidecar](../../drive-service/README.md)

## 开发

后端使用 Python 3.10–3.12、FastAPI、FFmpeg，前端为原生 JavaScript。测试：`uv run pytest -q`；前端测试在 `web/` 下运行 `npm test`。开发规范见 [CONTRIBUTING.md](../../.github/CONTRIBUTING.md)；安全问题请按 [SECURITY.md](../../.github/SECURITY.md) 私下报告。

## 许可证与合规

基于 [MIT License](../../LICENSE) 发布。请仅处理你有权访问、下载、转写、翻译和再发布的内容，并遵守来源网站条款、版权限制及适用法律。
