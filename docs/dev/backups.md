# Back up the dev databases

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md)

The [backup command](../backup-and-restore.md) always includes `litellm_dev`,
which lives in the shared PostgreSQL. On a dev host it also backs up the
pgvector store:

| Database | Backed up when | Recorded as not deployed when |
| --- | --- | --- |
| `vector_store` | `vector-postgres` exists. If the container exists but is stopped, the backup is partial, as for any other unavailable database | `vector-postgres` was never created, such as on a production-only deployment |

## Restore the pgvector store

Start `vector-postgres` with `postgres` before a restore that includes
`vector_store`. The restore refuses to run while `litellm-dev`,
`litellm-pgvector`, or the pgvector exporter is running.
