// Notes on behaviour that is easy to miss (the page's Nooks tab).
// [group, title, text, service or null, 'file|needle']
const NOTES=[
 ['Personal data','Production does not mask by default','Production defines the same Presidio guardrails as dev but attaches no policy. A request must name them itself.','litellm-prod','litellm/modules/capabilities/pii-policy.yaml|Development only: production attaches no policy'],
 ['Personal data','Organisation names are never masked','People, contact details, locations, dates, nationalities, web and IP addresses, and ID, card and bank numbers are.','presidio-analyzer','docs/presidio-guardrails.md|It intentionally does not map organisation names'],
 ['Personal data','Reversible tokens come back on one API only','/v1/messages and /v1/responses return tokens such as <PERSON_1> instead of the original values. Claude Code uses /v1/messages.','litellm-dev','docs/presidio-guardrails.md|`/v1/responses` or `/v1/messages`, return the tokens unrestored.'],
 ['Personal data','Code can look like a driving licence','Presidio’s weak US licence pattern matched Rust types such as i64. A 0.4 score threshold now ignores it.','presidio-analyzer','litellm/modules/guardrails/presidio.yaml|driver\'s licence pattern (0.3)'],
 ['Personal data','Direct Xberg calls return raw text','Presidio cannot rewrite the structured result of an MCP tool call, so personal data in a document reaches the caller.','xberg','docs/edge-and-abuse-protection.md|It does not mask the response of'],
 ['Personal data','A tag alone does not switch masking off','The weather agent’s exemption needs the tag and the exact key alias. Any caller can add a tag.','weather-agent','litellm/modules/policies/eu-data-protection.yaml|keys: ["weather-agent"]'],
 ['Personal data','Lens holds full prompts','Agents upload untruncated conversations to Lens. The gateways send it cost records only.','lens','docs/lens.md|Gateway exports carry no prompts'],
 ['Personal data','Open WebUI keeps chat history','LiteLLM stores no prompts, but Open WebUI stores every chat in its own database.','openwebui','docs/open-webui.md|## Data protection'],

 ['Routing','The local score is the safety net','If the Decider is slow, down or not configured, the gateway scores the prompt itself. Routing never fails a request.','decider','docs/claude-routers.md|How each request is routed'],
 ['Routing','Two session settings exclude each other','CLAUDE_ROUTER_SESSION_AFFINITY and CLAUDE_ROUTER_STALL_ESCALATION together stop the gateway.','litellm-prod','litellm/modules/sovereign_models.py|if session_affinity and stall_escalation:'],
 ['Routing','Users can ask for a stronger model','Writing LITELLM ESCALATE in a pinned chat moves it up one tier.','litellm-prod','docs/claude-routers.md|LITELLM ESCALATE'],
 ['Routing','The old router setting stops the gateway','A leftover CODING_ROUTER_DEFAULT_MODEL refuses to start, with a message to rename it to CLAUDE_ROUTER_*.','litellm-prod','docs/environment-variables.md|| `CODING_ROUTER_DEFAULT_MODEL`'],
 ['Routing','The Decider is a separate project','It lives in gpu-host/ and is not a Compose profile here. Both gateways can share it over TLS.','decider','gpu-host/compose.yml|decider-download:'],

 ['Data region','Some EU regions reach outside the EU','Bedrock’s eu. profile called from London or Zurich can use Regions outside the EU, so the launcher refuses both.','litellm-prod','docs/data-sovereignty.md|Bedrock `eu.` profile called from `eu-west-2`'],
 ['Data region','global. profiles are refused','A Bedrock model that could run anywhere in the world fails the start-up check.','litellm-prod','docs/data-sovereignty.md|A `global.` Bedrock profile'],
 ['Data region','You vouch for Azure’s region','An Azure endpoint does not reveal its region, so the gateway trusts the region you declare.','litellm-prod','litellm/modules/sovereign_models.py|def azure_models'],

 ['Retrieval','Dev loses five features without BGE-M3','With BGE_M3_API_BASE empty, dev still starts but drops embeddings, the semantic cache, the vector store, the tool filter and Xberg indexing.','bge-m3','litellm/modules/gateway_features.py|def skipped_capabilities'],
 ['Retrieval','The cache must be asked for','Only a chat request with use-cache is looked up or stored. A match must score 0.92 for the same end user.','qdrant','litellm/modules/capabilities/semantic-cache.yaml|similarity_threshold: 0.92'],
 ['Retrieval','The cache lives in memory','Recreating Qdrant empties it. That is deliberate.','qdrant','docker-compose.yml|/qdrant/storage:rw'],
 ['Retrieval','Long inputs are rejected','BGE-M3 refuses text over 8,192 tokens instead of silently embedding the start.','bge-m3','compose.optional.yml|Reject inputs over 8,192 tokens'],
 ['Retrieval','The vector connector loops back','litellm-pgvector calls litellm-dev for every embedding, with the full-access master key. Compose refuses vector-store without dev.','litellm-pgvector','docker-compose.yml|EMBEDDING__BASE_URL:'],

 ['Tools and search','No Xberg without the deny lists','In the default mode the resolver refuses to start until xberg denylist update has downloaded them. Do this before the first start.','xberg-dns','docs/xberg-egress-policy.md|Download the lists before the first start'],
 ['Tools and search','detect_mime_type always fails','It takes only a local path, and local paths are off.','xberg','docs/open-webui.md|`detect_mime_type` takes only a local file path'],
 ['Tools and search','Keys start with no tools','A key needs an explicit xberg grant before it can use the MCP server.','xberg','docs/open-webui.md|Keys get no MCP server unless granted one'],
 ['Tools and search','Search engines may object','SearXNG scrapes public engines, and most commercial engines’ terms prohibit that.','searxng','docs/search-extraction-and-caching.md|Most commercial engines\' terms of service prohibit'],
 ['Tools and search','Open WebUI search skips the gateway','It goes straight to SearXNG, so no LiteLLM log, budget or permission applies.','openwebui','compose.optional.yml|SEARXNG_QUERY_URL:'],
 ['Tools and search','MCP results are screened in production too','The prompt-injection guardrail is on by default in both gateways. It matches known phrases, so it can miss new ones. Web search results, fetched pages and prompts are not screened.','litellm-prod','docs/edge-and-abuse-protection.md|`prompt-injection-tool-output` guardrail'],

 ['Access','Email counts as the customer, ID as the user','Open WebUI sends both headers. Traefik removes them from outside traffic, so nobody can bill someone else.','traefik','litellm/config.base.yaml|user_header_mappings:'],
 ['Access','Entra tokens need a licence','Forwarding each person’s token needs LiteLLM Enterprise. Without it, requests that use an Entra token get 403. Virtual keys still work.','openwebui','docs/environment-variables.md|`LITELLM_LICENSE`'],
 ['Access','An empty agent list means every agent','Give each key an explicit agent list.','weather-agent','docs/dev/add-an-agent.md|A key with no agent list can call every'],
 ['Access','Command-line sign-in is blocked','lite login gets 403 on /sso/cli and /authorize in production. Administrators can still create keys.','litellm-prod','docs/entra-sso-and-scim.md|HTTP 403 on `/sso/cli`'],
 ['Access','Leaving Entra does not end an MCP sign-in','The MCP client keeps renewing it. Delete the person’s LiteLLM user, or let group sync deactivate it.','litellm-prod','docs/entra-sso-and-scim.md|Disabling them in Entra alone does not end a sign-in'],
 ['Access','No upload size limit at the edge','This is an accepted risk. Xberg still caps bodies at 10 MiB.','traefik','docs/edge-and-abuse-protection.md|### No request-body size limit (accepted)'],
 ['Access','Uploads need the Xberg token','Open WebUI keeps its own copy, so change it in the Admin Panel too.','openwebui-xberg','docs/open-webui.md|its key (`XBERG_API_TOKEN`)'],
 ['Access','Grafana users see everything','There is no per-team view. Give access to operators only.','grafana','docker-compose.yml|traefik.http.routers.grafana.rule'],

 ['Operations','Changing the Lens profile needs new gateways','LITELLM_LENS=auto is decided once, at gateway start. Recreate the gateways afterwards.','lens','litellm/modules/gateway_features.py|def apply_integrations'],
 ['Operations','Open WebUI remembers its settings','Many variables are read once. After that the database owns them, and editing .env changes nothing.','openwebui','docs/open-webui.md|### Settings owned by the database'],
 ['Operations','Alerts can be silent','Without GRAFANA_TEAMS_WEBHOOK_URL, alerts show only inside Grafana.','grafana','grafana/start.sh|GRAFANA_TEAMS_WEBHOOK_URL'],
 ['Operations','The browser cannot see your computer','It runs on the stack host and reads public HTTPS sites only. localhost and private servers are refused.','browser-mcp','docs/dev/browser.md|Reach your own computer or private servers.'],
 ['Operations','Weather data is non-commercial','Open-Meteo’s free service may not be used commercially.','weather-agent','docs/dev/agents.md|free API is for non-commercial use only'],
 ['Operations','Only Traefik publishes ports on this host','Every other service is reached through it or stays internal. The separate GPU host publishes 8443.','traefik','docker-compose.yml|"443:443"'],

 ['Access','One Lens token opens every trace','LENS_ADMIN_TOKEN signs in to the standalone Lens page and can read everything. Keep it for operators.','lens','docs/lens.md|grants access to every trace'],
 ['Tools and search','One Open WebUI switch bypasses the proxy','If Trust Proxy Environment is turned off, pages are fetched directly with no private-address check.','openwebui','docs/open-webui.md|Keep **Trust Proxy Environment** on'],
 ['Access','Allowlist mode can break Open WebUI sign-in','Its server-side calls to Entra leave through the Xberg proxy, so login.microsoftonline.com must be on the allowlist.','openwebui','docs/open-webui.md|leave through `HTTPS_PROXY`'],
];
const NOOK_ORDER=[...new Set(NOTES.map(n=>n[0]))];NOTES.sort((a,b)=>NOOK_ORDER.indexOf(a[0])-NOOK_ORDER.indexOf(b[0]));
