# Grok Bot 与 Webhook 通知

想让 Grok Bot 自己部署、以后只发视频链接？先复制 [Grok Bot 快速接入](#wiki/grok-bot)里的整段指令。机器人可以主动查询进度，无需设置回调。

本课适合自建接收端。工作台在任务成功、失败或取消时主动通知机器人，机器人按任务 ID 找回原会话，再领取结果。

## 在本机演练一次回调

下面在仓库根目录调用工作台实际使用的投递函数，通过内存模拟接收端。任务 ID、地址和事件内容均为示例，密钥临时生成。整个练习不会向外发请求，也不需要 Grok Bot 账号。

```bash
uv run python - <<'PY'
import hashlib, hmac, json, re, secrets, time
import httpx
from src.service.task_webhook import deliver_webhook

secret = secrets.token_hex(32)

def verify(raw, header):
    parts = re.fullmatch(r"t=([0-9]{1,12}),v1=([a-f0-9]{64})", header)
    if not parts:
        return False
    stamp, supplied = parts.groups()
    if abs(time.time() - int(stamp)) > 300:
        return False
    signed = stamp.encode() + b"." + raw
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)

attempts = []

def receive(request):
    raw = request.content
    header = request.headers.get("X-TranslatedSubs-Signature", "")
    if not verify(raw, header):
        return httpx.Response(401)
    assert not verify(raw + b" ", header)
    event = json.loads(raw)
    attempts.append(event["task_id"])
    code = 503 if len(attempts) == 1 else 200
    print(event["task_id"], event["event"], code)
    return httpx.Response(code)

sample = {"task_id": "task_demo", "event": "task.completed",
          "status": "SUCCESS", "title": "花朵练习片"}
with httpx.Client(transport=httpx.MockTransport(receive)) as client:
    sent = deliver_webhook("https://bot.example/translatedsubs", sample,
                           secret=secret, client=client, max_retries=1)
    assert sent and attempts == ["task_demo", "task_demo"]
PY
```

第一次接收故意返回 503，第二次返回 200。两行输出的任务 ID 都是 `task_demo`。脚本还给正文多加了一个空格，确认改动后的正文无法通过验签。

## 给接收端配置签名

1. 在自己的机器人服务里准备一个接收 JSON 的 HTTPS POST 地址。自建接收端可以复用上面的 `verify`，将临时密钥替换为双方约定的同一份密钥。
2. 在启动工作台的进程环境中配置 `TRANSLATEDSUBS_WEBHOOK_SECRET`。如果所有任务都要通知，再设置 `TRANSLATEDSUBS_WEBHOOK_URL`。只通知部分链接任务时，保留全局地址为空，在对应任务中传 `webhookUrl`。
3. 重启工作台使环境变量生效。非空环境变量优先于 Redis 中的同名业务设置。没有密钥时工作台会发送未签名请求，接收端若强制验签将拒绝它们。

默认签名头为 `X-TranslatedSubs-Signature`，内容形如 `t=<秒级时间戳>,v1=<十六进制摘要>`。工作台把时间戳、英文句点和原始正文按顺序拼接，再计算 HMAC-SHA256。接收端先取原始字节验签，随后解析 JSON。示例中的 300 秒是接收端自行设置的时间窗口，两台机器的时钟需同步。

[Grok Bot 官方示例](https://docs.grok.com/grok-bot/routine-triggers)用 `Authorization: Bearer` 触发例行任务。如果你的接收地址要求这种认证，单改签名头名称无法接通。可以继续主动查进度，或由你控制的接收端验签后再调用 Grok Bot。

> 通知里可能包含原始地址、标题、错误详情和工作台文件的绝对路径。只向自己信任的接收端投递。由机器人代用户提交时，回调地址应从机器人的配置中读取，避免由聊天内容指定。

## 提交视频并关联会话

准备好[本地模型](#wiki/models)，让 Grok Bot 所在的进程访问工作台。示例假设两者在同一台机器，工作台未启用 API Token。请先把 `VIDEO_URL` 和 `BOT_CALLBACK` 设置为有权处理的视频地址与真实接收地址。

```bash
api=http://127.0.0.1:8000/api
curl -fsS "$api/health/ready"
```

检查依赖就绪后，再执行以下请求。创建成功时，将响应的 `id` 与当前会话 ID 一起保存。单条任务的 `webhookUrl` 会覆盖全局通知地址。

```bash
python3 - "$VIDEO_URL" "$BOT_CALLBACK" <<'PY' | curl -fsS "$api/tasks" -H 'Content-Type: application/json' --data-binary @-
import json, sys
video, callback = sys.argv[1:]
assert video and callback.startswith("https://")
print(json.dumps({
    "url": video, "webhookUrl": callback,
    "sourceLang": "en", "targetLang": "zh-CN",
    "model": "local:tiny", "engine": "local-opus-en-zh",
    "mode": "bilingual", "burn": "hard", "quality": "480p"
}))
PY
```

这条命令走链接任务接口。上传本地文件时用[上传接口](#wiki/api)，上传表单不接收单任务 `webhookUrl`，可使用全局通知配置。

## 收到通知后怎么回消息

工作台只发送终态事件。用回调中的 `task_id` 匹配创建时保存的 `id`，先验签并记录事件，成功入队后尽快返回 2xx，再异步下载文件或回复消息。

- **task.completed** 对应 `SUCCESS`。读取 `artifacts`，通过 `GET /api/tasks/{id}/download` 获取成片，或从 `GET /api/tasks/{id}/subtitle?locale=translated&format=srt` 获取字幕。
- **task.failed** 对应 `FAILED`。先查 `error`，再按 ID 查询工作台详情。模型缺失时先补齐依赖，再重试。
- **task.cancelled** 对应 `CANCELLED`。回复任务已取消，保留 ID 供用户恢复处理。

`artifacts` 只列出存在的文件或目录及其路径、字节数。远程机器人无法直接读取工作台本机路径，需要通过接口取回。可按 `task_id + event + finished_at` 去重，避免网络重试导致重复回复，同时允许同一任务重新运行后产生新通知。

## 任务成功却没有收到消息

先用 `GET /api/tasks/{id}` 确认任务已进入终态。回调失败不会更改任务结果，机器人可以主动补查，避免重复制作视频。

- **完全没有请求**，核对工作台进程实际使用的回调地址。远程机器人环境中的 `127.0.0.1` 指向机器人自身，需换成它能访问的工作台地址。
- **401 或签名不一致**，检查双方密钥、签名头和时钟，排查 JSON 是否被中间件重新序列化。
- **超时、网络错误、408、429 或 5xx**，工作台默认每次等待 10 秒，首次失败后最多再试 3 次。其他常见 4xx 需要修正请求或接收端配置。

用 `uv run pytest -q tests/test_task_webhook.py` 可复查签名、重试、任务级覆盖和终态通知。完整字段与环境变量见 [Grok Bot 接入说明](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/GROK_BOT.md)。
