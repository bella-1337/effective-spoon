# Start the dev profile

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md). Run all commands from the repository root.

Follow [Getting started](../getting-started.md) first; the dev profile uses
the same `.env`, certificates, and shared services. Then:

1. Add `$LITELLM_DEV_HOST` to the TLS certificate, the `mkcert` command, and
    host resolution, beside the other names in
    [Deliver TLS certificates](../getting-started.md#2-deliver-tls-certificates)
    and [Resolve the hostnames](../getting-started.md#3-resolve-the-hostnames).
    For an on-prem deployment, create its DNS record:

    | Variable | Default name | Needed for | Used by |
    | --- | --- | --- | --- |
    | `LITELLM_DEV_HOST` | `llm-dev.${STACK_DOMAIN}` | `dev` profile | API clients and the development admin UI |

2. Start the development gateway, alone or beside production:

    === "Dev alone"

        ```sh
        # Development LiteLLM config, including detailed debug logging
        ./scripts/maintenance.py up --profile dev -d
        ```

    === "Beside production"

        ```sh
        # Both gateways
        ./scripts/maintenance.py up --profile prod --profile dev -d --wait
        ```

3. Check it:

    ```sh
    ./scripts/maintenance.py status
    docker compose --profile dev logs --tail=100
    eval "$(python3 scripts/maintenance.py env)"
    curl --fail --show-error --silent "https://$LITELLM_DEV_HOST/health/liveliness"
    ```

## After a model change

After adding cloud models or connecting the remote GPU host, recreate both
gateways:

```sh
./scripts/maintenance.py up --profile prod --profile dev -d --wait --force-recreate litellm-prod litellm-dev
```

## Check BGE-M3 embeddings

<span class="profile profile-bge-m3">bge-m3</span>

With the `bge-m3` profile running, check that BGE-M3 returns a 1,024-dimension
embedding:

```sh
LITELLM_MASTER_KEY="$(grep '^LITELLM_MASTER_KEY=' .env | cut -d= -f2-)"
curl --fail --silent "https://$LITELLM_DEV_HOST/v1/embeddings" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"bge-m3","input":"embedding probe"}' |
  python3 -c 'import json, sys; print(len(json.load(sys.stdin)["data"][0]["embedding"]))'
```

## Verify the database schema

Verify the development database schema as for production, in
[Databases](../databases-and-pgvector.md#verify-the-litellm-database-schema):

```sh
docker compose exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d litellm_dev' \
  < scripts/verify-schema.sql
```

## Dev profile combinations

Tested as described in
[Profile combinations](../getting-started.md#profile-combinations). Pick the
setup you plan to run:

=== "Gateways"

    | Profiles | Result |
    | --- | --- |
    | `dev` | Works |
    | `prod` + `dev` | Works |
    | `dev` + `lens` | Works |

=== "Semantic cache and vector store"

    | Profiles | Result |
    | --- | --- |
    | `prod` + `semantic-cache` | Works |
    | `semantic-cache` alone | Works: starts the Qdrant cache and the shared core, with no gateway |
    | `vector-store` without `dev` | Not supported: Compose refuses, because `litellm-pgvector` embeds through `litellm-dev`. Running the vector store beside `prod` alone is part of its production promotion (`D2P-009`) |

=== "On-host BGE-M3"

    | Profiles | Result |
    | --- | --- |
    | <span class="profile profile-bge-m3">bge-m3</span> `bge-m3`, with `dev` | Needs Linux with an NVIDIA GPU and the NVIDIA Container Toolkit; not tested, and its image has no arm64 build. Its preflight refuses to start unless `BGE_M3_API_BASE=http://bge-m3:8080/v1`; see [On-host BGE-M3](bge-m3-on-host.md) |

=== "Agents"

    | Profiles | Result |
    | --- | --- |
    | <span class="profile profile-agents">agents</span> `dev` + `agents` | Works (tested on an arm64 workstation, not on a Linux server): `weather-agent` answers through `litellm-dev`'s `/a2a` and model routes. The agent refuses to start until its three settings are set; see [Agents](agents.md) |

=== "Browser"

    | Profiles | Result |
    | --- | --- |
    | <span class="profile profile-browser">browser</span> `dev` + `browser` | Works (tested on an arm64 workstation; the amd64 image only under emulation): `litellm-dev` offers the `browser` MCP tools to keys with that grant. Recreate the gateway after starting the service; see [Shared web browser](browser.md) |
