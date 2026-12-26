# Remote GPU host stack

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

This folder deploys the routing-decision model the LiteLLM stack calls on a
separate GPU host:

| Service | Engine | Model | Endpoint | Used by |
| --- | --- | --- | --- | --- |
| `decider` | Strands Decider server (`strands-decider serve`), built here | `StrandsAgents/strands-decider-E4B-gemma4-v2-2611` (Strands Decider v2 E4B, Gemma 4 base) | `https://<DECIDER_SERVER_NAME>:8443` | `litellm-prod` and `litellm-dev` (`claude-router`) |

It is reachable only through the `tls` Nginx proxy, which presents a
certificate issued by this host's dedicated mkcert CA, publishes only
`POST /v1/systemone` and `GET /health`, and requires the bearer key
`DECIDER_API_KEY` on both. The proxy accepts TLS 1.2 (forward-secret AEAD
suites) and 1.3. This is a separate Compose project from the main stack and
never runs on the LiteLLM hosts.

BGE-M3, which this host used to serve, now runs on the stack host in the main
stack's optional `bge-m3` profile; see [On-host BGE-M3](../docs/dev/bge-m3-on-host.md).
D3-mini is no longer deployed anywhere.

## Engine choice

- **A repository-built image.** Strands Labs publishes the model server only as
  the `strands-decider` Python package; there is no official container image.
  [`decider/Dockerfile`](decider/Dockerfile) installs it on a digest-pinned
  `python:3.11-slim-bookworm` from the hash-locked
  [`decider/requirements.txt`](decider/requirements.txt): `strands-decider[cuda]`
  0.4.0 with CUDA 13.0 PyTorch wheels. Only wheels are accepted, so no compiler
  runs or stays in the image, and pip refuses any file whose hash is not in the
  lock. Compose builds it (`pull_policy: build`), so the image name is never
  pulled from a registry.
- **Not vLLM.** Strands Decider is not a generative model: it reads one
  hidden state per question through its own token-readout head and returns
  probabilities, in one forward pass. vLLM and the other OpenAI-compatible
  engines do not serve that head or the `/v1/systemone` API; the package's own
  server does.
- **Weights are not in the image.** The one-shot `decider-download` service, the
  only one with internet access, downloads the checkpoint at the commit in
  `DECIDER_MODEL_REVISION` into `state/decider/hf`. A v2 checkpoint carries its
  own tokenizer, image processor, and full weights; the Gemma 4 base is named in
  its `decision_config.json` provenance but is not downloaded. The `decider`
  service then serves the cached files with `HF_HUB_OFFLINE=1`, a read-only
  cache mount, and no route to the internet.
- **The key is enforced by the proxy.** The Strands Decider server has no
  authentication. `deploy.py` renders the bearer check into
  `state/nginx/auth.conf` (mode `0600`), and the proxy answers `401` without the
  exact key, compares it case-sensitively, and strips the `Authorization` header
  before forwarding. The model server listens only on an internal Docker network
  that the proxy alone joins.

## GPU memory

