# Dev host budget

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md)

Run the development gateway on its own host, not on the production host. The
production hosts are sized in [Hardware sizing](../hardware-sizing.md).

| Host | Runs | CPU | RAM | Disk | GPU |
| --- | --- | --- | --- | --- | --- |
| **Dev** | Shared services, `prod` and `dev`, all optional profiles | 12 cores / 24 threads (8 / 16 minimum) | 64 GB (48 GB minimum) | 2 × 1 TB NVMe, RAID 1 | Only for the optional `bge-m3` profile: one NVIDIA GPU; see [GPU sizing](bge-m3-on-host.md#gpu-sizing) |

Cloud equivalent: `m7i.4xlarge` (16 vCPU, 64 GB).

## Memory and CPU

The dev host is the only environment besides prod, so it runs the `prod`
profile with one worker as a pre-production check, alongside `dev`. It uses
the default resource limits, whose memory caps together come to about 52 GB,
under the 64 GB host.

| Block | RAM | vCPU |
| --- | --- | --- |
| Edge, data, and Presidio (2 workers each) | 9.5 GB | 5 |
| Metrics and logs | 3 GB | 1.5 |
| LiteLLM prod and dev, 1 worker each | 8 GB | 2 |
| Qdrant (2 GB limit plus 1 GB `tmpfs`) and litellm-pgvector | 3.5 GB | 1.5 |
| Grafana and Loki, `security` | 5.5 GB | 3.5 |
| <span class="profile profile-lens">lens</span> `lens` with the default limits | 4 GB | 2 |
| **Total** | **~34 GB** | **~16** |

## GPU

BGE-M3 runs on the dev host's GPU in the optional `bge-m3` profile (see
[GPU sizing](bge-m3-on-host.md#gpu-sizing)); without it, the dev features that
embed are skipped. The optional local `pii-assist` model runs outside the
stack, in your own vLLM server on the Docker host or a private network. vLLM
needs a GPU, sized for the chosen model's weights plus its KV cache; on the
stack host it may share the GPU with BGE-M3, so set vLLM's
`--gpu-memory-utilization` to leave BGE-M3's
[recommended memory](bge-m3-on-host.md#gpu-sizing) free.

## Shared Strands Decider

The remote GPU host's Strands Decider serves both gateways, so a dev load test
can slow prod routing; see
[Remote GPU host](../hardware-sizing.md#remote-gpu-host).
