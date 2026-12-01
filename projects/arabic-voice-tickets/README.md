# Arabic Voice Ticket Router

A single-team service that converts a short Egyptian Arabic support recording into a durable ticket. A multilingual Whisper model runs on CPU through faster-whisper. A character n-gram logistic regression router proposes billing, delivery, account, or manual review. The review endpoint records the operator's final queue separately from the model suggestion. No paid model API is required.

## Run with Docker

In this directory set `TICKET_API_TOKEN` to a random secret, then run `docker compose up --build -d`. The first startup downloads the selected Whisper model and caches it in a named volume. Default model: `small`. CI uses `tiny` for CPU cost. The service binds to loopback on port 18181. Swagger UI: http://127.0.0.1:18181/docs. Use the API token only with trusted local clients.

```sh
curl -fsS localhost:18181/ready
curl -fsS localhost:18181/tickets -H "Authorization: Bearer $TICKET_API_TOKEN" \
  -H "Idempotency-Key: demo-001" -H "Content-Type: audio/wav" --data-binary @customer.wav
curl -fsS -X PATCH localhost:18181/tickets/TICKET_ID -H "Authorization: Bearer $TICKET_API_TOKEN" \
  -H "Content-Type: application/json" -d '{"destination":"delivery"}'
```

Operators use `GET /review-queue?after=0&limit=25` to page through pending tickets and `GET /tickets/{id}` to read a stored decision.

Audio input is mono PCM16 WAV up to 60 seconds and 8 MiB. The API bounds concurrent inference and returns HTTP 429 with Retry-After during overload. Replaying a completed request with the same idempotency key returns the stored ticket. Reusing it with different audio returns HTTP 409. SQLite WAL and a unique constraint protect the persistent record. Raw audio stays in memory. The SQLite volume contains transcripts and should be managed accordingly. One shared bearer credential serves a single trusted team; separate reviewer roles, managed secrets, authentication at ingress, retention policies and capacity testing are deployment follow-ups.

## Study and reproduce

1. Read `routing.py` and the 36 original training utterances. The tiny held-out fixture has 16 separate authored phrases, including four outside the supported queues. Model probabilities are uncalibrated; the threshold and top-two margin are prototype operating points.
2. Follow one request in `app.py` from input validation through CPU inference, routing and persistence. Inspect the successful retry and conflicting-retry tests in `evaluate.py`.
3. Run the same evaluation as CI: install `ffmpeg`, `curl`, Python 3.11 and scikit-learn 1.7.2 on the host, start Compose, set the same API token, then run `python evaluate.py`. The report lists reference/transcript pairs, normalized word errors, latency per clip and every routing decision.
4. Compare `tiny` and `small` on your hardware. Collect consented, labeled support recordings to measure complete speech-to-queue accuracy; the included speech and text fixtures measure distinct tasks.

ASR evaluation uses three deterministically selected human recordings from [Google FLEURS, ar_eg](https://huggingface.co/datasets/google/fleurs) under CC BY 4.0. The report records the exact dataset revision. This is read speech. Routing is measured on authored support text. The workflow uploads an evidence report and a standalone source ZIP after the Docker checks pass.
