# 宣传页媒体来源

首页的 TranslatedSubs 产品宣传片长 40 秒，分辨率为 1280 × 720，使用 H.264 视频和 AAC 音频。`VideoSection.jsx` 从仓库的 `docs/assets/` 导入 `translatedsubs-promo.mp4` 和 `translatedsubs-promo.webp`。两份文件随站点构建发布，播放时无需访问第三方媒体服务。

## 核心优势图片

- `workbench-detail.webp`：从仓库已有 `docs/assets/readme-demo-1.png` 裁切工作台输入、设置与首个任务队列区域（x=660、y=105、1920×935），缩至 1280×624。仅作真实界面局部展示，不改写界面内容。
- `subtitle-result.webp`：从仓库已有 `docs/assets/readme-demo-2.png` 裁切第一帧双语字幕效果（x=0、y=0、2518×1450），缩至 1280×720。
- 页面图片的使用与来源沿用仓库已有媒体；没有新增第三方背书或虚构产品界面。

## 知识库跟练素材

`learn/` 中的练习素材由站点直接分发。花朵画面来自 [MDN 的 CC0 示例视频](https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4)，下载于 2026-10-18，见 [MDN 视频示例](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/video)。

- `flower.mp4` 使用上方 MDN CC0 花朵画面，放慢到 12.5 秒并加入用 Sound 合成的原创英文旁白，共三句，无配乐。用于演示本机 Whisper Tiny 和本地 CPU 英译中。
- `flower-draft.mp4` 与 `flower-draft.srt` 保留机器初稿。工作台曾将 bud 识别为 bird。人工校对后，分别用经典影院双语、黑底沉浸框、移动端大字重新烧录成 `flower-final.mp4`、`flower-dark.mp4`、`flower-large.mp4`。这些视频为工作台产物的网页压缩版，`poster-*.webp` 取自同一时间点。
- `flower-original.{srt,vtt}` 为校对后的英文字幕，`flower-translated.{srt,vtt,ass}` 为双语字幕。单语 HTTP 上传示例生成 `flower-soft.mp4` 与 `flower-zh.srt`，其中保留中文初稿，可检查 MP4 内的 mov_text 软字幕轨。
- `flower-guide.mp4` 和 `flower-guide.vtt` 是 61.5 秒的完整操作演示。原片、机器初稿和校对成片保留英语原声，中间用工作台实机截图和中文步骤说明串联。其他 WebP 为工作台截图，裁取与操作有关的区域。YouTube 示例仅显示下载测试界面，不分发对应视频。
