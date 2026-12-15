# Dev PII masking policy

<span class="profile profile-dev">dev</span>

[← Back to the Dev environment](README.md). Run all commands from the repository root.

The development gateway masks personal data in every request. The production
gateway does not: it attaches no policy, so a production request is masked
only when it selects the guardrail itself, as described in
[Presidio PII masking and guardrails](../presidio-guardrails.md). That guide
covers the guardrails, the local-model assist, and how to change them; this
page covers only the policy that applies them automatically in development.

## The eu-data-protection policy

`litellm/modules/policies/eu-data-protection.yaml` defines and globally
attaches the `eu-data-protection` policy. Only the development gateway loads
it, through the `pii-policy` capability
(`litellm/modules/capabilities/pii-policy.yaml`), which `config.dev.yaml`
lists in `x-capabilities` and `config.prod.yaml` does not. Production prompts
reach the providers unmasked until register entry
[`D2P-023`](../dev-to-prod-promotion-register.md#d2p-023---pii-masking-policy)
is promoted.

In the development gateway, the policy runs two guardrails on every request:

1. When `PII_ASSIST_API_BASE` is set, `pii-assist` first asks the local
   `pii-assist` model (served by your own vLLM server on the Docker host or a
   private network, never a cloud API) for the prompt's language and personal
   data and masks what it finds.
2. `presidio-pii` then calls the Presidio analyzer, in English, German, or
   French, and the anonymizer, in `pre_call` and `post_call` modes, so PII is
   masked before input reaches the model provider and before output reaches
   the user.

With `PII_REVERSIBLE_MASKING=true`, both send numbered tokens such as
`<PERSON_1>` to the provider instead of placeholders, and `pii-restore` puts
the request's own values back into the response after `presidio-pii` has
masked it.

- **The model's own requests are not masked.** The `eu-data-protection`
  policy is the default attachment, and the `local-pii-assist` policy exempts
  only the `pii-assist` model, which must see text unmasked. A repository
  contract rejects any other policy attachment, because a default attachment
  stops applying to requests another attachment matches.
- **The example agent's traffic is not masked.** The `agent-pii-exempt`
  policy exempts calls into the `weather-agent` (by its model names) and the
  agent's own model calls. Those match only when the request carries the
  `agent-pii-exempt` tag **and** comes from the key aliased `weather-agent`.
  Callers can add any tag to a request (the `x-litellm-tags` header or
  `metadata.tags`), so a tag alone never exempts anything; a user's request
  with that tag is still masked. See [Agents](agents.md#personal-data).

## Turn the policy off

Use the least destructive option that matches the intended change:

- **Stop automatic application but keep it available:** remove its name from
  `guardrails.add` in `eu-data-protection.yaml`. Callers can still request a
  guardrail that remains defined.
- **Disable the entire global policy:** remove its entry from
  `policy_attachments`. The policy remains defined but is not applied.
- **Stop masking in the development gateway:** remove `pii-policy` from
  `x-capabilities` in `config.dev.yaml`. Adding it to `config.prod.yaml`
  instead promotes register entry `D2P-023`.

These change the data-protection boundary and may allow personal data to
reach model providers. Review the change before deployment.

## Apply and verify

Recreate the development gateway after a guardrail or policy module changes:

```sh
docker compose --profile dev up -d --force-recreate litellm-dev
```

Resolve the live policy and send representative positive and negative
examples. The development gateway resolves `pii-assist`, `pii-restore`, and
`presidio-pii` (LiteLLM sorts the names):

```sh
eval "$(python3 scripts/maintenance.py env)"
curl --fail --silent "https://$LITELLM_DEV_HOST/policies/list" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY"

curl --fail --silent "https://$LITELLM_DEV_HOST/policies/resolve" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"<configured model>"}'

curl --fail --silent "https://$LITELLM_DEV_HOST/v1/chat/completions" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model":"<configured model>",
    "messages":[{"role":"user","content":"Reply exactly: Example Client Limited"}],
    "temperature":0
  }'
```

The resolved policy must list every automatically applied guardrail. For the
masking test, the response must not contain the original organisation name.
Also test harmless text that should remain unchanged, inspect LiteLLM and
Presidio logs for errors, and confirm prompt/response bodies were not written to
logs. Never use real personal or client data in a guardrail test.
