# Reference stack: BerriAI Inference Stack

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation)

[BerriAI Inference Stack](https://github.com/BerriAI/inference-stack) is the
LiteLLM maintainers' own deployment of LiteLLM with self-hosted models (MIT
licence). Before you implement a feature request, compare it with this
repository as described in [Feature requests](#feature-requests). It shows how
LiteLLM's maintainers wire the same components, so its approach is a useful
first option. It is not a requirement: this stack has constraints the reference
does not have, above all the region lock.

## Feature requests

Follow these steps for every feature request, whether a person or an agent does
the work:

1. **Check the reference.** Look at the latest
   [Inference Stack release](https://github.com/BerriAI/inference-stack/releases)
   for the same capability. Check its LiteLLM configuration
   (`compose/litellm/config.yaml`), its callbacks
   (`charts/inference-stack/files/`), the launcher (`launcher/`), and the
   Compose and Helm files. Note the release or commit you checked.
2. **Look for best practices.** Whether or not the reference has the
   capability, research the current best practice too: the upstream
   documentation of the components involved
   (for example LiteLLM, Grafana, Loki, Prometheus, Traefik, or PostgreSQL),
   and established guidance such as OWASP, the CIS Benchmarks, or the Google
   SRE books. Prefer primary sources over blog posts, and note each source and
   the version it describes.
3. **Check it against this stack.** Compare the reference approach, if there
   is one, and the best practice found in step 2 with the
   constraints in [SKILL.md](../SKILL.md#guardrails), especially the region
   lock, the separate `prod` and `dev` profiles, digest-pinned images, HTTPS
   through Traefik, and the security baseline. The
   [comparison](#comparison) below lists differences that often decide this.
4. **Ask before implementing.** Give the requester the reference's approach
   (or say that the reference has none), the best practice you found, with
   its sources, any alternative that fits this stack better, the
   trade-offs, and a recommendation. Then ask which approach to implement.
   Start implementing only after they choose.
5. **Record the decision.** Say in the change description and, where it
   applies, in the changelog which approach was chosen and why, including
   when the reference approach was not used and which best-practice sources
   the choice follows.

## Comparison

Compared with Inference Stack v0.1.2 (commit `523542c`, 21 November 2026).
Update this section when a later release changes a row.

| Area | This stack (Sovereign LLM Gateway) | Inference Stack |
| --- | --- | --- |
| Purpose | A region-locked gateway in front of cloud models, plus self-hosted classification and embedding models | Running Hugging Face models on your own GPUs with vLLM |
| Model source | Bedrock, Azure OpenAI, and Vertex AI models from `.env`, locked to `DATA_SOVEREIGNTY_REGION`. Strands Decider v2 E4B on a separate GPU host, from an image this repository builds on a digest-pinned base with a hash-locked `strands-decider` package (no vLLM); BGE-M3 on Text Embeddings Inference on the stack host with the optional `bge-m3` profile. Both declared statically in Compose. | vLLM servers that the launcher deploys from the Hugging Face catalogue |
| Model registration | Static config and environment, built at startup by `prepare_runtime_config.py`, which refuses to start out of region | Registered at runtime through LiteLLM's `/model/new` API (`store_model_in_db: true`) by the launcher or a Helm hook job |
| Routing | LiteLLM's complexity Auto Router (`claude-router`) chooses a model for each request | llm-d's endpoint picker, behind Envoy, chooses a vLLM replica of one model from queue depth, KV-cache use, and prefix-cache hits |
| Team fairness | Not implemented | A LiteLLM callback sends the team ID to llm-d (`x-llm-d-inference-fairness-id`) so capacity is shared between teams |
| Deployment | Docker Compose with `prod`, `dev`, and optional profiles | Docker Compose with one model at a time, or Kubernetes with Helm |
| Network edge | Traefik with HTTPS and named hosts | Ports bound to `127.0.0.1` over plain HTTP; HTTPS left to your own reverse proxy |
| LiteLLM image | Pinned by digest; `./scripts/maintenance.py upgrade check` tests each upgrade | `main-stable` tag, which is not pinned |
| Data protection | Presidio policy, spend logs without prompts, message logging off | None configured |
| Observability | Prometheus, Grafana, and Loki by default, as in the reference, with gateway spans in Loki through Alloy; optional Lens | Prometheus and Grafana with the LiteLLM and llm-d upstream dashboards |
| Tools | SearXNG search, Xberg MCP extraction, Qdrant semantic cache in development, pgvector | None |
| Chat interface | LiteLLM Chat; optional Open WebUI on the production gateway, forwarding each signed-in user as the LiteLLM user and customer, with SearXNG web search and Xberg MCP extraction as tools | LiteLLM Chat only; no end-user forwarding (checked against v0.4.2, commit `7fe86fc`) |
| Admin interface | LiteLLM admin UI | A FastAPI launcher that searches Hugging Face, estimates GPU memory, deploys and removes models, and tunes llm-d; it controls the Docker socket or the Kubernetes namespace |
| Secrets | Required values in `.env` or, optionally, a [SOPS-encrypted file](encrypted-secrets.md); the gateway refuses to start without them. Development services read them from mounted files | The installer generates `.env` values, and PostgreSQL refuses short or example passwords; no secret manager (checked against v0.4.2, commit `7fe86fc`) |
| Releases | Tagged source bundle with `SHA256SUMS` | `install.sh`, which checks the release checksum before installing |

### Worth considering here

These ideas from the reference fit this stack, but each still needs a decision
through the [feature request steps](#feature-requests):

- llm-d replica routing on the GPU host, if the Strands Decider, BGE-M3, or a
  development vLLM model ever runs more than one replica.
- The team fairness callback, if self-hosted capacity is shared between teams.
- Refusing short or example passwords when a container starts, not only empty
  ones.
- A Helm chart, if the stack must run on Kubernetes.

### Conflicts with this stack

Do not adopt these reference choices without an explicit decision, because
they would weaken a guarantee this stack makes:

- **Registering models at runtime through the API or database.** A model added
  this way skips the startup region check. This stack still allows it today,
  because both configs set `store_model_in_db: true`; see
  [Data sovereignty](data-sovereignty.md#what-this-does-not-cover).
- **An unpinned LiteLLM tag** such as `main-stable`.
- **An unauthenticated metrics endpoint** (`require_auth_for_metrics_endpoint:
  false`) or anonymous Grafana viewers.
- **Giving a web application the Docker socket.**
- **Plain HTTP** for anything other than a single private workstation.
