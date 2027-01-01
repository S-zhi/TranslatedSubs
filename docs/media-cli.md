# 媒体 CLI 与核对流程

在 Linux、macOS 上使用 Python 3.10–3.12。四个命令共用一个本地目录，每次执行后退出。转写与视觉提取相互独立。翻译、内容核对和用户授权由调用方负责。无需启动工作台、Redis 或 HTTP 服务。

## 安装与验证

基础安装可用 `python -m pip install .`，随后用 `subtrans-media` 调用。源码运行可用以下命令。

```bash
uv sync
uv run python -m src.media_cli --help
uv run python -m src.media_cli --version
ffprobe -version
ffmpeg -version
ffmpeg -filters | grep -E 'scdet|metadata|overlay|trim'
ffmpeg -encoders | grep -E 'libx264|aac'
```

按需选装依赖。使用 uv 时，后续运行用 `uv run --no-sync` 保留已选的 extras。

| 用途 | 安装 | 验证 |
| --- | --- | --- |
| Linux 或 macOS 的 RapidOCR | `uv sync --extra ocr-rapid --extra media-render` | `uv run --no-sync python -c 'from rapidocr_onnxruntime import RapidOCR; RapidOCR()'` |
| macOS 原生 Vision | `uv sync --extra ocr-macos --extra media-render` | `uv run --no-sync python -c 'import Vision, Quartz'` |
| 视频文字图层 | `uv sync --extra media-render` | `uv run --no-sync python -c 'from PIL import ImageFont'` |
| 开发期独立校验 Schema | `uv sync --extra media-contracts` | `uv run --no-sync python -c 'from jsonschema import Draft202012Validator'` |

视频使用 H.264、AAC，叠字用 Pillow。Linux 推荐安装 fontconfig 和 Noto Sans CJK，用 `fc-match "Noto Sans CJK SC"` 检查。也可在预览和导出时均指定同一 `--font-file` 与 `--font-index`，请确认字形覆盖和字体嵌入许可。默认 HTML 采用浏览器字体。未安装 OCR 时 `auto` 输出完整帧、运动信息和 `frames_only` 警告。需要识别时加 `--require-ocr`。手动关闭用 `--ocr none`。

## 本地示例

```bash
subtrans-media fetch ./demo.mp4 -w work --offline --json
subtrans-media transcribe -w work --model ./models/base --language en --offline --json
subtrans-media vision -w work --ocr auto --offline --json
```

模型目录应包含本地权重、配置和 tokenizer。命令不会自动下载模型。没有音轨时可以省略模型。空转写的原因在 `transcript.json`。若引擎给出非正词时长，请检查模型或调整 beam、计算类型后重试。视觉产物保留原图及未经纠正的 OCR 证据，金额、数字、滚动区域和表格缺值须逐项核对。

远程获取使用 `subtrans-media fetch "$URL" -w work --cookies-file "$COOKIE_FILE"`。只接受单媒体，默认匿名，登录挑战后才尝试 Netscape Cookie。凭据应存于工作目录之外。可传 `--cookies-mode off`。远端内容或登录身份变化后用 `--force` 重新下载。离线模式只允许远程缓存命中。

所有命令在子命令后接受 `-w/--workspace`、`--offline`、`--quiet`、`--force`、`--json`。源文件、模型、Cookie 和字体相对当前目录，bundle 和输出相对 workspace。禁止路径穿越和符号链接。请勿在执行期间编辑工作目录。中断后使用相同参数重跑。删除 SRT 或单张图片后可从有效的 JSON 恢复。使用 `--json` 时只从 stdout 读取单个对象，诊断信息在 stderr。详细选项见各子命令的 `--help`。

## 外部发布接口

[五份 Schema](../src/media_cli/schemas/) 使用 Draft 2020-12。用 `src.media_cli.contracts.schema(name)` 加载本地定义，`validate(name, data)` 验证结构和关联，名称为文件名去掉 `.schema.json`。参阅[完整示例](../tests/fixtures/media_cli/render/bundle.example.json)，其中哈希仅为示例，必须换成当前工作目录里的值。

```python
from pathlib import Path
from src.media_cli.workspace import begin_bundle, publish_bundle
from src.media_cli.contracts import read

work = Path("work")
expected = begin_bundle(work)
# 在锁外读取原图、转写和候选，完成核对、翻译并组装新的 dict。
# 此处假设调用方已将结果写入工作目录外的草稿。
draft = read(Path("reviewed-draft.json"))
draft["inputs"] = {
    "transcript_sha256": expected["transcribe"],
    "vision_candidates_sha256": expected["vision"],
}
publish_bundle(work, expected, draft)
```

开始组装前调用 `begin_bundle`，不要在发布时临时重取快照或替换过期内容的输入哈希。它记录目标、源媒体、两份直接输入和已有 bundle 的哈希。发布时在 CLI 共用的 `.state/workspace.lock` 下重新核验，校验通过后原子替换 `bundle.json`。捕获 `src.media_cli.errors.MediaError` 并读取 `.exit_code` 和 `.code`。遇到 3 或 11 时重新读取当前产物并核对。调用方不得写入 manifest 或 review 状态。

