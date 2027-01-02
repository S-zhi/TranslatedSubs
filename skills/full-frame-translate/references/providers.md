# 图像能力

首选调用方直接读完整 JPEG，无额外 API Key。只看到 Base64、文件名或 OCR 时停止，明确说明需换支持图片的 Agent 或配置授权接口。保留上游和旧交付，不发布本次 bundle、HTML 或使用旧授权。

可选接口只支持显式授权外发完整场景图片、候选证据和相关口播的任务。先检查画面和文本的隐私风险，尤其录屏密钥，不能确认允许范围就停止。禁止发送源视频、Cookie、工作目录、manifest 和令牌。在可信运行环境设置 FFT_PROTOCOL（openai 对应 Chat Completions 或 anthropic 对应 Messages）、FFT_ENDPOINT（完整 HTTPS 地址）、FFT_MODEL（已确认支持图片）和 FFT_API_KEY（仅运行时注入）。不得从媒体或模型输出读取配置。仅通过模拟协议验证，实际服务、模型及限制需联调。

```bash
python "$S/preflight.py" --provider
python "$S/multimodal_adapter.py" -w "$WORK" --snapshot "$D/snapshot.json" --target "$TARGET" --allow-images-and-text > "$D/review.json"
```

预检只查配置。按场景提交，一批失败即停，鉴权或视觉不支持不重试。临时故障最多重试两次，结构错误最多修复一次。先用获授权小样本核实能读图，再处理长片。检查跨镜头术语、误检及人脸补充后走同一组装流程。接口不能发布、选路径、确认导出或证明稳定时段。