To choose a GPU, see the
[GPU recommendations](../docs/hardware-sizing.md#gpu-recommendations). The model
loads in bfloat16; run nothing else on its GPU. `DECIDER_MAX_CONCURRENCY` (default 1) caps
the requests that run on the GPU at once, and the rest queue for up to
`DECIDER_QUEUE_TIMEOUT` seconds before an HTTP 503. Raise the concurrency only
after watching `nvidia-smi` under real traffic: each running request holds its
own state, up to 32,768 tokens, on the GPU.

`DECIDER_MEMORY_LIMIT` (default `40g`) bounds host memory while the weights
load before moving to the GPU.

Host sizing: 16 CPU cores, 64 GB RAM, 200 GB NVMe for the image and model
cache, NVIDIA driver 580 or newer, Docker Engine with the Compose plugin, and the
NVIDIA Container Toolkit. The image uses CUDA 13.0, which needs that driver and
does not support Pascal, Volta, or older GPUs. Check the host with:

```sh
nvidia-smi --query-gpu=name,driver_version --format=csv
```

## Deploy

On the GPU host, from a checkout of this repository:

```sh
cd gpu-host
install -m 600 .env.example .env
# Set DECIDER_SERVER_NAME, a random key, and the model commit to serve:
#   DECIDER_API_KEY=$(openssl rand -hex 32)
#   DECIDER_MODEL_REVISION=<40-character commit hash; see .env.example>
./deploy.py
```

`deploy.py` is a [uv script](https://docs.astral.sh/uv/guides/scripts/): run
it as `./deploy.py` or `uv run deploy.py`, and uv provides Python 3.9 or newer.
It also needs Docker, `curl`, `openssl`, and
[`mkcert`](https://github.com/FiloSottile/mkcert). It:

1. validates `.env` (private file permissions, a URL-safe key of at least 32
   characters, a full 40-character commit hash, hostnames, ports, sizes) and
   warns about settings of the removed D3-mini and BGE-M3 services;
2. renders `state/` with mode `0700`/`0600`: the proxy's bearer check, the
   probe header, and the optional `HF_TOKEN` for the download, so no key
   appears on a command line;
3. issues the TLS certificate for `DECIDER_SERVER_NAME` and any
   `TLS_EXTRA_NAMES` from a dedicated mkcert CA in `state/mkcert/`. mkcert
   creates that CA on first use and never installs it in this host's trust
   store. The certificate is re-issued only when the names change, it expires
   within `TLS_RENEW_BEFORE_DAYS`, or it no longer verifies against the CA;
4. builds the image, starts the Compose project (the download runs first and
   is skipped file by file when the cache already holds the commit), removes
   the containers of services this file no longer defines, and restarts the
   proxy when the certificate or the key changed;
5. succeeds only after the endpoint verifies against the mkcert CA, answers
   `401` to a request without the key, with a wrong key, and to an
   unauthenticated health check, hides `/invocations`, and returns a
   probability for a real yes-or-no question.

The first deployment downloads the checkpoint and the CUDA PyTorch wheels,
tens of gigabytes in all, and needs Hugging Face, PyPI, and the PyTorch index
reachable from this host. Later runs need only Docker Hub, to check the base
image digest, and Hugging Face, to confirm the cached commit.

`./deploy.py --render-only` validates and renders without building or starting
anything. Each run also appends its output, with timestamps and levels, to the
private `state/logs/deploy.log` (rotated at 5 MiB, five old files kept) for
later review; set `MAINTENANCE_FILE_LOGGING=false` to keep it on the console
only. Run Compose commands with both environment files:

```sh
docker compose --env-file .env --env-file state/compose.env ps
docker compose --env-file .env --env-file state/compose.env logs -f decider
docker compose --env-file .env --env-file state/compose.env down
```

### Upgrade from the D3-mini and BGE-M3 deployment

Replace the old `.env` settings (`D3_*`, `BGE_M3_*`) with the `DECIDER_*` ones
from `.env.example`, then run `./deploy.py`. It removes the old `d3-mini` and
`bge-m3` containers. Their keys and model caches stay in `state/d3`,
`state/bge-m3`, and the old `*.header` and `bge-m3.env` files until you delete
them; `deploy.py` lists them. Then reconfigure the LiteLLM hosts as below and
move BGE-M3 to the stack host.

## Trust the CA on the LiteLLM hosts

The LiteLLM stack runs without this host when these settings are empty; see
[Getting started](../docs/getting-started.md#optional-connect-the-remote-gpu-host).
Once connected, LiteLLM verifies the endpoint, and every completion provider,
against the one bundle named by `SSL_CERT_FILE` in its containers. On each
LiteLLM host:

1. Copy `gpu-host/state/mkcert/rootCA.pem` from the GPU host. It is the public
   CA certificate only. **Never copy `rootCA-key.pem`**; it stays on the GPU
   host.
2. From the repository root, build the bundle of the operating system's public
   roots plus that CA:

   ```sh
   ./scripts/maintenance.py generate gpu-ca-bundle --root-ca /path/to/rootCA.pem
   ```

   It refuses a file that contains a private key or is not a CA certificate, and
   writes `traefik/certs/gpu-host-ca-bundle.pem` (ignored by Git). Pass
   `--public-roots` if the host has no standard root bundle.
3. Create a DNS record pointing `DECIDER_SERVER_NAME` at the GPU host's private
   IP. The LiteLLM containers resolve names through DNS; the LiteLLM host's
   `/etc/hosts` is not visible inside them. Then set:

| Variable | Value | Hosts |
| --- | --- | --- |
| `GPU_HOST_CA_BUNDLE` | `./traefik/certs/gpu-host-ca-bundle.pem` | prod and dev |
| `STRANDS_DECIDER_API_BASE` | `https://<DECIDER_SERVER_NAME>:<DECIDER_PUBLIC_PORT>` | prod and dev |
| `STRANDS_DECIDER_API_KEY` | `DECIDER_API_KEY` | prod and dev |

4. Recreate the proxies: `docker compose --profile prod --profile dev up -d
   --force-recreate litellm-prod litellm-dev`.

Leaf certificate renewals need no change on the LiteLLM hosts. Rebuild the
bundle only when the CA changes.

## Rotate the key

1. Set a new `DECIDER_API_KEY` in `.env` and run `./deploy.py`. It re-renders
   `state/nginx/auth.conf` and restarts the proxy; the old key stops working at
   once.
2. Set the same value as `STRANDS_DECIDER_API_KEY` on both LiteLLM hosts and
   recreate the proxies. Until then their routing decisions fail and fall back
   to the heuristic classifier.

## Upgrade the model or the server

- **A newer checkpoint commit:** review the model card and history, set
  `DECIDER_MODEL_REVISION` to the new commit, and run `./deploy.py`. The old
  snapshot stays in `state/decider/hf` until you remove it with
  `hf cache` tools or delete the folder.
- **A newer `strands-decider` release or PyTorch:** edit
  `decider/requirements.in`, regenerate the lock from `gpu-host/decider/`, and
  update the image tag and version label in `compose.yml` to the new package
  version:

  ```sh
  uv pip compile requirements.in --python-platform x86_64-manylinux_2_28 \
    --python-version 3.11 --torch-backend cu130 --generate-hashes \
    --no-emit-index-url -o requirements.txt
  ```

  Read the release notes first: a new release can change the request schema or
  the checkpoint format. PyTorch 2.14 is the last release line with CUDA 13.0
  wheels. For a later one, change `cu130` to a current CUDA build both here and
  in `decider/Dockerfile`, then check the driver and GPU requirements again.
- **A newer base image:** update the digest in `decider/Dockerfile`.

Record image, package, and model changes in the
[licence register](../docs/third-party-licences.md).

## Licences

- The `strands-decider` package and the Strands Decider v2 checkpoints are
  Apache-2.0 (Strands Labs).
- The Gemma 4 instruction-tuned base models they are fine-tuned from
  (`google/gemma-4-*-it`) are Apache-2.0.
- PyTorch is BSD-3-Clause. The NVIDIA CUDA wheels it pulls in are under
  NVIDIA's proprietary CUDA licence, as in any CUDA PyTorch install; the image
  is built and used on this host and not redistributed. The Python base image
  is PSF-2.0 with Debian packages under their own licences.

## Network and security

- Firewall `DECIDER_PUBLIC_PORT` to both LiteLLM hosts. Nothing else should
  reach it.
- **The mkcert CA is trusted for every hostname.** The LiteLLM containers use
  the bundle for all outbound TLS, and mkcert CAs carry no name constraints, so
  whoever holds `state/mkcert/rootCA-key.pem` could impersonate any server to
  LiteLLM, including the completion providers. Keep `state/` private to the
  deploying account, include it only in encrypted backups, and never copy the
  key. If it may have leaked, rotate the CA: stop the stack, delete
  `state/mkcert/` and `state/tls/`, run `./deploy.py`, and rebuild the bundle on
  every LiteLLM host.
- mkcert is meant for private networks. Use a certificate from your
  organisation's CA instead if the GPU host must be reachable more widely.
- Every container runs as the deploying user with a read-only root
  filesystem, no capabilities, and `no-new-privileges`. The model server is on
  an internal network with no route out; only the one-shot download reaches
  the internet.
- The base image, the Python packages, and the nginx image are pinned by digest
  or hash; the model is pinned by the commit you set.
- The main stack's image scanner does not see this host. Scan
  `gpu-models/strands-decider:0.4.0` and the nginx image on this host.
- Monitor GPU memory, utilization, temperature, container health, and the
  certificate expiry on this host; the main stack does not scrape it.

## Troubleshooting

- **`decider-download` fails with 401 or 403.** The repository requires
  authentication from your network; set `HF_TOKEN` to a read-only token and run
  `./deploy.py` again.
- **`decider-download` fails with "revision not found".** `DECIDER_MODEL_REVISION`
  is not a commit of the model repository; copy the full hash again.
- **`decider` exits with `LocalEntryNotFoundError`.** The cache does not hold
  the configured commit; the download did not complete. Check
  `docker compose ... logs decider-download`.
- **LiteLLM reports `CERTIFICATE_VERIFY_FAILED`.** The bundle does not contain
  the current mkcert CA, or `GPU_HOST_CA_BUNDLE` points elsewhere. Rebuild it
  and recreate the proxies. A hostname mismatch means the name in
  `STRANDS_DECIDER_API_BASE` is missing from the certificate; add it to
  `TLS_EXTRA_NAMES` and run `./deploy.py`.
- **LiteLLM gets HTTP 401.** `STRANDS_DECIDER_API_KEY` differs from
  `DECIDER_API_KEY`.
- **LiteLLM gets HTTP 503.** Requests queued longer than
  `DECIDER_QUEUE_TIMEOUT`; raise `DECIDER_MAX_CONCURRENCY` if GPU memory allows.
