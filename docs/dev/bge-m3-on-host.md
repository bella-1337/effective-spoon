# On-host BGE-M3

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

[← Back to the Dev environment](README.md). Run all commands from the repository root.

The optional `bge-m3` profile runs BGE-M3 embeddings on an NVIDIA GPU in the
stack host itself, served by Hugging Face Text Embeddings Inference (TEI). Only
`litellm-dev` uses it, as the `bge-m3` model behind the dev features that embed
text: the Qdrant semantic cache, the pgvector vector store, MCP tool filtering,
and Xberg auto-indexing. The dev prompts it reads never leave the host.

BGE-M3 used to run on the [remote GPU host](../../gpu-host/README.md), which now
serves only the Strands Decider for the Claude routers. Without this profile,
leave `BGE_M3_API_BASE` empty: the gateway then skips the embeddings capability
and every capability built on it, and everything else runs.

## Architecture

The [architecture diagrams](../../diagrams/README.md#architecture) show these
services and their networks.

| Service | Role | Networks | Data |
| --- | --- | --- | --- |
| `bge-m3-preflight` | One-shot check of the `bge-m3` settings; then hands the new model volume to the unprivileged user (UID 10001) | none | `bge-m3-models` (ownership only) |
| `bge-m3-download` | One-shot download of the pinned `BAAI/bge-m3` revision, without the ONNX export, using the Hugging Face client in the pinned prod LiteLLM image (the TEI image has no Python). On a failed Hugging Face check it keeps a complete local copy, so a restart does not depend on the hub | `bge-m3-download` (internet) | `bge-m3-models` |
| `bge-m3` | TEI serving `/v1/embeddings` on port 8080 from the local copy, offline (`HF_HUB_OFFLINE=1`) | `bge-m3-local` (internal) | `bge-m3-models`, read-only |

- `bge-m3` runs the `text-embeddings-inference:cuda-1.9.4` image, pinned by
  digest, which selects kernels for the installed NVIDIA GPU at start-up.
  It requires `BGE_M3_API_KEY` as a bearer token on every model route; only
  `/health`, `/ping`, `/metrics`, and `/docs` answer without it.
- `bge-m3-local` is an internal network shared only by `bge-m3`,
  `litellm-dev`, and `prometheus`, which scrapes the metrics. `litellm-prod`
  never joins it. `bge-m3` is not published on a host port or routed by
  Traefik, and it has no route to the internet. The maintenance contracts
  fail if any other service joins the network.
- `bge-m3-download` is the only service in the profile with internet access,
  and it never joins `bge-m3-local`.
- The download and the server share one model directory,
  `/models/bge-m3/<revision>`, set once in `x-bge-m3-model-dir` in
  `compose.optional.yml`. The download takes the revision from the directory
  name, so the server always reads exactly the files that were fetched.
- `litellm-dev` does not depend on `bge-m3`. Until it is healthy, or when it
  fails, only the requests that need an embedding fail.
- All three containers have a read-only root filesystem and no Linux
  capabilities beyond the preflight's one-time `CHOWN`; the download and the
  server run as UID 10001.
- TEI rejects inputs over 8,192 tokens (`--auto-truncate false`) instead of
  embedding a truncated prefix, which could produce false semantic-cache
  matches.

## Requirements

- An NVIDIA GPU that TEI supports, with enough free memory; see
  [GPU sizing](#gpu-sizing).
- The NVIDIA driver and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
  so Docker can pass the GPU to the container.
- A few GB of free disk for the model weights in the `bge-m3-models` volume,
  plus the TEI image.
- Host memory for the container's limit (`BGE_M3_MEMORY_LIMIT`, 8 GB by
  default) on top of the [dev host's own needs](host-budget.md).

Check the driver and the toolkit before you start:

```sh
nvidia-smi --query-gpu=name,driver_version,memory.total,compute_cap --format=csv
docker run --rm --gpus all ubuntu:24.04 nvidia-smi
```

## GPU sizing

No particular GPU is required. These are recommendations:

- **Memory.** Plan about 4 GiB of free GPU memory for BGE-M3 at the default
  `BGE_M3_MAX_BATCH_TOKENS=16384`; typical use is 2–3 GiB. TEI reserves nothing
  up front and grows to its working set. Raising `BGE_M3_MAX_BATCH_TOKENS`
  raises the peak roughly in proportion.
- **Sharing.** If another model, such as the optional `pii-assist` model, uses
  the same GPU, add its weights and KV cache to that figure and leave headroom.
- **Compatibility.** Check that TEI's
  [Docker images table](https://github.com/huggingface/text-embeddings-inference#docker-images)
  covers your GPU's architecture. The image has no arm64 build.
- **Measure.** The memory figures come from an earlier deployment on the remote
  GPU host. Watch `nvidia-smi` under your own load before you settle on a size.

The host also needs up to `BGE_M3_MEMORY_LIMIT` (8 GB) of RAM,
`BGE_M3_CPU_LIMIT` (2) CPUs, and a few GB of disk for the image and the weights.

## Set up

1. In `.env`, point `litellm-dev` at the on-host service and set a new key:

   ```sh
   BGE_M3_API_BASE=http://bge-m3:8080/v1
   BGE_M3_API_KEY=<output of: openssl rand -hex 32>
   ```

   The gateway refuses to start with any other non-empty `BGE_M3_API_BASE`. The
   gateway reaches TEI through LiteLLM's `hosted_vllm` provider, its generic
   OpenAI-compatible adapter.
2. In `.env.optional`, keep the defaults or adjust the [settings](#settings).
3. Check the configuration, then start the profile together with dev:

   ```sh
   docker compose --env-file .env --env-file .env.optional \
     --profile dev --profile bge-m3 config --quiet
   docker compose --env-file .env --env-file .env.optional \
     --profile dev --profile bge-m3 up -d
   ```

   The first start downloads the model and loads it onto the GPU, which can
   take several minutes.
4. If `litellm-dev` was already running without the profile, recreate it so it
   joins `bge-m3-local` and reads the new values:

   ```sh
   docker compose --env-file .env --env-file .env.optional \
     --profile dev --profile bge-m3 up -d --force-recreate --no-deps litellm-dev
   ```

`bge-m3-preflight` stops the profile with exit code 64 and names the setting
when `BGE_M3_API_BASE` is not `http://bge-m3:8080/v1`, the key is not 32 to 512
URL-safe characters, or the device id is invalid.

## Settings

Set these in `.env.optional`;
[Environment variables](environment-variables.md#optional-on-host-bge-m3-profile)
has the full reference.

| Variable | Default | Meaning |
| --- | --- | --- |
| `BGE_M3_GPU_DEVICE_ID` | `0` | One `nvidia-smi` index or GPU UUID |
| `BGE_M3_MAX_BATCH_TOKENS` | `16384` | Tokens TEI batches at once; GPU memory grows roughly in proportion |
| `BGE_M3_MAX_CLIENT_BATCH_SIZE` | `64` | Most inputs one request may embed |
| `BGE_M3_CPU_LIMIT` | `2` | Docker CPU count |
| `BGE_M3_MEMORY_LIMIT` | `8g` | Docker size |

[GPU sizing](#gpu-sizing) explains how `BGE_M3_MAX_BATCH_TOKENS` affects GPU
memory.

## Verify

```sh
docker compose --profile bge-m3 ps bge-m3
docker compose --env-file .env --env-file .env.optional --profile dev \
  exec litellm-dev python -c "import json, urllib.request; \
r = urllib.request.Request('http://bge-m3:8080/v1/embeddings', \
data=json.dumps({'model': 'bge-m3', 'input': 'hello'}).encode(), \
headers={'Authorization': 'Bearer ' + open('/run/secrets/BGE_M3_API_KEY').read().strip(), 'Content-Type': 'application/json'}); \
print(len(json.load(urllib.request.urlopen(r))['data'][0]['embedding']))"
```

The second command prints `1024`. The same request without the
`Authorization` header returns 401.

## Observe

| Signal | Where to look |
| --- | --- |
| Metrics | Prometheus scrapes TEI's `/metrics` as job `bge-m3` on `bge-m3-local`; for example `te_request_count{job="bge-m3"}` in Grafana Explore |
| Logs | Grafana Explore on Loki: `{compose_service="bge-m3"}` (JSON lines, no input text) |
| Download result | `docker compose --profile bge-m3 logs bge-m3-download` |

The **On-host BGE-M3 is unavailable** alert (`bge-m3-unavailable`) fires when
Prometheus cannot scrape `bge-m3` for 20 minutes. Without the profile the job
has no target and the alert stays quiet. GPU memory is not collected: there is
no NVIDIA DCGM exporter. Use `nvidia-smi` on the host.

## Operate

| Task | Command or action |
| --- | --- |
| Logs | `docker compose --profile bge-m3 logs --tail=100 bge-m3` |
| Change a setting | Edit `.env.optional`, then `docker compose --env-file .env --env-file .env.optional --profile bge-m3 up -d bge-m3`. |
| Stop BGE-M3 | `docker compose --profile bge-m3 stop bge-m3`. Only the embedding features fail until it is back. |
| Rotate the key | Set a new `BGE_M3_API_KEY` in `.env`, recreate `bge-m3`, then recreate `litellm-dev`. |
| Upgrade the model | Change the revision at the end of `x-bge-m3-model-dir` in `compose.optional.yml` to another 40-character `BAAI/bge-m3` commit, update [component versions](../component-versions.md), and start the profile; the old directory stays in the volume until you remove it. Keep the 1,024 dimensions, or rebuild the pgvector and Qdrant data. |
| Upgrade TEI | Change the image digest, update [component versions](../component-versions.md) and the [licence register](../third-party-licences.md), and repeat [Verify](#verify). |

## Troubleshooting

- **`bge-m3-download` exits with "is incomplete" or "Could not download".**
  The host cannot reach huggingface.co, or the revision does not hold
  `config.json`, `tokenizer.json`, and either `model.safetensors` or
  `pytorch_model.bin`. Check outbound HTTPS from the host and the revision.
- **`bge-m3` does not start: no GPU or `could not select device driver`.**
  The NVIDIA Container Toolkit is missing or `BGE_M3_GPU_DEVICE_ID` names a
  card that does not exist; run the checks in [Requirements](#requirements).
- **TEI exits with a write error under `/etc/ld.so.conf.d`.** Some container
  runtimes mount the driver under `/usr/local/nvidia`, and TEI's entrypoint
  then updates the linker cache, which the read-only root filesystem refuses.
  Use the standard NVIDIA Container Toolkit, which injects the driver
  libraries without that step.
- **401 from `bge-m3`.** `litellm-dev` and `bge-m3` read different keys;
  recreate both after changing `BGE_M3_API_KEY`.
- Certificates are not involved: the gateway reaches `bge-m3` over plain HTTP
  on the internal network, and `GPU_HOST_CA_BUNDLE` is only for the remote GPU
  host.

## Not verified

- No run on a GPU in this repository's checks: start-up, peak memory, and
  latency are unmeasured. The TEI image has no
  arm64 build, so it was not started on the development machine either.
- The file list of the pinned revision (`5617a9f61b028005a4858fdac845db406aefb181`)
  could not be re-checked, because huggingface.co was unreachable when the
  profile was written. The [licence register](../third-party-licences.md#models)
  records that it ships `pytorch_model.bin` rather than safetensors. TEI loads
  `model.safetensors` when present and otherwise falls back to the slower
  `pytorch_model.bin`; the download accepts either.
