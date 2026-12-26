# Grok Bot edition of TranslatedSubs

This edition is built so Grok Bot can submit a video URL and walk away. TranslatedSubs downloads the media, transcribes it with local Whisper, translates English to Simplified Chinese with the local CPU model, and burns bilingual subtitles. The pipeline stays on the machine and does not spend LLM tokens. When the task reaches `SUCCESS`, `FAILED`, or `CANCELLED`, TranslatedSubs wakes Grok Bot with a signed HTTP webhook.

Grok Bot only needs to:

1. Confirm the service is ready.
2. `POST /api/tasks` with the video URL.
3. Wait for the webhook. Polling is optional.

If a callback reports `FAILED`, inspect `error` and the task record. The rest of the download / transcribe / translate / burn pipeline does not need to be driven step by step.

## What this edition adds

- Fire-and-forget task submission through `POST /api/tasks`.
- Optional per-task `webhookUrl` that overrides the global callback for that job.
- Global webhook defaults from Redis business settings and from environment variables.
- Stripe-style HMAC signatures so Grok Bot can verify the callback.
- Asynchronous delivery with bounded retries. Webhook failures never change the task's final status.
- Local zero-LLM-cost defaults: faster-whisper plus `Helsinki-NLP/opus-mt-en-zh`.

## Quick local deployment

Required: Python 3.10–3.12, `uv`, FFmpeg/FFprobe with the `subtitles` (libass) filter, and Redis.

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
uv sync --extra local-translation
cp config.example.json config.local.json
redis-cli ping
```

Start Redis if it is not already running, then download the Whisper and translation models and start the API:

```sh
uv run python -m src.cli --debug --host 127.0.0.1 --port 8000
```

After the server is up:

```sh
# Download a local Whisper model (base is a good CPU default).
curl -X POST http://127.0.0.1:8000/api/srt/local-models/base/download

# Select it. Saving provider/model is enough; a current Whisper card is created automatically.
curl -X PUT http://127.0.0.1:8000/api/settings/models \
  -H 'Content-Type: application/json' \
  -d '{"whisper":{"provider":"local","model":"local:base","enabled":true}}'

# Download and convert the local English → Chinese model.
curl -X POST http://127.0.0.1:8000/api/settings/translation-engines/local-opus-en-zh/download
```

Check readiness:

```sh
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/health/ready
```

`/api/health/ready` should report `"ok": true` before hard-burn subtitle jobs. On a CPU-only Linux machine, `capabilities.hard_burn_encoder` is `libx264`.

See [local quick start](./local-quick-start.md) and [local translation](./local-translation.md) for model storage paths and optional extras.

## Webhook configuration

Set a global callback with environment variables (these override Redis settings):

| Variable | Meaning | Default |
| --- | --- | --- |
| `TRANSLATEDSUBS_WEBHOOK_URL` | Callback URL | empty (disabled) |
| `TRANSLATEDSUBS_WEBHOOK_SECRET` | HMAC secret | empty (unsigned) |
| `TRANSLATEDSUBS_WEBHOOK_SIGNATURE_HEADER` | Signature header name | `X-TranslatedSubs-Signature` |
| `TRANSLATEDSUBS_WEBHOOK_TIMEOUT_SEC` | HTTP timeout per attempt | `10` |
| `TRANSLATEDSUBS_WEBHOOK_MAX_RETRIES` | Retries after the first attempt | `3` |

The same keys exist in business settings as `webhook_url`, `webhook_secret`, `webhook_signature_header`, `webhook_timeout_sec`, and `webhook_max_retries`. `webhook_secret` is stored as a secret and is never returned by the settings API.

A task may also send `webhookUrl` (or `webhook_url`) on `POST /api/tasks`. That URL is used only for that task.

### Signature

When a secret is configured, the request includes:

```text
X-TranslatedSubs-Signature: t=<unix_seconds>,v1=<lowercase_hex_digest>
```

The digest is `HMAC-SHA256(secret, "{timestamp}.{raw_body}")` over the exact UTF-8 request body. This matches Grok Bot's native Stripe-style webhook verification.

### Payload

```json
{
  "event": "task.completed",
  "task_id": "task_ab12cd34",
  "status": "SUCCESS",
  "url": "https://www.youtube.com/watch?v=VIDEO_ID",
  "title": "Example video",
  "duration": 123.4,
  "created_at": "2026-12-26T15:00:00Z",
  "finished_at": "2026-12-26T15:08:12Z",
  "elapsed_seconds": 492.0,
  "error": null,
  "artifacts": {
    "task_dir": {"path": "/abs/data/task_ab12cd34", "bytes": 10485760},
    "source": {"path": "/abs/data/task_ab12cd34/source.mp4", "bytes": 8000000},
    "original_srt": {"path": "/abs/data/task_ab12cd34/original.srt", "bytes": 1200},
    "translated_srt": {"path": "/abs/data/task_ab12cd34/translated.srt", "bytes": 1400},
    "subtitles_ass": {"path": "/abs/data/task_ab12cd34/subtitles.ass", "bytes": 1800},
    "output_hard": {"path": "/abs/data/task_ab12cd34/output_hard.mp4", "bytes": 9000000}
  }
}
```

`event` is `task.completed`, `task.failed`, or `task.cancelled`. `error` is `null` on success. `artifacts` includes only files that exist, with absolute paths and byte sizes.

Delivery is asynchronous. Network errors, timeouts, and HTTP 5xx responses are retried with a short backoff. A failed callback is logged and does not rewrite the task status.

## Fire-and-forget bilingual subtitle task

```sh
curl -X POST http://127.0.0.1:8000/api/tasks \
  -H 'Content-Type: application/json' \
  -d '{
    "url": "https://www.youtube.com/watch?v=VIDEO_ID",
    "sourceLang": "en",
    "targetLang": "zh-CN",
    "mode": "bilingual",
    "burn": "hard",
    "model": "local:base",
    "engine": "local-opus-en-zh",
    "needSubtitle": true,
    "webhookUrl": "https://grok-bot.example/hooks/translatedsubs"
  }'
```

The API returns `201` with a `task_id` immediately. Grok Bot can store that id and wait for the signed webhook. `GET /api/tasks/{task_id}` remains available if a callback is missed.
