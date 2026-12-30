# GMI Router Autoroute Walkthrough

A hands-on tutorial for the **GMI Cloud Model Router** and its `/autoroute`
endpoint: one API call that reads your prompt, picks a model, and returns the
completion. The repo ships a small typed Python client, one runnable example
per routing mode, a streaming metadata reader, and an offline test suite that
runs against an in-process mock router.

Doc-sourced statements below reference the official
[GMI Router docs](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview);
anything behavioral that goes beyond the endpoint, modes, streaming default,
pre-first-token fallback, `routing_metadata` fields, and bearer auth is
attributed to those docs inline.

## What `/autoroute` is

`POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute`

You send an OpenAI-style `messages[]` array. The GMI Router docs describe
model selection as a multi-step process rather than a single guess:

1. **Understand** — reads your latest message and classifies the task.
2. **Compare** — scores the allowed model pool.
3. **Validate** — checks the top candidate before committing to it.
4. **Select** — locks in the winning model.
5. **Respond** — the selected model generates the completion, inline or streamed.

So `/autoroute` picks the model *and* returns the completion in one call.
Streaming is the default. Per the docs, the router is stateless: resend the
full conversation on every request.

Auth is a bearer token: `Authorization: Bearer $GMI_API_KEY` (create a key in
the [GMI Console](https://console.gmicloud.ai)).

## When to route vs. pick a model directly

GMI's docs describe two ways to generate text, and they solve different
problems:

| | GMI Router `/autoroute` | LLM Inference API |
|---|---|---|
| Endpoint | `console.gmicloud.ai/api/v1/ie/recommendation/autoroute` | `api.gmi-serving.com/v1/chat/completions` |
| Model choice | Automatic, per prompt | You name the model |
| Best for | Mixed workloads, prototypes, apps where the "right" model varies per request | Pinning one model, reproducible evals, model-specific features |
| Control surface | `mode` (`cost` / `balanced` / `quality`) | Full OpenAI-compatible request, per the docs |

Use `/autoroute` when you don't want to maintain a model-routing table of your
own: support chats that mix trivial and hard questions, side projects where
you'd rather tune one `mode` knob than benchmark models yourself. The docs
describe the LLM Inference API as OpenAI-compatible with 200+ models; use it
when you already know which model you want or need features tied to a
specific model.

## The three routing modes

The docs list `mode` as optional, with accepted values `cost`, `balanced`,
and `quality`; leave it out to use the router's default.

| Mode | Reach for it when | Example prompt | Run it |
|---|---|---|---|
| `cost` | Simple, high-volume prompts where spend matters most | "What is 17 * 23? Answer with just the number." | `python -m examples.route_cost` |
| `balanced` | Everyday work, a middle ground between cost and quality | "Summarize this contract in three bullet points." | `python -m examples.route_balanced` |
| `quality` | Hard prompts where answer quality matters most | "Explain the race condition in a naive two-thread lock-free queue..." | `python -m examples.route_quality` |

The interesting part is that **routing can differ per mode and per prompt**:
the `routing_metadata` in the response tells you which model was selected and
what task type the router inferred. Run the examples and compare the
`selected_model` values — that's the routing decision made visible.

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

GMI's docs also link a Router playground for trying routing with zero code.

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

The response shape this tutorial is built against (per the docs):

```json
{
  "model": "provider/model-name",
  "message": { "role": "assistant", "content": "..." },
  "routing_metadata": {
    "selected_model": "provider/model-name",
    "task_type": "summarization",
    "fallback_models": ["provider/backup-a"],
    "recommendation_id": "bab0a8bb-195f-49c5-8f9c-016da0d89cc8"
  }
}
```

In Python, `AutorouteClient.route()` returns this as a typed `RouteResponse`
(see `examples/route_balanced.py`).

## Streaming and `routing_metadata`

Streaming is the default (`"stream": true`, or omit the field). In the wire
format this tutorial follows (per the docs), the response is
`text/event-stream`: content chunks arrive first, then a `routing_metadata`
event, then `[DONE]`.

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

`examples/stream_metadata.py` is this idea as a runnable script: it prints
tokens as they stream in, then prints the full `routing_metadata` block
(`selected_model`, `task_type`, `fallback_models`, `recommendation_id`).

## Pre-first-token fallback

The router has a built-in safety net, and its behavior depends on *when*
things fail:

- **Before the first token** — if the primary pick fails, the router may fall
  back to one of the models listed in `fallback_models`. From your side this
  is visible in the metadata: `selected_model` tells you which model actually
  generated the response.
- **After tokens start flowing** — a mid-stream failure ends the stream.
  When the stream emits an error event, `AutorouteClient.stream()` raises
  `AutorouteStreamError`, and the exception carries `partial_content` with
  everything received so far — so you can still show the user the partial
  answer.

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
scripts/verify_live.py  Budget-limited live smoke test (see below)
tests/                  Offline pytest suite against an in-process mock router
.github/workflows/      CI: ruff, mypy, pytest on Python 3.11-3.13
```

## Development

The test suite makes **zero external network calls** — it runs against a mock
router (`tests/mock_router.py`) on loopback that implements the response
shapes shown in this README.

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy autoroute_client examples scripts tests
pytest
```

## Live verification

The test suite is the only fully offline part of this repo: the four
examples, the snippets above, and `scripts/verify_live.py` all make live,
billed API calls when you run them.

`scripts/verify_live.py` is a guarded smoke test for use against the real
endpoint. It requires `--confirm-live` and sends at most one short request
per mode:

```bash
python -m scripts.verify_live --confirm-live
```

Spend control is a **budget tripwire, not a guarantee**: every attempted
request is charged a conservative $0.01 estimate up front (failed requests
can still be billed), and the script stops before the $0.05 estimated budget
would be exceeded. The real cost of a request is not known in advance —
the router picks the model — so treat the number as an estimate. It prints
the `routing_metadata` for each mode so you can see real routing decisions.

## Resources

- [GMI Router overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview)
- [LLM Inference API reference](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference)
- [GMI Console](https://console.gmicloud.ai)

## License

MIT — see [LICENSE](LICENSE).
