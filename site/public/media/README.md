# 宣传页媒体来源

- `promo-placeholder.mp4`：来自 MDN 的 CC0 花朵示例视频，5.055 秒，960 × 540，H.264 / AAC，约 1.1 MB。
- 原始地址：https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4
- 使用示例及来源：https://developer.mozilla.org/en-US/docs/Web/HTML/Element/video
- `promo-placeholder.jpg`：从上述视频 0.8 秒处提取的封面。
- 下载日期：2026-10-18。

该视频用于验证播放器布局与交互，不是 TranslatedSubs 的产品演示。页面已明确标注为占位素材。素材随站点分发，运行时不请求第三方媒体服务。

替换正式宣传片时，更新这两个文件（或修改 `src/components/VideoSection.jsx` 中的 `VIDEO`），同步更新视频的可访问名称、字幕轨道与占位说明。正式片包含对白时，应提供字幕文件。

## 核心优势图片

- `workbench-detail.webp`：从仓库已有 `docs/assets/readme-demo-1.png` 裁切工作台输入、设置与首个任务队列区域（x=660、y=105、1920×935），缩至 1280×624。仅作真实界面局部展示，不改写界面内容。
- `subtitle-result.webp`：从仓库已有 `docs/assets/readme-demo-2.png` 裁切第一帧双语字幕效果（x=0、y=0、2518×1450），缩至 1280×720。
- 页面图片的使用与来源沿用仓库已有媒体；没有新增第三方背书或虚构产品界面。

## 知识库跟练素材

`learn/` 中的文件由站点直接分发。首页宣传片和知识库练习使用不同的剪辑。

- `flower.mp4` 使用上方 MDN CC0 花朵画面，放慢到 12.5 秒并加入用 Sound 合成的原创英文旁白，共三句，无配乐。用于演示本机 Whisper Tiny 和本地 CPU 英译中。
- `flower-draft.mp4` 与 `flower-draft.srt` 保留机器初稿。工作台曾将 bud 识别为 bird。人工校对后，分别用经典影院双语、黑底沉浸框、移动端大字重新烧录成 `flower-final.mp4`、`flower-dark.mp4`、`flower-large.mp4`。这些视频为工作台产物的网页压缩版，`poster-*.webp` 取自同一时间点。
- `flower-original.{srt,vtt}` 为校对后的英文字幕，`flower-translated.{srt,vtt,ass}` 为双语字幕。单语 HTTP 上传示例生成 `flower-soft.mp4` 与 `flower-zh.srt`，其中保留中文初稿，可检查 MP4 内的 mov_text 软字幕轨。
- `flower-guide.mp4` 和 `flower-guide.vtt` 是 61.5 秒的完整操作演示。原片、机器初稿和校对成片保留英语原声，中间用工作台实机截图和中文步骤说明串联。其他 WebP 为工作台截图，裁取与操作有关的区域。YouTube 示例仅显示下载测试界面，不分发对应视频。