使用整数毫秒、左闭右开区间，坐标为旋转校正后完整画面的百分比 `[x,y,w,h]`。同一画面元素须与关联帧双向引用，限制在所属镜头内。原图补录用 `origin=visual`。仅凭单帧无法证明时间范围时设 `placement=panel_only`，保留含观测帧的保守区间，在 `review.notes` 写明元素 ID 与原因。经相邻帧等证据核对后才能改为 `overlay`，并增加一条 `time:<元素ID>:<起点毫秒>-<终点毫秒>:<具体核对依据>`，例如 `time:title:400-900:已核对前后相邻帧及消失点`。缺少对应依据时拒绝发布或渲染。时间说明由调用方负责真实性。人脸与禁盖区域用 `protected_regions` 标注移动范围，核对后设置 `face_checked`、`visual_checked`。

## 预览和导出

```bash
subtrans-media render -w work --offline --json
# 用户核对当前 index.html 并明确要求导出后，才使用本次返回的 confirmation_token
subtrans-media render -w work --format mp4 --confirm "$REVIEW_TOKEN" --offline --json
subtrans-media render -w work --format clip --start 0 --end 12 --confirm "$REVIEW_TOKEN" --offline --json
```

缓存命中也会返回当前摘要和令牌。令牌只标识内容版本，无法证明用户意愿。修改 bundle、模板、预览字体或输入后应重新核对。片段秒数最多三位小数，终点不得超过时长。视频跳过动态区、保护冲突、空间不足和未核对内容。HTML 为离线关键帧查看器，不嵌入源视频。

人工验收时，单独复制 `index.html`，断网后通过 `file://` 打开，确认浏览器无外部请求。切换原图、译文、双语，缩放窗口，检查悬停联动、胶片切换、完整口播、长译文和人脸避让。向测试译文加入 HTML 标记，确认按文本显示。用 ffprobe 检查导出音视频流、片段时长与同步标记。

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功，包括空结果、缓存和允许的降级 |
| 1 / 2 / 3 | 内部错误 / 参数错误 / 输入缺失或过期 |
| 4 / 5 / 6 / 7 | 依赖缺失 / 下载或认证 / 媒体解码 / 推理异常 |
| 8 / 9 / 10 / 11 | 契约失败 / 确认失败 / 渲染失败 / 写入或锁冲突 |
| 130 | 用户中断 |

## 离线回归记录

2027-01-01，Linux x86-64、Intel Xeon、FFmpeg 7.1.6。后端与 Whisper 使用 Python 3.12.16，OCR 实测使用现成的独立基准环境（Python 3.13.5、RapidOCR ONNX Runtime 1.2.3、PP-OCRv3）。项目支持的 Python 范围仍为 3.10–3.12。实测值受机器负载与模型版本影响。

- 新闻样本 `task_6af60680` 为 1280×720、58.987 秒。本地登记约 0.13 秒。Whisper base 使用 CPU、int8、英文、beam 1，约 4.33 秒，得到 148 词、28 段。默认推理曾返回零时长词，命令按契约拒绝并返回 7。
- 自动分析耗时约 63 秒，主进程峰值约 383 MiB，21 个镜头，19 张稳定帧、2 张复查帧。21 次整帧识别返回 490 框，局部复查另返回 54 框，共 390 个候选，其中 348 个带核对标记。运动网格拆分后包含 40 条滚动带、31 条计数候选和 2368 个局部动画矩形，可能包含同一对象的多个分片和误判。
- 八个参考场景对应 2.167、4.000、19.167、27.167、31.000、33.500、51.833、58.500 秒。开场三框合一，抗议牌分别成组，原始误读 `NOT NERE` 仍需核对。末帧两栏各 9 行，末四个概率依次为 1%、8%、83%、13%。另用缺失 1% 的原始 OCR fixture 检查空值不会移位。
- 使用标为待核对的候选与口播测试外部发布，HTML 大小 5,555,248 字节。未将这些结果当作已核对译文，也未烧录该样本。
- 软件示例为本机 Chromium 查看器切换与 CLI 帮助滚动截图组成的 800×600、14 秒视频。自动提取 5 张稳定帧，约 8.6 秒得到 110 框、101 个候选。另用合成菜单开关、局部光标、硬切、旋转与变帧率素材做回归。示例没有覆盖真实桌面上连续快速滚动和移动人脸。
- 合成视频验证不透明叠字、音轨保留、完整导出与 0.25–1.50 秒片段。两次容器时长分别为 2 秒和 1.25 秒，音视频起点均为 0，视频与音频时长差约 42 毫秒。合成样例无法代替真实双语译文、人脸运动轨迹、远程登录下载和 macOS Vision 的人工验收。
