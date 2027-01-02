# 工作流

下文 python 指安装了 #609 的解释器，S 指当前 Skill 目录下 scripts 的绝对路径。使用参数数组。VIDEO、MODEL、Cookie 和 WORK 相对调用目录，bundle 与输出相对 WORK。以下命令分阶段运行，失败即停止。

```bash
python "$S/preflight.py" --native-vision
python -m src.media_cli fetch "$VIDEO" -w "$WORK" --offline --json
python -m src.media_cli transcribe -w "$WORK" --model "$MODEL" --language auto --segment rules --offline --json
python -m src.media_cli vision -w "$WORK" --ocr auto --offline --json
```

实际能看图才传 --native-vision。远程单媒体 HTTP(S) 用 URL 替换 VIDEO 并去掉 fetch 的 --offline。默认匿名，获授权时可加 --cookies-file "$COOKIE_FILE" --cookies-mode when_needed。勿承诺能从任意仓库页发现视频。无音轨省略 --model；有音轨先用预检的 --model 检查本地模型。按需用 --ocr none 或 --require-ocr。

逐次检查退出码及 stdout 单对象的 ok、status、cached、warnings、error、artifacts。仅退出 0 且成功或允许降级才继续。transcript.json 的 empty（no_audio_stream/no_speech）无口播，检查 original.srt。vision_candidates.json 的 frames_only（ocr_disabled/ocr_unavailable）对应阶段 degraded，说明原因并逐图核查。empty/no_video_stream 停止。不得把推理失败当空结果。

按同参数重跑让 CLI 判缓存，不按文件存在跳过。当前语言、术语、核对证据和用户需求未变时，先运行 check_coverage.py -w "$WORK" --target "$TARGET"，通过即可跳过模型直接渲染。更换模型或分段重关联口播，更新 OCR 后重查受影响帧，媒体变化重做全部。先在私有临时目录保留旧译文，根据 ID、证据、场景和文字映射用户修订，不确定时人工核对后再发布。

```bash
umask 077
D=$(mktemp -d)
TARGET=zh-CN
python "$S/assemble_bundle.py" -w "$WORK" --begin > "$D/snapshot.json"
```

在此快照之后读图，按[契约](bundle-contract.md)写 "$D/review.json" 或运行[接口](providers.md)。不可用新快照套旧草稿。对内容修改也执行此流程。

```bash
python "$S/assemble_bundle.py" -w "$WORK" --snapshot "$D/snapshot.json" --review "$D/review.json" --target "$TARGET"
python "$S/check_coverage.py" -w "$WORK" --target "$TARGET" --render
```

检查 warnings、render.warnings 和 HTML 实际布局。可用 --warn-bytes 调整默认 50 MiB 警告。完整内嵌所有帧、数据、CSS/JS，不删帧、不转外链。保留成功产物，完成或终止后清理自己的私有临时文件。禁止修改 manifest 或 .state。

#609 非零退出码处理

| 码 | 恢复 |
| --- | --- |
| 1 / 130 | 内部失败或中断，保留已完成阶段 |
| 2 / 3 | 检查参数、路径和过期输入 |
| 4 / 5 | 检查依赖、模型或网络认证，不泄露凭据 |
| 6 / 7 | 检查解码或推理，禁止交付半成品 |
| 8 / 9 | 修正契约或重新核对确认 |
| 10 / 11 | 检查渲染、磁盘和锁，等待并发任务后重新核对 |
