简体中文 | [English](./docs/en/README.md) | [हिन्दी](./docs/hi/README.md) | [Español](./docs/es/README.md) | [Français](./docs/fr/README.md) | [Português](./docs/pt/README.md) | [Русский](./docs/ru/README.md)

<div align="center">
  <img src="./docs/assets/eye-subtitles-logo.svg" width="88" alt="TranslatedSubs 标志" />
  <h1>TranslatedSubs</h1>
  <p><strong>粘贴视频链接或上传文件，制作双语字幕。</strong></p>
  <p>在本机转写、翻译、逐句校对，导出字幕文件或带字幕的视频。</p>
  <p><a href="#使用入口">使用入口</a> · <a href="#能力概览">能力概览</a> · <a href="#效果展示">效果展示</a> · <a href="#宣传视频">宣传视频</a> · <a href="#快速开始">快速开始</a> · <a href="#构建">构建</a> · <a href="#参与贡献">参与贡献</a></p>
</div>

## 使用入口

独立[媒体 CLI](./docs/media-cli.md) 可在 Linux 或 macOS 使用 Python 3.10–3.12 与 FFmpeg/FFprobe 运行，无需 Redis 或 Web 服务。执行 `uv run python -m src.media_cli --help` 检查入口。转写需本地 Whisper 模型，OCR 可选 `ocr-rapid` 或 `ocr-macos`，视频叠字可选 `media-render` 和目标语言字体。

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

## 快速开始

在 macOS 或 Linux 上准备好 Git、Python 3.10–3.12、uv、FFmpeg（含 FFprobe 和 libass），并启动 Redis。[Windows 用户请看 PowerShell 步骤](./docs/zh/README.md#windows-构建)。

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
cp -n config.example.json config.local.json
uv run --locked --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

1. 打开[工作台](http://127.0.0.1:8000/)，在「模型设置」下载 **Whisper Tiny** 并设为当前模型。
2. 在「设置 → 翻译引擎」找到「本地 CPU 英译中」，点击「下载并转换」，就绪后启用并保存。
3. 上传[样片](./site/public/media/learn/flower.mp4)，选择「英语 → 简体中文」和「双语」，点击「开始处理」。完成后即可预览并下载 MP4 和 SRT。

自托管工作台不再校验 API 令牌。请仅在本机使用，远程访问时[配置访问控制](./docs/zh/README.md#rest-api)。

## 构建

- **源码运行**　[macOS](./docs/zh/README.md#macos-构建) · [Windows](./docs/zh/README.md#windows-构建) · [Linux](./docs/zh/README.md#linux)
- **Docker**　按[容器配置说明](./docs/zh/README.md#docker-快速启动)设置 Redis 和数据目录，再运行 `docker compose up -d --build`。
- **macOS 桌面端**　社区预览版使用 ad-hoc 签名，未经 Apple 公证。请按[安装指南](./docs/macos-desktop-install.md)核对 DMG 的 SHA-256。早期版本可能仅提供 Linux 安装脚本。
- **产品展示页**　运行 `npm ci --prefix site` 和 `npm --prefix site run build:no-trial`，详见[展示页说明](./site/README.md)。

## 参与贡献

1. 在 [Issues](https://github.com/S-zhi/TranslatedSubs/issues) 描述问题、复现步骤或改进建议。
2. Fork 仓库，从 `main` 新建分支。修改后运行相关测试，例如后端用 `uv run pytest -q tests/test_config.py`，前端用 `npm --prefix web test`。
3. 按[贡献指南](./.github/CONTRIBUTING.md)向 `main` 提交 PR，说明改动和验证结果。安全问题请[私下报告](./.github/SECURITY.md#简体中文)。

[中文文档](./docs/README.md) · [API 参考](./docs/zh/README.md#rest-api) · [常见问题](./docs/zh/README.md#常见问题) · [MIT 许可证](./LICENSE)

请仅处理和分发已获授权的媒体。
