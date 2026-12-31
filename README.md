# GMI Router autoroute walkthrough

This repository is a walkthrough of the GMI Cloud Model Router `/autoroute` endpoint. Instead of hardcoding a model name in your app, you send your conversation to one endpoint. The router picks a model and returns the completion in the same call.

The repo includes a typed Python client (`autoroute_client`), four runnable examples covering every routing mode and streaming metadata, a guarded live smoke test, and 113 offline tests backed by an in-process mock router. Endpoint details, payload shapes, and fallback rules follow the official [GMI Router overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview).

## Quickstart

You need Python 3.11 or newer. Clone the repo, install the package, and run `pytest` first. That verifies your local setup before you send any billed requests:

```bash
git clone https://github.com/Ashish-Soni08/gmi-router-autoroute-tutorial.git
cd gmi-router-autoroute-tutorial
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

`pytest` runs all 113 tests against `tests/mock_router.py` on loopback and makes zero external requests.

To run the live examples against GMI Cloud, create an API key in the [GMI Console](https://console.gmicloud.ai) and set `GMI_API_KEY`. Each command below makes a live, billed API call:

```bash
export GMI_API_KEY="your-key-here"

python -m examples.route_cost      # non-streaming, cost mode
python -m examples.route_balanced  # non-streaming, balanced mode
python -m examples.route_quality   # non-streaming, quality mode
python -m examples.stream_metadata # streaming + routing_metadata reader
```

If you want to compare routing choices across modes in a browser before writing code, use the [GMI Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing).

## How `/autoroute` works

`/autoroute` sits at one URL:

```text
POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute
```

You send an OpenAI-style `messages` array and an optional `mode` (`cost`, `balanced`, or `quality`). The router inspects the full conversation in `messages`, not only the latest user turn, then selects a model and returns its completion. Because the endpoint is stateless, resend the full conversation on every turn.

```mermaid
flowchart TD
    accTitle: GMI Router autoroute request flow
    accDescr: A client sends messages and an optional routing mode to /autoroute. The router selects a primary model, tries at most one backup model on eligible failures before the first token, and returns the completion with routing_metadata.

    client["Client request<br/>messages + optional mode (cost, balanced, quality)"]
    router["GMI Router /autoroute<br/>Understand, Compare, Validate, Select"]
    primary["Primary model"]
    fallback_check{"Pre-first-token failure?<br/>5xx, 429, provider error, or 10s stream timeout"}
    backup["Backup model (at most 1)"]
    response["Completion + routing_metadata<br/>SSE stream (default) or JSON (stream: false)"]

    client --> router
    router --> primary
    primary --> fallback_check
    fallback_check -->|No| response
    fallback_check -->|Yes| backup
    backup --> response
