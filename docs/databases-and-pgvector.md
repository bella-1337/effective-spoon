# Databases

<span class="profile profile-prod">prod</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

## Verify the LiteLLM database schema

LiteLLM schema and column names can change between image releases. After the
selected proxy has completed migrations (and preferably served a request), run
the repository's read-only schema query against the production database:

```sh
docker compose exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d litellm_prod' \
  < scripts/verify-schema.sql
```

Compare the reported `LiteLLM_SpendLogs` columns with the SQL used by the cost
dashboard before relying on its figures. The script's index and read-only-role
statements are comments; review and apply them manually only when appropriate.

The development database and the pgvector knowledge store, which only the
`dev` profile runs, are covered in
[Dev environment](dev/README.md#start-the-dev-profile) and
[pgvector storage](dev/retrieval-and-caching.md#pgvector-storage).
