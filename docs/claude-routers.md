# Claude routers

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Commands that use hostname variables such as `$LITELLM_DEV_HOST` expect them
to be loaded first with `eval "$(python3 scripts/maintenance.py env)"`;
see [Public hostnames and `STACK_DOMAIN`](getting-started.md#public-hostnames-and-stack_domain).

## How the routers work

Three complexity routers choose a model for each request. Each classifies the
request into a tier (SIMPLE, MEDIUM, COMPLEX, or REASONING) and sends it to a
model for that tier. They differ only in the models their tiers use, so a
client picks how much capability, and cost, a task may use:

| Router | For | Exists when |
| --- | --- | --- |
| `claude-router` | Everyday coding, at the lowest cost | `CLAUDE_ROUTER_DEFAULT_MODEL` is set |
| `claude-router-high-complexity` | Larger changes that need deeper thinking | `CLAUDE_ROUTER_HIGH_COMPLEXITY_DEFAULT_MODEL` is set |
| `claude-router-max-complexity` | The hardest work, where Opus is worth its price | `CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL` is set |

A router's tier left empty uses that router's default model. Every model a
tier names must be a configured provider model or effort variant, so routing
only ever chooses between models that passed the region check. The
classifier, keyword, and flag settings (`CLAUDE_ROUTER_CLASSIFIER`,
`CLAUDE_ROUTER_<TIER>_KEYWORDS`, `CLAUDE_ROUTER_ADAPTIVE`, and so on) apply to
every enabled router.

How each request is routed:

1. **Keywords.** A prompt containing a word from `CLAUDE_ROUTER_<TIER>_KEYWORDS`
   goes straight to that tier, with no classification. If several tiers match,
   the highest wins.
2. **Classification.** The Strands Decider v2 E4B classifies the prompt on
   the remote GPU host ([`gpu-host/`](../gpu-host/README.md)), your own
   hardware, reached over TLS with a bearer key. With
   `CLAUDE_ROUTER_CLASSIFIER=heuristic`, or when `STRANDS_DECIDER_API_BASE` is
   empty because no GPU host is connected, LiteLLM scores it locally instead,
   with no model call, so the prompt never leaves the stack host. If the
   Decider fails or takes longer than `CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS`
   (default 3000), the request is scored locally.
3. **Choosing a model in the tier.** A tier that lists several models picks one
   at random. With `CLAUDE_ROUTER_ADAPTIVE=true`, it learns from results which
   model works best, and stores what it learns in the gateway's PostgreSQL
   database.
4. **Keeping a conversation together.** Clients that send a `session_id` keep
   each tier on the same model and deployment, which helps provider prompt
   caches. `CLAUDE_ROUTER_SESSION_AFFINITY=true` goes further: the whole
   conversation stays on the model its first turn chose, with no
   reclassification. Keywords then apply only to a conversation's first turn.
   A user can still move a pinned conversation up one tier by including
   `LITELLM ESCALATE` in a message.
5. **Requests a model cannot take.** A prompt larger than every model in its
   tier moves to the lowest tier with a model that fits. An image sent to a
   text-only model moves to a higher tier with a model that accepts images.

`CLAUDE_ROUTER_STALL_ESCALATION=true` moves an agent task up one tier when its
recent tool calls keep repeating or failing. It needs every turn classified, so
it cannot be combined with `CLAUDE_ROUTER_SESSION_AFFINITY`.

The router itself is beta in LiteLLM, and its settings can change between
releases. `./scripts/maintenance.py upgrade check` starts the candidate image
with tier pools, keywords, adaptive selection, and session affinity enabled, so
an upgrade that drops one of them fails the check.

### The Strands Decider

Both LiteLLM profiles register a remote Strands Decider v2 E4B deployment
(`strands-decider`, LiteLLM's native `strands_decider` provider) as a
Decisions model. The `claude-router`, `claude-router-high-complexity`, and
`claude-router-max-complexity` Auto Routers send only the classification
request to the Decider, then send the request to the model that router
configures for its tier (for example `CLAUDE_ROUTER_REASONING_MODEL` or
`CLAUDE_ROUTER_MAX_COMPLEXITY_REASONING_MODEL`). When the Decider is
unavailable or slow, LiteLLM scores the request locally, as in step 2 above.
Embeddings never pass through the Decider: BGE-M3 runs on the stack host.

LiteLLM remains the only client-facing authentication, policy, guardrail,
provider, spend, and observability boundary. The remote listener uses a separate
bearer credential, TLS 1.2+, and a narrow route allowlist. Neither endpoint logs
prompt content by default.

## Configure the routers

Router settings live in `.env`; the
[environment variable reference](environment-variables.md) lists them. Every
model a router names must first pass the region check described in
[Data sovereignty and regional models](data-sovereignty.md#claude-routers).

### Effort variants

On current Claude models, thinking is adaptive and its depth is set by an
effort level (`low`, `medium`, `high`, `xhigh`, or `max`). `MODEL_EFFORT_VARIANTS`
adds a configured model again under a new name at a fixed effort, written
`variant-name=model-name:effort`. The variant copies the model's
region-checked settings and adds only LiteLLM's `reasoning_effort`, which
LiteLLM sends as adaptive thinking with that effort. This lets a router use
Sonnet with deeper thinking for reasoning instead of the more expensive Opus.

### Cost-effective example

With Haiku 5.5, Sonnet 5.5, and Opus 5.5 on Bedrock (list prices per million
input and output tokens: Haiku $0.10 and $0.50, Sonnet $2 and $10, Opus $4 and
$20), only the max-complexity router uses Opus:

```sh
BEDROCK_MODELS=anthropic.claude-haiku-5-5,anthropic.claude-sonnet-5-5,anthropic.claude-opus-5-5
MODEL_EFFORT_VARIANTS=sonnet-medium=claude-sonnet-5-5:medium,sonnet-high=claude-sonnet-5-5:high,sonnet-xhigh=claude-sonnet-5-5:xhigh,opus-high=claude-opus-5-5:high,opus-xhigh=claude-opus-5-5:xhigh

CLAUDE_ROUTER_DEFAULT_MODEL=sonnet-medium
CLAUDE_ROUTER_SIMPLE_MODEL=claude-haiku-5-5
CLAUDE_ROUTER_MEDIUM_MODEL=claude-haiku-5-5
CLAUDE_ROUTER_COMPLEX_MODEL=sonnet-medium
CLAUDE_ROUTER_REASONING_MODEL=sonnet-high

CLAUDE_ROUTER_HIGH_COMPLEXITY_DEFAULT_MODEL=sonnet-high
CLAUDE_ROUTER_HIGH_COMPLEXITY_SIMPLE_MODEL=claude-haiku-5-5
CLAUDE_ROUTER_HIGH_COMPLEXITY_MEDIUM_MODEL=sonnet-medium
CLAUDE_ROUTER_HIGH_COMPLEXITY_COMPLEX_MODEL=sonnet-high
CLAUDE_ROUTER_HIGH_COMPLEXITY_REASONING_MODEL=sonnet-xhigh

CLAUDE_ROUTER_MAX_COMPLEXITY_DEFAULT_MODEL=opus-high
CLAUDE_ROUTER_MAX_COMPLEXITY_SIMPLE_MODEL=sonnet-medium
CLAUDE_ROUTER_MAX_COMPLEXITY_MEDIUM_MODEL=sonnet-high
CLAUDE_ROUTER_MAX_COMPLEXITY_COMPLEX_MODEL=opus-high
CLAUDE_ROUTER_MAX_COMPLEXITY_REASONING_MODEL=opus-xhigh

CLAUDE_ROUTER_REASONING_KEYWORDS=architecture,design a system
CLAUDE_ROUTER_SESSION_AFFINITY=true
```

| Tier | `claude-router` | `claude-router-high-complexity` | `claude-router-max-complexity` |
| --- | --- | --- | --- |
| SIMPLE | Haiku | Haiku | Sonnet, medium effort |
| MEDIUM | Haiku | Sonnet, medium effort | Sonnet, high effort |
| COMPLEX | Sonnet, medium effort | Sonnet, high effort | Opus, high effort |
| REASONING | Sonnet, high effort | Sonnet, xhigh effort | Opus, xhigh effort |

Bedrock and Vertex AI set their own prices; check them for your region.

## Connect the Strands Decider

Deploy the Decider on the separate NVIDIA GPU host before starting this stack,
with the [`gpu-host/`](../gpu-host/README.md) Compose project. It needs Docker
Compose, one CUDA-capable GPU that meets the
[GPU recommendations](hardware-sizing.md#gpu-recommendations), `mkcert`, a DNS name
that resolves to the host, a random API key of at least 32 characters, and the
40-character model revision to pin:

```sh
cd gpu-host
install -m 600 .env.example .env   # set the server name, key, and model revision
./deploy.py
```

The Decider runs from an image this repository builds on a base pinned by
digest, with a hash-locked `strands-decider[cuda]==0.4.0`. The weights are
downloaded once at the pinned revision and served offline. The Decider server
has no authentication of its own, so an unprivileged Nginx TLS proxy publishes
only `POST /v1/systemone` and `GET /health` on port 8443 and requires the
bearer key on every decision. Restrict the port at the firewall to the LiteLLM
hosts. Copy the endpoint and the same secret to `STRANDS_DECIDER_API_BASE` and
`STRANDS_DECIDER_API_KEY` in this stack's `.env`. Left empty, the gateways
register no `strands-decider` model and the Claude routers use LiteLLM's local
heuristic. A leftover `D3_DECISION_API_BASE` stops the gateway with a message
naming the new settings.

Then connect this stack to it: build the CA bundle, set
`STRANDS_DECIDER_API_BASE`, `STRANDS_DECIDER_API_KEY`, and
`GPU_HOST_CA_BUNDLE`, and create the DNS record, as in
[Optional: connect the remote GPU host](getting-started.md#optional-connect-the-remote-gpu-host).

### Why the CA bundle holds the public roots

`./scripts/maintenance.py generate gpu-ca-bundle` joins the operating system's
public roots with the GPU host's mkcert CA in
`traefik/certs/gpu-host-ca-bundle.pem`, which `GPU_HOST_CA_BUNDLE` mounts into
both LiteLLM containers as `SSL_CERT_FILE`. LiteLLM verifies the Decider and
every completion provider against it, so it must contain the public roots as
well; a bundle holding only the mkcert CA would break the cloud model
providers. Because mkcert CAs carry no name constraints, the CA's private key
can impersonate any server to LiteLLM; protect it as described in the
[GPU host guide](../gpu-host/README.md).

## Call a router

To use the routers from the Claude Code extension, with a key per project
folder, see [Claude Code in VS Code](claude-code-vscode.md). To set them for
every Claude Code session on a machine, see
[Claude Code managed settings](claude-code-managed-settings.md).

Start the stack and call the router through the normal LiteLLM hostname and
credential:

```sh
docker compose --profile dev up -d
```

```sh
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/chat/completions" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-router",
    "messages": [{
      "role": "user",
      "content": "Analyze this architecture and compare its tradeoffs."
    }],
    "temperature": 0
  }'
```

Validate the Decider's tier accuracy on
representative internal prompts before relying on cost savings; see
[Compare classifiers on your prompts](#compare-classifiers-on-your-prompts).

## Compare classifiers on your prompts

Before choosing between LiteLLM's heuristic, its trained `heuristic_v2`
predictor, and the Strands Decider, measure them on your own prompts. No
published benchmark compares them for tier routing.
`./scripts/maintenance.py coding-router-compare` classifies a labelled prompt
file with each of them. It runs inside the pinned prod LiteLLM image, with
the same code, tier descriptions, timeout, and heuristic fallback as the
gateways.

### Prepare labelled prompts

Spend logs do not store prompts, so collect a sample yourself, following
your data-protection policy, and label each prompt with the tier it should
get. Aim for a few hundred prompts that match your real traffic, including
long agent requests with their system prompts. Keep the file outside the
repository with mode `0600`; the script refuses a file that other users can
read.

```json
{"id": "add-endpoint", "prompt": "Add a paginated GET /orders endpoint with tests.", "system_prompt": "You are a coding agent.", "expected_tier": "COMPLEX"}
{"id": "split-monolith", "prompt": "Plan how to split this monolith into services.", "expected_tier": "REASONING", "acceptable_tiers": ["COMPLEX"]}
```

`expected_tier` is one of `SIMPLE`, `MEDIUM`, `COMPLEX`, or `REASONING`.
`id`, `system_prompt`, and `acceptable_tiers` are optional. A full example is
in `scripts/tests/fixtures/coding-router-eval.example.jsonl`.

### Run the comparison

The heuristics alone need no GPU and no network; the classifier container then
runs with no network at all:

```sh
./scripts/maintenance.py coding-router-compare --prompts ~/router-eval.jsonl
```

With the GPU host running, add the Strands Decider:

```sh
./scripts/maintenance.py coding-router-compare --prompts ~/router-eval.jsonl \
  --decider strands-decider=strands-decider-E4B-gemma4-v2-2611@https://<DECIDER_SERVER_NAME>:8443 \
  --report ~/router-eval-decider.json
```

`--decider` is `NAME=MODEL@URL`, with a base URL without credentials or a
path; repeat it to compare several endpoints. The script reads
`STRANDS_DECIDER_API_KEY` from the environment or `.env` and passes it to the
container through its environment, never on the command line. With
`--decider`, the container uses Docker's default bridge network so it can
reach the GPU host; `--network` overrides that. To trust the GPU host's mkcert
certificate, it mounts `GPU_HOST_CA_BUNDLE`, or the file named by
`--ca-bundle`, read-only and points `SSL_CERT_FILE` at it, as the gateways do;
build the bundle with `./scripts/maintenance.py generate gpu-ca-bundle`. The
container has no capabilities, a read-only root filesystem, and an
unprivileged user. Output and the optional `--report` file hold prompt ids and
tiers only.

### Read the results

| Column | Meaning |
| --- | --- |
| Exact | Chose the labelled tier |
| Accept | Chose the labelled tier or one of `acceptable_tiers` |
| Under | Chose a lower tier: a weaker model answers, a quality risk |
| Over | Chose a higher tier: a more expensive model answers |
| Errors | The classifier raised an error instead of choosing |

For each Decider endpoint the script also reports how many prompts the Decider
answered itself and how many of those matched the label (`decider_answered`
and `decider_answered_exact` in the report), how many fell back to the
heuristic and why, and the median and 95th percentile latency. A rejected
request shows as `classifier_error`; a slow answer as `timeout`. Run again with
a larger `--timeout-ms` to see the Decider's own choices without timeouts. The
confusion tables show which tiers each classifier mixes up.

The comparison measures tier choice against your labels, not the quality or
cost of the final answers. It calls the Decider with LiteLLM's own HTTP client
and request, not through the gateway's model list, so it does not test the
gateway's connection to the Decider.