```

Every request passes through five stages on the router:

1. **Understand.** Classifies the task and its requirements from the full `messages` history.
2. **Compare.** Scores eligible models across quality, cost, and latency for the requested mode.
3. **Validate.** Checks the top candidate before committing to it.
4. **Select.** Locks in the winning model.
5. **Respond.** Generates the completion and returns it as a Server-Sent Events (SSE) stream by default, or as one JSON object when `"stream": false`.

### Why `routing_metadata` matters

Automatic routing is hard to trust if you cannot see what the router picked. Every `/autoroute` response returns a `routing_metadata` block alongside the answer:

- `selected_model`: the model that actually generated the completion, including when a backup ran.
- `task_type`: the task category inferred from your prompt.
- `selected_mode`: the routing mode applied to the request.
- `fallback_models`: backup candidates prepared for the request.
- `recommendation_id`: a trace identifier for the routing decision (also returned in the `X-Recommendation-ID` response header on most routed responses).

Log `routing_metadata` in your application so you can audit model choices on real prompts, spot fallbacks, and tune `mode` from observed traffic rather than guesses.

### Routing modes

`mode` accepts `cost`, `balanced`, or `quality`. Omit `mode` to use the router's default. The endpoint ignores unknown request fields.

![Side-by-side comparison of cost, balanced, and quality routing modes](docs/media/routing-modes-comparison.png)

| Mode | Reach for it when | Example prompt | Run it |
|---|---|---|---|
| `cost` | Simple, high-volume prompts where per-request spend matters most | "What is 17 * 23? Answer with just the number." | `python -m examples.route_cost` |
| `balanced` | Everyday tasks that trade off cost and answer quality | "Summarize this service agreement in three bullet points: ..." | `python -m examples.route_balanced` |
| `quality` | Hard reasoning or debugging prompts where accuracy matters most | "Explain the race condition in a naive two-thread lock-free queue..." | `python -m examples.route_quality` |

Routing decisions vary by prompt and by mode. Run the examples and inspect `selected_model` and `task_type` to see how the router classifies different inputs.

### When to route and when to pin a model

GMI Cloud exposes two text-generation endpoints for different jobs:

| | GMI Router `/autoroute` | LLM Inference API |
|---|---|---|
| Endpoint | `console.gmicloud.ai/api/v1/ie/recommendation/autoroute` | `api.gmi-serving.com/v1/chat/completions` |
| Model choice | Automatic per request | You specify the exact model |
| Control surface | `messages`, optional `mode` (`cost`, `balanced`, or `quality`), optional `stream` | Full OpenAI-compatible request parameters |
| Good fit | Mixed workloads, prototypes, apps where prompt difficulty varies | Reproducible evals, fixed model contracts, model-specific parameters |

Four tradeoffs come up right away when choosing between the two endpoints:

- **Routing adds orchestration work.** The Understand, Compare, Validate, and Select stages run before generation starts, which a direct model call skips.
- **Start with `balanced` when unsure.** Observe `selected_model` on real traffic first, then move simple high-volume prompts to `cost` and hard reasoning prompts to `quality`.
- **Stream for interactive apps, use JSON for batch jobs.** Streaming gets the first token on screen earlier. `"stream": false` keeps scripts and workers simple by returning one JSON object.
- **Mix both endpoints in one codebase.** Route general traffic through `/autoroute`, and call the [LLM Inference API](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference) directly where you must pin one model or pass model-specific parameters.

## Runnable examples

### Non-streaming requests

Pass `"stream": false` to receive one JSON object:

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

Expected response shape:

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

In Python, `AutorouteClient.route()` returns a typed `RouteResponse` with `model`, `content`, and `routing_metadata`. If `recommendation_id` is absent from the JSON body, the client falls back to the `X-Recommendation-ID` response header.

The three single-mode scripts (`examples/route_cost.py`, `examples/route_balanced.py`, and `examples/route_quality.py`) share `examples/_demo.py` and print `Selected model`, `Selected mode` (when returned), `Task type`, and `Answer`.

### Streaming and reading `routing_metadata`

Streaming is the default when `"stream": true` or when you omit `stream`. The endpoint responds with `text/event-stream`: OpenAI-style `choices[0].delta.content` chunks arrive first, followed by a `routing_metadata` event and `[DONE]`.

![Terminal demo of examples/stream_metadata.py streaming tokens then printing routing_metadata](docs/media/stream-metadata-demo.gif)

```python
from autoroute_client import AutorouteClient, ContentDelta, MetadataEvent

with AutorouteClient() as client:  # reads GMI_API_KEY from the environment
    for event in client.stream(
        [{"role": "user", "content": "Give me two tips for writing clear API error messages."}],
        mode="balanced",
    ):
        if isinstance(event, ContentDelta):
            print(event.text, end="", flush=True)
        elif isinstance(event, MetadataEvent):
            print(f"\n\nSelected model: {event.metadata.selected_model}")
            print(f"Task type: {event.metadata.task_type}")
