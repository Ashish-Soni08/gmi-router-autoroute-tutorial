# GMI Router Autoroute Walkthrough

A hands-on tutorial for the **GMI Cloud Model Router** and its `/autoroute`
endpoint: one API call that reads your conversation, picks a model, and returns
the completion. The repo ships a small typed Python client, one runnable
example per routing mode, a streaming metadata reader, and an offline test
suite that runs against an in-process mock router.

Endpoint details, request/response shapes, and fallback rules below follow the
official [GMI Router Overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview).

## What `/autoroute` is

`POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute`

You send an OpenAI-style `messages[]` array. Autoroute runs a five-step
selection sequence on every request:

1. **Understand** — classifies the task and its requirements (the full
   conversation in `messages[]` influences routing, not only the latest turn).
2. **Compare** — scores the allowed model pool across quality, cost, and latency.
3. **Validate** — checks the top candidate before committing to it.
4. **Select** — locks in the winning model.
5. **Respond** — the selected model generates the completion, returned inline
   or streamed token by token.

`/autoroute` picks the model *and* returns the completion in one call.
Streaming is the default, and the router is stateless: resend the full
conversation on every request.

Auth is a bearer token: `Authorization: Bearer $GMI_API_KEY` (create a key in
the [GMI Console](https://console.gmicloud.ai)), with an optional
`X-Organization-ID` header when scoping calls to an organization. Most routed
responses also include an `X-Recommendation-ID` response header (absent on auth
and early validation errors).

## When to route vs. pick a model directly

GMI Cloud provides two text-generation surfaces for different jobs:

| | GMI Router `/autoroute` | LLM Inference API |
|---|---|---|
| Endpoint | `console.gmicloud.ai/api/v1/ie/recommendation/autoroute` | `api.gmi-serving.com/v1/chat/completions` |
| Model choice | Automatic, per prompt | You name the model |
| Best for | Mixed workloads, prototypes, apps where the right model varies per request | Pinning one model, reproducible evals, model-specific features |
| Control surface | `messages`, optional `mode` (`cost` / `balanced` / `quality`), optional `stream` | Full OpenAI-compatible request |

Use `/autoroute` when you do not want to maintain a custom routing table:
support chats that mix trivial and hard questions, or apps where tuning one
`mode` knob beats benchmarking models yourself. Use the OpenAI-compatible
[LLM Inference API](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference)
when you already know which model you want or need model-specific parameters.

## The three routing modes

`mode` is optional (`cost`, `balanced`, or `quality`); omit it to use the
router's default. Unknown request fields are ignored by the endpoint.

| Mode | Reach for it when | Example prompt | Run it |
|---|---|---|---|
| `cost` | Simple, high-volume prompts where spend matters most | "What is 17 * 23? Answer with just the number." | `python -m examples.route_cost` |
| `balanced` | Everyday work balancing cost and quality | "Summarize this service agreement in three bullet points: ..." | `python -m examples.route_balanced` |
| `quality` | Hard prompts where answer quality matters most | "Explain the race condition in a naive two-thread lock-free queue..." | `python -m examples.route_quality` |

Routing decisions can vary per mode and per prompt. Inspect `routing_metadata`
in the response to see which `selected_model` won and which `task_type` the
router inferred.

## Quickstart

```bash
git clone https://github.com/Ashish-Soni08/gmi-router-autoroute-tutorial.git
cd gmi-router-autoroute-tutorial
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export GMI_API_KEY="your-key-here"

# Each example makes a live, billed API call:
python -m examples.route_cost      # non-streaming, cost mode
python -m examples.route_balanced  # non-streaming, balanced mode
python -m examples.route_quality   # non-streaming, quality mode
python -m examples.stream_metadata # streaming + routing_metadata reader
```

You can also test prompts across modes with zero code in the
[GMI Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing).

## Non-streaming requests

Set `"stream": false` for one-shot JSON:

```bash
curl -X POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute \
  -H "Authorization: Bearer $GMI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [
      {
        "role": "user",
        "content": "Summarize this service agreement in three bullet points: Acme Hosting provides 99.9% uptime with a 10% credit below target; fees are $400/month net-30 with 30 days notice to cancel; liability is capped at 12 months of fees."
      }
    ],
    "mode": "balanced",
    "stream": false
  }'
```

Response shape (per the GMI Router docs):

```json
{
  "model": "provider/model-name",
  "message": { "role": "assistant", "content": "..." },
  "routing_metadata": {
    "selected_model": "provider/model-name",
    "task_type": "summarization",
    "selected_mode": "balanced",
    "fallback_models": ["provider/backup-a"],
    "recommendation_id": "bab0a8bb-195f-49c5-8f9c-016da0d89cc8"
  }
}
```

In Python, `AutorouteClient.route()` returns a typed `RouteResponse` and falls
back to the `X-Recommendation-ID` response header if `recommendation_id` is
absent from the JSON metadata (see `examples/route_balanced.py`).

## Streaming and `routing_metadata`

Streaming is the default (`"stream": true`, or omit the field). The endpoint
returns `text/event-stream`: OpenAI-style `choices[0].delta.content` chunks
arrive as generated, followed by a `routing_metadata` event, then `[DONE]`.

```python
from autoroute_client import AutorouteClient, ContentDelta, MetadataEvent

with AutorouteClient() as client:  # reads GMI_API_KEY from the environment
    for event in client.stream(
        [{"role": "user", "content": "Give me two API tips."}], mode="balanced"
    ):
        if isinstance(event, ContentDelta):
            print(event.text, end="", flush=True)
        elif isinstance(event, MetadataEvent):
            print(event.metadata.selected_model, event.metadata.task_type)
```

`AutorouteClient.stream()` handles both wrapped `{"routing_metadata": {...}}`
frames and bare `event: routing_metadata` SSE events, preserves deltas if
`choices` and `routing_metadata` arrive in the same frame, ignores `"error": null`
fields on healthy chunks, and raises `AutorouteStreamError` (carrying
`partial_content`) on mid-stream error events, transport failures, invalid
UTF-8, or unexpected EOF before `[DONE]`.

`examples/stream_metadata.py` prints tokens as they arrive and then prints the
full `routing_metadata` block (`selected_model`, `selected_mode`, `task_type`,
`fallback_models`, `recommendation_id`).

## Pre-first-token fallback

Per the GMI Router docs, fallback behavior depends on streaming mode and timing:

- **Streaming — before the first token:** up to one backup model may be tried
  on a `5xx`, provider error, `429`, or a 10-second first-token timeout.
  `routing_metadata.selected_model` reports which model actually generated the
  response.
- **Streaming — after tokens start flowing:** no further fallback happens. A
  mid-stream failure keeps the partial output, emits an error event, and closes
  the stream. `AutorouteClient.stream()` surfaces this as
  `AutorouteStreamError` with `partial_content` set to everything received so
  far.
- **Non-streaming (`stream: false`):** returns one JSON object, trying the
  primary model plus one backup on a transient failure (`5xx`, provider error,
  or `429`), with a combined timeout of 10 minutes.

Status codes: `200` success, `401` missing or invalid credentials, `4xx`
invalid request (such as a missing user message), `5xx` routing or model
generation failure.

## Cost / latency tradeoffs

A few practical tradeoffs to weigh:

- **Routing adds a step.** Understand → Compare → Validate → Select happens
  before generation, so routed requests do orchestration work a direct model
  call skips.
- **`cost` mode** fits simple, high-volume prompts (classification, short
  factual answers) where per-request spend dominates.
- **`quality` mode** fits the hard tail: debugging, nuanced analysis, and
  prompts where a wrong answer costs more than the call.
- **`balanced`** is the default starting point when you are unsure where a
  workload falls — observe `selected_model` first, then adjust.
- **Streaming vs. non-streaming:** stream for interactive UX (early first
  tokens); use `stream: false` for batch jobs and scripts that want one JSON
  object.
- **Mix both APIs:** route the long tail through `/autoroute`, and pin prompts
  that require fixed models or model-specific parameters to the LLM Inference
  API.

## Repo layout

```
autoroute_client/       Typed client (route, stream, chunk SSE parser, errors, py.typed)
examples/               One runnable script per mode + streaming metadata reader
scripts/verify_live.py  Budget-limited live smoke test (see below)
tests/                  Offline pytest suite against an in-process mock router
.github/workflows/      CI: ruff, mypy strict, pytest on Python 3.11-3.13
```

## Development

The test suite makes **zero external network calls** — it runs against an
in-process loopback mock router (`tests/mock_router.py`).

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy autoroute_client examples scripts tests
pytest
```

## Live verification

The test suite is the only fully offline part of this repo: the four examples,
the snippets above, and `scripts/verify_live.py` all make live, billed API
calls when run.

`scripts/verify_live.py` is a guarded smoke test for the real endpoint. It
requires `--confirm-live`, sends at most one short request per mode, and exits
non-zero if any mode fails:

```bash
python -m scripts.verify_live --confirm-live
```

Spend control is a **budget tripwire, not a guarantee**: every attempted
request is charged a conservative $0.01 estimate up front (failed requests can
still be billed), and the script stops before the $0.05 estimated budget would
be exceeded. The real cost depends on which model the router selects, so treat
the figure as an estimate.

## Resources

- [GMI Router overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview)
- [GMI Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing)
- [LLM Inference API reference](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference)
- [GMI Console](https://console.gmicloud.ai)

## License

MIT — see [LICENSE](LICENSE).
