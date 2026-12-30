# GMI Router Autoroute Walkthrough

A hands-on tutorial for the **GMI Cloud Model Router** and its `/autoroute`
endpoint: one API call that reads your prompt, picks a model from GMI's pool,
and returns the completion. The repo ships a small typed Python client, one
runnable example per routing mode, a streaming metadata reader, and a fully
offline test suite that runs against an in-process mock router.

Everything below is based on the official
[GMI Router docs](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview).

## What `/autoroute` is

`POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute`

You send an OpenAI-style `messages[]` array. The router treats model selection
as a process, not a single guess:

1. **Understand** — reads your latest message and classifies the task.
2. **Compare** — scores the allowed model pool across quality, cost, and latency.
3. **Validate** — checks the top candidate before committing to it.
4. **Select** — locks in the winning model.
5. **Respond** — the selected model generates the completion, inline or streamed.

So `/autoroute` picks the model *and* returns the completion in one call.
Streaming is the default. The router is stateless: resend the full
conversation on every request.

Auth is a bearer token: `Authorization: Bearer $GMI_API_KEY` (create a key in
the [GMI Console](https://console.gmicloud.ai)). Most routed responses also
carry an `X-Recommendation-ID` header, which is handy when talking to support.

## When to route vs. pick a model directly

GMI has two ways to generate text, and they solve different problems:

| | GMI Router `/autoroute` | LLM Inference API |
|---|---|---|
| Endpoint | `console.gmicloud.ai/api/v1/ie/recommendation/autoroute` | `api.gmi-serving.com/v1/chat/completions` |
| Model choice | Automatic, per prompt | You name the model |
| Best for | Mixed workloads, prototypes, apps where the "right" model varies per request | Pinning one model, reproducible evals, model-specific features |
| Control surface | `mode` (`cost` / `balanced` / `quality`) | Full OpenAI-compatible request (tools, `response_format`, multimodal, ...) |

Use `/autoroute` when you don't want to maintain a model-routing table of your
own: support chats that mix trivial and hard questions, side projects where
you'd rather tune one `mode` knob than benchmark 200+ models yourself. Use
the LLM Inference API (OpenAI-compatible, 200+ models) when you already know
which model you want or need features tied to a specific model.

## The three routing modes

`mode` is optional. Accepted values are `cost`, `balanced`, and `quality`;
leave it out to use the router's default.

| Mode | Reach for it when | Example prompt | Run it |
|---|---|---|---|
| `cost` | Simple, high-volume prompts where spend matters most | "What is 17 * 23? Answer with just the number." | `python -m examples.route_cost` |
| `balanced` | Everyday work, a middle ground between cost and quality | "Summarize this contract in three bullet points." | `python -m examples.route_balanced` |
| `quality` | Hard prompts where answer quality matters most | "Explain the race condition in a naive two-thread lock-free queue..." | `python -m examples.route_quality` |

The interesting part is that **routing differs per mode and per prompt**: the
`routing_metadata` in each response tells you which model was selected and
what task type the router inferred. Run all three examples and compare the
`selected_model` values — that's the routing decision made visible.

## Quickstart

```bash
git clone https://github.com/Ashish-Soni08/gmi-router-autoroute-tutorial.git
cd gmi-router-autoroute-tutorial
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export GMI_API_KEY="your-key-here"

python -m examples.route_cost      # non-streaming, cost mode
python -m examples.route_balanced  # non-streaming, balanced mode
python -m examples.route_quality   # non-streaming, quality mode
python -m examples.stream_metadata # streaming + routing_metadata reader
```

You can also try routing with zero code in the
[Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing).

## Non-streaming requests

Set `"stream": false` for one-shot JSON. With curl:

```bash
curl -X POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute \
  -H "Authorization: Bearer $GMI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [
      { "role": "user", "content": "Summarize this contract in three bullet points." }
    ],
    "mode": "balanced",
    "stream": false
  }'
```

Response shape:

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

In Python, `AutorouteClient.route()` returns this as a typed `RouteResponse`
(see `examples/route_balanced.py`).

## Streaming and `routing_metadata`

Streaming is the default (`"stream": true`, or omit the field). The response
is `text/event-stream`: content chunks are proxied as they arrive, followed
by a `routing_metadata` event, then `[DONE]`.

```python
from autoroute_client import AutorouteClient, ContentDelta, MetadataEvent

client = AutorouteClient()  # reads GMI_API_KEY from the environment
for event in client.stream([{"role": "user", "content": "Give me two API tips."}], mode="balanced"):
    if isinstance(event, ContentDelta):
        print(event.text, end="", flush=True)
    elif isinstance(event, MetadataEvent):
        print(event.metadata.selected_model, event.metadata.task_type)
```

`examples/stream_metadata.py` is this idea as a runnable script: it prints
tokens as they stream in, then prints the full `routing_metadata` block
(`selected_model`, `task_type`, `selected_mode`, `fallback_models`,
`recommendation_id`).

## Pre-first-token fallback

The router has a built-in safety net, and its behavior depends on *when*
things fail:

- **Before the first token** — on a 5xx, provider error, 429, or a 10-second
  first-token timeout, the router may try one backup model from
  `fallback_models`. From your side this is invisible except in the metadata:
  `selected_model` will be one of the `fallback_models` instead of the primary
  pick.
- **After tokens start flowing** — no further fallback happens. A mid-stream
  failure keeps the partial output, sends an error event, and closes the
  stream. `AutorouteClient.stream()` raises `AutorouteStreamError` in that
  case, and the exception carries `partial_content` with everything received
  so far — so you can still show the user the partial answer.
- **Non-streaming** (`stream: false`) — the router tries the primary model
  plus one backup on transient failures, with a combined timeout of 10
  minutes.

## Cost / latency tradeoffs

A few honest tradeoffs to weigh, with no numbers invented:

- **Routing adds a step.** Understand → Compare → Validate → Select happens
  before generation, so routed requests do some work a direct model call
  skips. You're trading a little orchestration overhead for not maintaining
  model choices yourself.
- **`cost` mode** fits simple, high-volume prompts (classification, short
  factual answers) where per-request spend dominates your bill.
- **`quality` mode** fits the hard tail: debugging, nuanced analysis,
  anything where a wrong answer costs more than the request.
- **`balanced`** is the sane default when you're not sure which side a
  workload falls on — measure, then move modes.
- **Streaming vs. not:** stream for interactive UX (first tokens reach the
  user early); use `stream: false` for batch jobs and scripts where you just
  want one JSON object.
- **You can mix both APIs:** route the long tail through `/autoroute`, and
  pin the one or two prompts you care deeply about to specific models through
  the LLM Inference API.

## Repo layout

```
autoroute_client/       Small typed client (route, stream, SSE parsing, errors)
examples/               One runnable script per mode + streaming metadata reader
scripts/verify_live.py  Spend-capped live smoke test (see below)
tests/                  Offline pytest suite against an in-process mock router
.github/workflows/      CI: ruff, mypy, pytest on Python 3.11-3.13
```

## Development

The test suite makes **zero network calls** — it runs against a mock router
(`tests/mock_router.py`) that speaks the real wire format.

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy autoroute_client examples scripts tests
pytest
```

## Live verification

`scripts/verify_live.py` is a guarded smoke test for use against the real
endpoint. It requires `--confirm-live`, sends at most one short request per
mode, and stops before exceeding a hard $0.05 estimated spend cap:

```bash
python -m scripts.verify_live --confirm-live
```

It prints the `routing_metadata` for each mode so you can see real routing
decisions. Nothing in this repo calls the live API unless you run that
script yourself.

## Resources

- [GMI Router overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview)
- [Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing)
- [LLM Inference API reference](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference)
- [GMI Console](https://console.gmicloud.ai)

## License

MIT — see [LICENSE](LICENSE).
