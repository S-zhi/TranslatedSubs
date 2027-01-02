# full-frame-translate

面向新闻、发布会和软件录屏。给支持看图和命令行的 Agent 一段视频，获得双语数据和可离线双击的关键帧页面。[请求示例](examples/requests.md) · [安装矩阵](references/installation.md) · [执行手册](references/workflow.md)

依赖 TranslatedSubs #609（schema 1.0），适用于 Linux、macOS 和 Python 3.10–3.12。先在可信的 TranslatedSubs 源码目录准备环境。基本安装用 uv sync。按需合并以下选项，后续统一用 uv run --no-sync python 保留 extras。

```bash
uv sync --extra ocr-rapid --extra media-render
# macOS 原生 OCR 可改用
uv sync --extra ocr-macos --extra media-render
uv run --no-sync python -m src.media_cli --version
ffprobe -version
ffmpeg -version
ffmpeg -filters
ffmpeg -encoders
```

独立 Python 环境可在项目根目录运行 `python -m pip install '.[ocr-rapid,media-render]'`。复制 Skill 不会安装底座。脚本须使用可从任意目录导入 src.media_cli 的解释器。基础依赖含 faster-whisper、httpx 和 yt-dlp。无需 Web、Redis 或额外默认 API Key。media-contracts 仅供开发期独立 jsonschema 校验。运行离线浏览器测试可在测试环境另装 playwright 并执行 `python -m playwright install chromium`。

- 有音轨需本地 faster-whisper 模型（权重、配置、tokenizer）。用小视频实际试转写，检查 original.srt 和 transcript.json。导入成功只表示依赖存在。
- OCR 可选。用 `python -c 'from rapidocr_onnxruntime import RapidOCR; RapidOCR()'` 或 `python -c 'import Vision, Quartz'` 验证。frames_only 仍须看完整图。必须识别时加 --require-ocr。
- 视频导出检查 Pillow、libx264、aac、overlay、trim、atrim。用 fc-match 检查目标文字字体并目视验证字形。HTML 默认用浏览器字体。缺字时按 #609 手册统一指定预览和导出字体并重新确认。
- CLI 的 --offline 仅约束该命令。云端 Agent 和外部接口可能联网。要求全程离线时仅用本地媒体、本地模型和本地视觉 Agent，否则停止。
- 锁冲突等待现有任务结束，输入过期重跑必要阶段。缺少看图能力时切换可看图的 Agent 或参见[接口说明](references/providers.md)。大页面警告时保留全部帧并说明内存风险。
