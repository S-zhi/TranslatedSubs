# Grok Bot edition of TranslatedSubs

For the one-time setup message in Chinese, see [Grok Bot 快速接入](../site/src/content/wiki/grok-bot.md). Send it to the Bot, check the sample MP4 and SRT, then use the same chat for individual English video links.

## Process a link without a webhook

1. Check that the service and both local models are ready. Use the [deployment steps](#quick-local-deployment) below for a fresh installation.
2. Submit the [bilingual task](#fire-and-forget-bilingual-subtitle-task) once, omitting `webhookUrl`. Keep the `id` from the HTTP 201 response with the conversation. Use a dedicated instance with no global webhook for this workflow.
3. Poll `GET /api/tasks/{id}` every few seconds. Stop on `SUCCESS`, `FAILED`, or `CANCELLED`. On failure, report the error and task ID. If a check times out, resume checking the same ID.
4. On success, fetch `GET /api/tasks/{id}/download` and `GET /api/tasks/{id}/subtitle?locale=translated&format=srt`. Send the MP4 and SRT files back in the original conversation. A loopback URL only works on the machine running the service.

For the first test, serve just the bundled `site/public/media/learn/flower.mp4` from a temporary loopback HTTP server. Use `"quality": "best"` for this direct MP4 link and stop the server after the test. Check that the video plays with English and Chinese subtitles visible and the SRT contains both languages. Save the verified steps as a [Grok Bot skill](https://docs.grok.com/grok-bot/skills-routines-and-automations).

## What this edition adds

- Fire-and-forget task submission through `POST /api/tasks`.
- Optional per-task `webhookUrl` that overrides the global callback for that job.
- Global webhook defaults from Redis business settings and from environment variables.
- Stripe-style HMAC signatures for receivers that support this format.
- Asynchronous delivery with bounded retries. Webhook failures never change the task's final status.
- Local zero-LLM-cost defaults: faster-whisper plus `Helsinki-NLP/opus-mt-en-zh`.

## Quick local deployment

Install Python 3.10–3.12, `uv`, FFmpeg with the `subtitles` (libass) filter, FFprobe and Redis. Start Redis before running the checks. For YouTube, also install Deno or Node.js 22+ on the server.

```sh
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
uv sync --extra local-translation
cp -n config.example.json config.local.json
redis-cli ping
```

Start the API on the Bot's machine:

```sh
uv run --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

After the server starts, set up the models in another shell. These examples assume a fresh installation with no API token. Keep existing settings on a shared service.

```sh
# Wait for tiny to report READY before selecting it.
curl -X POST http://127.0.0.1:8000/api/srt/local-models/tiny/download
curl http://127.0.0.1:8000/api/srt/local-models

# Select it. Saving provider/model is enough; a current Whisper card is created automatically.
curl -X PUT http://127.0.0.1:8000/api/settings/models \
  -H 'Content-Type: application/json' \
  -d '{"whisper":{"provider":"local","model":"local:tiny","enabled":true}}'

# Download and convert the local English → Chinese model.
curl -X POST http://127.0.0.1:8000/api/settings/translation-engines/local-opus-en-zh/download
# Wait for local-opus-en-zh to report modelStatus READY.
curl http://127.0.0.1:8000/api/settings/translation-engines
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

The digest is `HMAC-SHA256(secret, "{timestamp}.{raw_body}")` over the exact UTF-8 request body. The [Grok Bot routine trigger example](https://docs.grok.com/grok-bot/routine-triggers) uses a Bearer token. If your endpoint requires that header, use polling or a trusted receiver that verifies the signature before forwarding the event. Renaming the signature header alone cannot supply a Bearer token.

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
    "model": "local:tiny",
    "engine": "local-opus-en-zh",
    "needSubtitle": true,
    "webhookUrl": "https://grok-bot.example/hooks/translatedsubs"
  }'
```

The API returns HTTP 201 with an `id`. Match it to `task_id` in the callback. If the notification is missed, check `GET /api/tasks/{id}` before submitting anything again.
