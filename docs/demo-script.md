# Flower demo recording script

## Set up one real run

Use only [flower.mp4](../site/public/media/learn/flower.mp4), a 12.5-second, 960×540 English clip. Follow the [local walkthrough](zh/README.md#从视频到字幕) before recording. Select Whisper Tiny, enable 本地 CPU 英译中 and check that FFmpeg has the subtitles filter. Open the Chinese [workbench](http://127.0.0.1:8000/) with an empty queue.

Capture the browser content at 1920×1080, 30 fps. Keep the pointer near the active control. Crop around one panel per shot. Center the 960×540 player at native size in close-ups. Put the exact English captions below in a dark strip at the top, leaving both subtitle lines clear at the bottom.

Record the entire job, including waits. Use straight cuts between the listed actions. Keep playback at 1×. The timelines show edited screen time. Keep “Processing time cut” visible across each skipped wait. If retaining accelerated footage instead, replace that caption with “Processing at 4×” for a measured 4× segment and adjust the cut points to fit.

## 15 seconds · X and README loop

| Time (s) | Frame and action | On-screen caption |
| --- | --- | --- |
| 0–3 | Open on the corrected first cue, output 0–3 s. | One clip, two subtitle lines |
| 3–5 | Cut back to 新建任务. Drop flower.mp4 onto the link field. | Start with English audio |
| 5–8 | Show the English and Simplified Chinese selections, then 高级设置 → 双语. Keep 硬烧录 selected. | Add Chinese subtitles |
| 8–10 | Click 开始处理. Cut from the running task to completion. | Processing time cut |
| 10–12 | Punch in on the reviewed first cue in 字幕编辑. | Check the word “bud” |
| 12–15 | Cut past saving and re-burning to output 4.2–7.2 s. End on the opening petals. | Processing time cut |

The two playback excerpts total six seconds. The opening shot is a flash-forward. Use the long cut for the full clip and the actual edit.

## 45 seconds · Show HN walkthrough

| Time (s) | Frame and action | On-screen caption |
| --- | --- | --- |
| 0–4 | Play source 0–4 s. Keep the red bud in view. | Listen for “red bud” |
| 4–8 | Frame 新建任务 → 选择本地视频. Cut out the file picker and show flower.mp4 selected. | Choose a local video |
| 8–13 | Frame the language controls. Choose English as source and Simplified Chinese as target. | English → Simplified Chinese |
| 13–17 | Select 硬烧录 and expand 高级设置 → 双语. | Burn in both languages |
| 17–20 | Click 开始处理. Cut from progress to the completed task. | Processing time cut |
| 20–24 | Open 字幕编辑, select the task on the left and focus the first source line. | Check the first line against the audio |
| 24–29 | Show both fields. Correct the noun and translation if needed. | “red bud” means “红色的小花苞” |
| 29–32.5 | Click 保存, choose 硬字幕 under 烧录 and click 重新烧录. Cut to completion. | Processing time cut |
| 32.5–45 | Play the entire corrected MP4 from 0 to 12.5 s with no cuts. | Reviewed bilingual subtitles |

The [recorded draft](../site/public/media/learn/flower-draft.srt) heard “red bird”. Compare your take with the [reviewed SRT](../site/public/media/learn/flower-translated.srt). If recognition differs, show the actual result. If already correct, highlight the matching words and skip redundant edits and re-burning. Use “First line verified” over the verification shot instead of the final processing caption.

## Channel exports

| Destination | Deliverable |
| --- | --- |
| X (@sylvenPR) | 15 s, 1280×720, 30 fps, H.264 MP4, yuv420p, 5 Mbps. Mute the montage. Check captions at phone width. |
| Show HN | Link a playable 45 s walkthrough on the project page. Export 1920×1080, 30 fps, H.264 MP4, 8 Mbps, fast start, AAC 48 kHz at 128 kbps. Keep narration only during real playback. |
| GitHub README first screen | 15 s silent GIF, 800×450, 10 fps, optimized palette, infinite loop. Aim for under 5 MB. Check the first frame and both subtitle lines at rendered width. |

## Before publishing

- [ ] Use a clean browser profile. Hide notifications, file paths, accounts, other jobs, API keys, tokens and cookies. Scrub the export frame by frame around cuts.
- [ ] Check the [media notes](../site/public/media/README.md). They identify slowed MDN CC0 footage and separate original Sound-generated narration. Verify redistribution rights for the narration and combined sample before publishing. Hold release if unclear.
- [ ] Remove microphone and unrelated desktop audio. Include no third-party clips or music. Check captions against the actual recording and keep every processing disclosure readable.
