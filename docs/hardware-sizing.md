# Hardware sizing

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation).

Rough planning figures for two environments, each running every optional
profile (`lens`, `security`, and in production `openwebui`). Prometheus, Grafana, Loki, and Alloy
are part of the default stack. They assume:

- about 100,000 production requests a day with 30–60 in flight at peak;
- prompts are not stored in spend logs, and completions run at the cloud
  providers configured for the data-sovereignty region;
- one environment per host, because Traefik binds host ports `80`/`443` and
  node-exporter and cAdvisor read the whole host;
- the Strands Decider, the Claude routers' classifier, runs on a remote GPU
  host, so the prod host needs no GPU. BGE-M3 embeddings for dev run on the
  dev host's own GPU in the optional `bge-m3` profile; see
  [On-host BGE-M3](#on-host-bge-m3-bge-m3-profile).

Validate these figures with a load test before purchasing.

| Host | Runs | CPU | RAM | Disk | GPU |
| --- | --- | --- | --- | --- | --- |
| **Prod** | Shared services, `prod`, all optional profiles | 24 cores / 48 threads (16 / 32 minimum) | 128 GB (78 GB minimum) | 2 × 2 TB NVMe, RAID 1 | None |
| **Dev** | Shared services, `prod` and `dev`, all optional profiles | 12 cores / 24 threads (8 / 16 minimum) | 64 GB (48 GB minimum) | 2 × 1 TB NVMe, RAID 1 | 1 × 16 GB (RTX PRO 2000 Blackwell) for the optional `bge-m3` profile, about 4 GiB used |
| **Remote GPU** | [`gpu-host/`](../gpu-host/README.md): the Strands Decider v2 E4B for both environments | 16 cores | 64 GB | 200 GB NVMe | 1 × 48 GB (L40S, RTX 6000 Ada, or A6000); Strands recommends 40 GB for E4B |

Cloud equivalents: prod `m7i.8xlarge` (32 vCPU, 128 GB), dev `m7i.4xlarge`
(16 vCPU, 64 GB), and `g6e.4xlarge` (one 48 GB L40S, 16 vCPU, 128 GB) for the
GPU host.

## Prod host budget

Planning peaks, not idle use. The core and prod profile idles at about 7 GiB.

| Block | Services | RAM | vCPU |
| --- | --- | --- | --- |
| Edge and data | Traefik, socket proxies, PostgreSQL, SearXNG, Xberg sandbox | 7 GB | 4 |
| Presidio | Analyzer (English, German, French; 5 GB limit) and anonymizer, 4 workers each | 5.5 GB | 4 |
| Metrics and logs | Prometheus, `alloy`, exporters, cAdvisor, blackbox | 4 GB | 2 |
| Dashboards and log store | Grafana, Loki | 3 GB | 1.5 |
| <span class="profile profile-prod">prod</span> LiteLLM prod | 4 workers × (1 vCPU, 4 GB) | 16 GB | 4 |
| <span class="profile profile-lens">lens</span> `lens` | Lens (2 GB limit), ClickHouse | 6 GB | 3 |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> `openwebui` | Open WebUI (4 GB limit), in the shared PostgreSQL; `openwebui-xberg` upload extraction (`XBERG_MEMORY_LIMIT`, 1 GB) | 5 GB | 3 |
| <span class="profile profile-security">security</span> `security` | Image scanner (bursty) | 2.5 GB | 2 |
| **Total** | | **~49 GB** | **~24** |

Add about 4 GB for the OS and Docker and at least 25 GB of page cache for
PostgreSQL and ClickHouse. That makes 78 GB the minimum. At 128 GB, LiteLLM
can grow to 8 workers.

| Prod data | Retention | Disk |
| --- | --- | --- |
| PostgreSQL spend logs | 180 d | 50–100 GB |
| <span class="profile profile-lens">lens</span> Lens ClickHouse | `LENS_TRACE_RETENTION_DAYS` (14 d) of agent traces with full content | 20–100 GB, depending on agent trace volume |
| <span class="profile profile-prod">prod</span> <span class="profile profile-openwebui">openwebui</span> Open WebUI chats (`openwebui` database) and uploads (`openwebui-data`) | Until users or administrators delete them | 5–50 GB, depending on users and uploaded documents |
| Prometheus and Loki (container logs and gateway spans) | 10 GB cap, 7 d | 30 GB |
| Images, build cache, container logs | — | 100 GB |
| Local backup staging, if `BACKUP_DIR` is on the host | 30 d | 100 GB |

## Resource limits

Every long-running service has a CPU and memory cap set from `.env` or, for
optional profiles such as `lens`, `bge-m3`, and `security`, from `.env.optional`.
Most use one of four tiers (`RESOURCE_TINY_*`,
`RESOURCE_SMALL_*`, `RESOURCE_MEDIUM_*`, `RESOURCE_DATABASE_*`); LiteLLM and
the services that need their own size or worker count have their own
variables. The `.env.example` defaults suit the dev host.
On the prod host, set:

| Variable | Dev host (default) | Prod host |
| --- | --- | --- |
| `RESOURCE_TINY_CPU_LIMIT` / `_MEMORY_LIMIT` | `0.5` / `256m` | `0.5` / `256m` |
| `RESOURCE_SMALL_CPU_LIMIT` / `_MEMORY_LIMIT` | `1` / `1g` | `2` / `1g` |
| `RESOURCE_MEDIUM_CPU_LIMIT` / `_MEMORY_LIMIT` | `2` / `2g` | `4` / `4g` |
| `RESOURCE_DATABASE_CPU_LIMIT` / `_MEMORY_LIMIT` | `2` / `4g` | `6` / `10g` |
| `LITELLM_CPU_LIMIT` / `LITELLM_MEMORY_LIMIT` | `2` / `4g` | `4` / `16g` |
| `PRESIDIO_ANALYZER_CPU_LIMIT` / `_MEMORY_LIMIT` | `2` / `4g` | `4` / `5g` |
| `PRESIDIO_ANALYZER_WORKERS` / `PRESIDIO_ANONYMIZER_WORKERS` | `2` / `2` | `4` / `4` |

- **Each cap contains one runaway service.** On prod, all memory caps together
  come to about 92 GB, under the 128 GB host, so even every service at its cap
  cannot exhaust host memory. On the dev host they come to about 52 GB, under
  the 64 GB host.
- **CPU caps are oversubscribed on purpose.** CPU is shared, not lost, so a cap
  only stops one service from taking every core.
- **Database memory caps include the page cache.** A smaller cap costs cache
  hits, not crashes.
- **LiteLLM still runs one worker.** The prod row is sized for 4 workers, which
  need `--num_workers 4`, Redis so the per-key `rpm_limit` and
  `max_parallel_requests` are shared across workers, multi-process Prometheus
  metrics, and `proxy_batch_write_at: 60`. Until then, `2` / `8g` is enough.

The full list of which service uses which tier is in the
[environment variable reference](environment-variables.md#resource-limits).

## Dev host budget

The dev host is the only environment besides prod, so it runs the `prod`
profile with one worker as a pre-production check, alongside `dev`. It uses
the default resource limits.

| Block | RAM | vCPU |
| --- | --- | --- |
| Edge, data, and Presidio (2 workers each) | 9.5 GB | 5 |
| Metrics and logs | 3 GB | 1.5 |
| LiteLLM prod and dev, 1 worker each | 8 GB | 2 |
| <span class="profile profile-dev">dev</span> Qdrant (2 GB limit plus 1 GB `tmpfs`) and litellm-pgvector | 3.5 GB | 1.5 |
| Grafana and Loki, `security` | 5.5 GB | 3.5 |
| <span class="profile profile-lens">lens</span> `lens` with the default limits | 4 GB | 2 |
| **Total** | **~34 GB** | **~16** |

BGE-M3 runs on the dev host's GPU in the optional `bge-m3` profile (see
[below](#on-host-bge-m3-bge-m3-profile)); without it, the dev features that
embed are skipped. The optional local `pii-assist` model runs outside the
stack, in your own vLLM server on the Docker host or a private network. vLLM
needs a GPU, sized for the chosen model's weights plus its KV cache; on the
stack host it shares the card with BGE-M3, which takes about 4 GiB at worst,
so set vLLM's `--gpu-memory-utilization` to leave that free.

## Remote GPU host

One 48 GB GPU serves the Strands Decider v2 E4B through the separate
[`gpu-host/`](../gpu-host/README.md) Compose project:

| Model | Engine | Endpoint | GPU memory |
| --- | --- | --- | --- |
| Strands Decider v2 E4B | `strands-decider serve` in an image built on the host | HTTPS on 8443, prod and dev | The whole card; Strands recommends 40 GB |

One Nginx proxy terminates TLS with a certificate from the host's dedicated
mkcert CA and checks the bearer key, which the Decider server itself does not;
the LiteLLM hosts trust that CA through `GPU_HOST_CA_BUNDLE`.

- **The Decider is on prod's request path** once it is configured. The Claude
  routers (`claude-router` and its high- and max-complexity versions) call it
  on every request unless `CLAUDE_ROUTER_CLASSIFIER=heuristic` or
  `STRANDS_DECIDER_API_BASE` is empty. If it fails or takes
  longer than `CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS` (default 3 seconds), LiteLLM
  scores the request locally. Keep the host on the same site network and
  firewalled to both LiteLLM hosts.
- **Dev and prod share the Decider.** A dev load test can slow prod routing.
  `DECIDER_MAX_CONCURRENCY` (default 1) caps the requests on the GPU at once;
  the rest queue. Raise it only after watching `nvidia-smi` under real traffic.
- **Not measured.** Nothing has run on the 48 GB card yet; the 40 GB figure is
  Strands' recommendation.

## On-host BGE-M3 (`bge-m3` profile)

<span class="profile profile-dev">dev</span> <span class="profile profile-bge-m3">bge-m3</span>

The optional [`bge-m3` profile](bge-m3-on-host.md) runs BGE-M3 on one NVIDIA
GPU in the dev stack host with Hugging Face Text Embeddings Inference. Only
`litellm-dev` uses it. A single **NVIDIA RTX PRO 2000 Blackwell** (16 GB) has
ample room.

| Part | Estimate |
| --- | --- |
| BGE-M3 on TEI, typical | ~2–3 GiB |
| BGE-M3 on TEI, worst case at `BGE_M3_MAX_BATCH_TOKENS=16384` | ~4 GiB |

- **TEI reserves no memory up front**; it grows to its working set. Raising
  `BGE_M3_MAX_BATCH_TOKENS` raises the peak roughly in proportion.
- **The NVIDIA driver and the NVIDIA Container Toolkit** are required.
- **Host additions:** up to `BGE_M3_MEMORY_LIMIT` (8 GB) of RAM,
  `BGE_M3_CPU_LIMIT` (2) CPUs, and a few GB of disk for the image and the
  weights.
- **Not measured.** These figures come from the remote GPU host, where BGE-M3
  ran before; nothing has run on an RTX PRO 2000 Blackwell yet.