```

`AutorouteClient.stream()` validates inputs before opening the request and handles the SSE edge cases you will hit in practice:

- Parses both wrapped `{"routing_metadata": {...}}` data frames and bare `event: routing_metadata` frames.
- Preserves text deltas when `choices` and `routing_metadata` arrive in the same frame.
- Ignores `"error": null` on healthy chunks.
- Raises `AutorouteStreamError` carrying `partial_content` on mid-stream error events, transport drops, invalid UTF-8, or unexpected EOF before `[DONE]`.

Run `python -m examples.stream_metadata` to see the full streaming example, including `AutorouteStreamError` handling and complete metadata output.

### Guarded live smoke test

`scripts/verify_live.py` checks all three routing modes (`cost`, `balanced`, and `quality`) against the live endpoint using a short prompt (`"Reply with exactly: OK"`). It refuses to make network calls unless you pass `--confirm-live`:

```bash
python -m scripts.verify_live --confirm-live
```

How the script behaves:

- Sends at most one non-streaming request per mode and validates that each response has non-empty content, a model identifier, and a matching `selected_mode` when present.
- Charges a conservative `$0.01` estimate per request up front (before sending, because failed requests can still be billed) against a `$0.05` budget cap (`$0.03` planned for all three modes).
- Treats the cap as a local tripwire, not a billing guarantee. Actual spend depends on which model the router picks.
- Exits `0` if all three modes pass, `1` if any request or validation check fails or stops early, and `2` if `--confirm-live` is missing, `GMI_API_KEY` is unset, or configuration is invalid.

## Reference and troubleshooting

### Fallback behavior and timeouts

![Timeline diagram comparing pre-first-token automatic fallback and post-first-token AutorouteStreamError handling](docs/media/fallback-timeline.png)

Server-side fallback depends on whether you stream:

- **Streaming before the first token.** The router may try at most one backup model on a `5xx`, provider error, `429`, or a 10-second first-token timeout. `routing_metadata.selected_model` reports the model that actually answered.
- **Streaming after tokens start flowing.** No fallback occurs. On a mid-stream failure, the server emits an error event and closes the stream. `AutorouteClient.stream()` raises `AutorouteStreamError` with `partial_content` set to everything received so far.
- **Non-streaming (`stream: false`).** The router tries the primary model plus at most one backup on a `5xx`, provider error, or `429`, with a combined server timeout of 10 minutes.

`AutorouteClient` defaults to `timeout=120.0` seconds (`DEFAULT_TIMEOUT_SECONDS`), which is shorter than the router's 10-minute non-streaming fallback window. If your non-streaming workload needs the full server window, pass a higher timeout or a `(connect, read)` tuple:

```python
client = AutorouteClient(timeout=(10.0, 600.0))
```

### Authentication, headers, and client safeguards

- **Authorization.** Sends `Authorization: Bearer <api_key>` using `api_key=` or `GMI_API_KEY`.
- **Organization scoping.** Pass `AutorouteClient(organization_id="...")` to send `X-Organization-ID`.
- **Recommendation tracing.** Reads `X-Recommendation-ID` from responses as a fallback for `routing_metadata.recommendation_id` and attaches it to `AutorouteHTTPError.recommendation_id` when present (absent on auth and early validation errors).
- **Safety bounds.** Disables HTTP redirects (`allow_redirects=False`), caps error response reads at 64 KiB (`65_536` bytes), and scrubs `api_key` to `***` in `repr(client)` and client exception messages.

### Status codes and Python exceptions

HTTP status codes from `/autoroute`:

| Status | Meaning |
|---|---|
| `200` | Request succeeded |
| `401` | Missing or invalid `GMI_API_KEY` |
| `4xx` | Invalid request, such as missing or malformed `messages` |
| `5xx` | Routing or model generation failure |

Client exception hierarchy (all inherit from `AutorouteError`):

| Exception | Raised when | Useful attributes |
|---|---|---|
| `AutorouteHTTPError` | Endpoint returns any non-`200` HTTP status | `status_code`, `body`, `recommendation_id` |
| `AutorouteTransportError` | Connection, timeout, or response-read error before a stream starts | Standard exception message |
| `AutorouteProtocolError` | Malformed JSON, missing `message.content` or model identifier, or `application/json` returned for a streaming request | Standard exception message |
| `AutorouteStreamError` | Error event, transport failure, invalid UTF-8, or EOF before `[DONE]` during streaming | `partial_content` |

### Repository layout

```text
autoroute_client/       Typed client (client.py, models.py, sse.py, errors.py, py.typed)
examples/               Single-mode examples (_demo.py, route_cost.py, route_balanced.py, route_quality.py) + stream_metadata.py
scripts/verify_live.py  Guarded live smoke test for all three modes
tests/                  113 offline pytest tests against tests/mock_router.py
.github/workflows/      CI: ruff lint and format, mypy strict, pytest on Python 3.11, 3.12, and 3.13
```

### Offline development checks

Run the same checks that CI runs (zero external network calls):

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy autoroute_client examples scripts tests
pytest
```

## Resources

- [GMI Router overview](https://docs.gmicloud.ai/inference-engine/gmi-router/gmi-router-overview)
- [GMI Router playground](https://console.gmicloud.ai/user-console/ie/gmi-router/test-routing)
- [LLM Inference API reference](https://docs.gmicloud.ai/inference-engine/api-reference/llm-api-reference)
- [GMI Console](https://console.gmicloud.ai)

## License

MIT. See [LICENSE](LICENSE).
