# Data sovereignty and regional models

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This stack is a region-locked AI gateway. You choose one data-sovereignty region
and then choose which models to serve from it. Prompts and responses are then
processed only by provider locations inside that region. Everything else in the
stack (LiteLLM, PostgreSQL, Prometheus, Grafana, Loki, Presidio, and the GPU
host) runs on infrastructure you operate.

## How it works

1. `DATA_SOVEREIGNTY_REGION` in `.env` names the region. It is required.
2. Each cloud provider has its own optional model list in `.env`. No model is
   required: if every list is empty, the gateways start with no cloud models
   and serve only the self-hosted ones (`strands-decider`, plus `bge-m3` and the mock
   `test-model` in development).
3. Both gateways start through `litellm/modules/prepare_runtime_config.py`. It
   calls `litellm/modules/sovereign_models.py`, which turns the lists into
   LiteLLM model entries and adds them to the static model list of the
   gateway's profile config (`litellm/config.prod.yaml` or
   `litellm/config.dev.yaml`, each layered on `litellm/config.base.yaml`).
4. The launcher refuses to start the gateway, and logs the reason, if a
   configured provider has a missing credential, or if its location could
   process a prompt outside the region. It never writes secret values into the
   runtime config, only `os.environ/` references.

The startup log names the region and every model it wired:

```text
Data sovereignty region: eu; provider models: claude-sonnet-5-5, gpt-5.5, gemini-3.5-flash
```

After changing any variable below, recreate both gateways:

```sh
docker compose up -d --force-recreate litellm-prod litellm-dev
```

## Regions and allowed locations

The region table lives in `REGION_POLICIES` in
`litellm/modules/sovereign_models.py`. Adding a region means adding one entry
there, with locations confirmed from each provider's residency documentation.

| Region | Bedrock profile and source Regions | Azure OpenAI resource regions | Vertex AI locations |
| --- | --- | --- | --- |
| `eu`: EU member states | `eu.` profile from `eu-central-1`, `eu-north-1`, `eu-south-1`, `eu-south-2`, `eu-west-1`, or `eu-west-3` | `francecentral`, `germanywestcentral`, `italynorth`, `northeurope`, `polandcentral`, `spaincentral`, `swedencentral`, `westeurope` | `eu` multi-region, or `europe-central2`, `europe-north1`, `europe-north2`, `europe-southwest1`, `europe-west1`, `europe-west3`, `europe-west4`, `europe-west8`, `europe-west9`, `europe-west10`, `europe-west12` |
| `us`: United States | `us.` profile from `us-east-1`, `us-east-2`, `us-west-1`, or `us-west-2` | `centralus`, `eastus`, `eastus2`, `northcentralus`, `southcentralus`, `westus`, `westus2`, `westus3` | `us` multi-region, or `us-central1`, `us-east1`, `us-east4`, `us-east5`, `us-south1`, `us-west1` to `us-west4` |

Locations are left out when they would leave the region. For example, the
Bedrock `eu.` profile called from `eu-west-2` (London) or `eu-central-2`
(Zurich) can route to those non-EU Regions. A `global.` Bedrock profile or the
Vertex AI `global` endpoint can route anywhere, and an Azure `GlobalStandard`
deployment can process anywhere.

## Configure the providers

Every list is comma-separated. By default, the public model name clients use is
derived from the ID. Write `name=ID` to choose a different name. Names must be
unique across providers and must not be `strands-decider`, `bge-m3`, `test-model`,
`claude-router`, `claude-router-high-complexity`, or
`claude-router-max-complexity`.

### Amazon Bedrock

```sh
BEDROCK_MODELS=anthropic.claude-opus-5-5,anthropic.claude-sonnet-5-5,anthropic.claude-haiku-5-5
BEDROCK_AWS_REGION=eu-central-1
BEDROCK_ACCESS_KEY_ID=...
BEDROCK_SECRET_ACCESS_KEY=...
```

Give model IDs without a routing prefix. The launcher adds the region's
geographic inference profile, so `anthropic.claude-sonnet-5-5` becomes
`bedrock/converse/eu.anthropic.claude-sonnet-5-5` and is served as
`claude-sonnet-5-5`. An ID that already starts with `eu.`, `us.`, or `global.`
is rejected. Check where a profile routes from your source Region:

```sh
aws bedrock get-inference-profile --region eu-central-1 \
  --inference-profile-identifier eu.anthropic.claude-sonnet-5-5 \
  --query 'models[].modelArn'
```

Provider-side controls:

- Use a dedicated IAM user whose policy allows only `bedrock:InvokeModel` and
  `bedrock:InvokeModelWithResponseStream` on the profiles and their foundation
  models in the destination Regions.
- Add an SCP that denies Bedrock outside the region.
- Enable model access in the source Region.
- If you turn on invocation logging, keep it in a bucket inside the region.

### Azure OpenAI

```sh
AZURE_OPENAI_DEPLOYMENTS=gpt-5.5,gpt-5.4-mini
AZURE_OPENAI_REGION=swedencentral
AZURE_OPENAI_API_BASE=https://<resource>.openai.azure.com
AZURE_OPENAI_API_KEY=...
```

List deployment names exactly as they appear on the resource.
`AZURE_OPENAI_REGION` declares the resource's region, and the launcher checks
it against the region table. The endpoint does not reveal the region, so keep
the declaration accurate. Create every deployment as `DataZoneStandard` (EU or
US data zone) or `Standard` (regional), and block `GlobalStandard` with Azure
Policy. Apply for modified abuse monitoring if prompts must not be kept for
abuse review. Spend is priced from the deployment name, so name each deployment
after its model.

### Google Vertex AI

```sh
VERTEX_MODELS=gemini-4-argon,gemini-3.5-flash
VERTEX_LOCATION=eu
VERTEX_PROJECT=<project-id>
VERTEX_CREDENTIALS_FILE=vertex-service-account.json
```

`VERTEX_CREDENTIALS_FILE` is a file name, not a path, inside
`PROVIDER_SECRETS_DIR` (default `./litellm/provider-secrets`, ignored by Git). That
directory is mounted read-only at `/app/secrets`. The launcher fails if the
file is missing. The development gateway runs as UID 65532, so make the key
readable by it:

```sh
chown 65532:65532 litellm/provider-secrets/vertex-service-account.json
chmod 0400 litellm/provider-secrets/vertex-service-account.json
```

Provider-side controls:

- Grant the service account only `roles/aiplatform.user`.
- Set the `constraints/gcp.resourceLocations` organization policy to the
  region.
- Keep data logging and caching off unless they are documented.

Check that each model is offered in your chosen location; the `eu` and `us`
multi-regions offer the most models.

## Claude routers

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

### Compare classifiers on your prompts

Before choosing between LiteLLM's heuristic, its trained `heuristic_v2`
predictor, and the Strands Decider, measure them on your own prompts. No
published benchmark compares them for tier routing.
`./scripts/maintenance.py coding-router-compare` classifies a labelled prompt
file with each of them. It runs inside the pinned prod LiteLLM image, with
the same code, tier descriptions, timeout, and heuristic fallback as the
gateways.

#### Prepare labelled prompts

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

#### Run the comparison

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

#### Read the results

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

## Verify a deployment

1. Read the region and the model list in the gateway log:

   ```sh
   docker compose logs litellm-prod | grep "Data sovereignty region"
   ```

2. List the served models: `curl -H "Authorization: Bearer $LITELLM_MASTER_KEY"
   "https://$LITELLM_PROD_HOST/v1/models"`.
3. Run the static check, which fails if a static config contains a cloud model
   or the region lock is bypassed:

   ```sh
   ./scripts/maintenance.py upgrade check --candidate-image <pinned image>
   ```

## What this does not cover

The optional `pii-assist` model is not a provider model: it detects personal
data before masking, so it reads prompts unmasked. `prepare_runtime_config.py`
therefore accepts its vLLM server only on `host.docker.internal`, a Compose
service, or a private address, requires that server's API key, and refuses to
start the gateway otherwise. See
[Local-model assist](presidio-guardrails.md#local-model-assist).

The optional Open WebUI (`openwebui` profile) offers only the models of the
production gateway that its virtual key allows, so its requests pass the same
region lock. Its own features run on the host: document embedding and speech
recognition use the models bundled in its image, and `OFFLINE_MODE` stops
update checks and model downloads. Its web search sends queries to the
stack's SearXNG, which forwards them to public search engines as the gateway's
`searxng-search` tool does; it does not pass through LiteLLM. Its Xberg
extraction tool goes through the gateway, and uploaded files are extracted on
the host by `openwebui-xberg`. An Open WebUI administrator can
still add another model connection, tool server, or search engine in the Admin
Panel, which would bypass the gateway. Restrict Open WebUI administrator
accounts as you restrict the LiteLLM master key. See
[Open WebUI](open-webui.md#tools).

The region lock checks only the models wired from the environment at startup.
Both configs set `store_model_in_db: true`, so an administrator can still add a
model through the LiteLLM admin UI or the `/model/new` API, and that model is
not checked. Restrict the master key and admin roles accordingly.

The region lock controls where a provider processes requests. On its own, it
does not establish legal data sovereignty. AWS, Microsoft, and Google are
US-headquartered, and each provider's retention, abuse-monitoring, and support
access terms still apply. Before you send personal data, confirm each account's
settings and data processing agreement. For the EU, also assess any remaining
third-country access risk. See
[EU technical controls](eu-technical-controls.md).
