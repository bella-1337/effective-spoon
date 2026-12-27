// The inference map: where each service sits, the profiles, and every request path.
// How to add a service or a path: docs/visual-guides/maintaining.md
// ---- Map: id -> [column, row, role, height in rows]
const COLS=7;
const NODES={
 browser:[0,.5,'Person in a web browser'], sdk:[0,2,'App or SDK'], 'claude-code':[0,3.5,'Claude Code in VS Code'],
 'mcp-client':[0,5,'MCP client or agent'], 'otel-agent':[0,6.5,'Agent exporting traces'], operator:[0,8,'Operator shell'],
 traefik:[1,2.5,'TLS, routing, limits',2],
 openwebui:[2,.5,'Chat interface'], docs:[2,2.2,'Documentation site'], grafana:[2,3.9,'Dashboards and alerts'], lens:[2,5.6,'Agent-trace review'],
 'lens-clickhouse':[2,8,'Lens trace store'],
 'litellm-prod':[3,.8,'Production gateway',2], 'litellm-dev':[3,4,'Development gateway',2], 'weather-agent':[3,8,'Example A2A agent'], 'browser-mcp':[3,6.7,'Reads web pages'],
 'presidio-analyzer':[4,0,'Finds personal data'], 'presidio-anonymizer':[4,1,'Replaces it'], searxng:[4,2,'Internal web search'],
 postgres:[4,3,'Keys, spend, chats'], qdrant:[4,4,'Semantic cache'], 'litellm-pgvector':[4,5,'Vector connector'],
 alloy:[4,6,'Log and span collector'], prometheus:[4,7,'Metrics'], blackbox:[4,8,'Health probes'], 'postgres-exporter':[4,9,'Database metrics'],
 xberg:[5,0,'Extraction MCP server'], 'openwebui-xberg':[5,1,'Upload extraction'], 'xberg-dns':[5,2,'Filtering resolver'],
 'xberg-egress-proxy':[5,3,'Squid, HTTPS only'], 'bge-m3':[5,4,'Embeddings on GPU'],
 'vector-postgres':[5,5,'sme-knowledge store'], loki:[5,6,'Logs and span lines'], cadvisor:[5,7,'Container metrics'],
 'node-exporter':[5,8,'Host metrics'], 'pgvector-exporter':[5,9,'Vector DB metrics'],
 bedrock:[6,0,'Model provider'], azure:[6,1,'Model provider'], vertex:[6,2,'Model provider'], web:[6,3,'HTTPS pages only'],
 'gpu-tls':[6,4,'Nginx TLS and key'], decider:[6,5,'Strands Decider v2'], vllm:[6,6,'Your vLLM, pii-assist'],
 engines:[6,7,'Public, scraped'], meteo:[6,8,'Weather data'], entra:[6,9,'Microsoft sign-in'],
 'decider-download':[0,10.6,'Fetches Decider weights'], 'traefik-docker-proxy':[1,10.6,'Read-only Docker API'], 'alloy-docker-proxy':[2,10.6,'Read-only Docker API'],
 'image-security-docker-proxy':[3,10.6,'Read-only Docker API'], 'image-security-monitor':[4,10.6,'Daily Trivy scan'], 'bge-m3-download':[5,10.6,'Fetches BGE-M3 weights'], hf:[6,10.6,'Model weights'],
 'postgres-init':[0,11.6,'Databases and roles'], 'grafana-db-init':[1,11.6,'grafana_ro role'], 'prometheus-secrets-init':[2,11.6,'Copies metrics key'],
 'openwebui-preflight':[3,11.6,'Checks settings'], 'openwebui-db-init':[4,11.6,'openwebui database'], 'lens-preflight':[5,11.6,'Checks secrets'], feeds:[6,11.6,'Registries, Trivy DB, KEV'],
 'bge-m3-preflight':[0,12.6,'Checks settings'], 'pgvector-secrets-init':[1,12.6,'Copies secrets'], 'pgvector-migrate':[2,12.6,'Schema migration'],
 'pgvector-access-init':[3,12.6,'Exporter role'], 'litellm-demo-data-prod':[4,12.6,'Seeds sample data'], 'litellm-demo-data-dev':[5,12.6,'Seeds sample data'], teams:[6,12.6,'Critical alerts'],
 'xberg-secrets-init':[0,13.6,'Checks, copies token'],
};
const OUTSIDE={browser:'Browser',sdk:'API client',"claude-code":'Claude Code',"mcp-client":'MCP client',"otel-agent":'Traced agent',operator:'Operator',
 bedrock:'Bedrock',azure:'Azure OpenAI',vertex:'Vertex AI',web:'Websites',vllm:'vLLM server',engines:'Search engines',meteo:'Open-Meteo',entra:'Entra ID',hf:'Hugging Face',feeds:'Public feeds',teams:'Teams channel'};
const GPU=['gpu-tls','decider','decider-download'];
const label=id=>OUTSIDE[id]||(SERVICES[id]?SERVICES[id].name:id);
const LABEL2={'gpu-tls':'tls','image-security-docker-proxy':['image-security-','docker-proxy']};

// ---- Profiles
const PROFILES=[
 ['prod','Production gateway plus the Xberg sandbox'],
 ['dev','Development gateway, retrieval, cache and demo data'],
 ['openwebui','Chat interface on the production gateway'],
 ['lens','AI review of agent traces, with ClickHouse'],
 ['bge-m3','Embeddings on this host’s NVIDIA GPU, for dev'],
 ['agents','Example weather agent behind dev’s agent gateway'],
 ['browser','Web page reader behind dev’s MCP gateway'],
 ['semantic-cache','Qdrant alone, without the rest of dev'],
 ['vector-store','Part of dev. Compose refuses it without the dev profile'],
 ['docs','Versioned documentation site'],
 ['security','Scheduled image scanning'],
 ['demo','One-shot sample data for production'],
];
function isOn(id,S){ if(GPU.includes(id)) return S.decider!=='off'; if(id==='vllm') return S.assist; if(!SERVICES[id]) return true;
 const p=SERVICES[id].profiles; return !p.length||p.some(x=>S.profiles.has(x)); }
function whyOff(id){ if(GPU.includes(id)) return 'The separate gpu-host project is not connected (STRANDS_DECIDER_API_BASE is empty).';
 if(id==='vllm') return 'No local model is set (PII_ASSIST_API_BASE is empty).';
 return `${label(id)} is not running. Start ${SERVICES[id].profiles.map(p=>'--profile '+p).join(' or ')}.`; }

// ---- Trace builder
class Stop extends Error{}
function tracer(S){
 const hops=[]; const t={S,hops};
 t.add=(kind,a,b,title,detail,ref)=>{
  for(const x of [a,b]) if(!isOn(x,S)){ hops.push({kind:'stop',a,b,title:'Path ends here',detail:whyOff(x),ref}); t.end='blocked'; throw new Stop(); }
  hops.push({kind,a,b,title,detail,ref}); return t; };
 t.go=(a,b,ti,d,r)=>t.add('req',a,b,ti,d,r);
 t.back=(a,b,ti,d,r)=>t.add('ret',a,b,ti,d,r);
 t.bg=(a,b,ti,d,r)=>t.add('bg',a,b,ti,d,r);
 t.at=(a,ti,d,r)=>t.add('local',a,a,ti,d,r);
 t.stop=(a,b,ti,d,r)=>{t.add('stop',a,b,ti,d,r); t.end='refused'; throw new Stop();};
 t.fail=(a,b,ti,d,r)=>t.add('stop',a,b,ti,d,r);
 return t; }
const R={ mcpsso:'docs/entra-sso-and-scim.md|with Microsoft from their MCP client', red:'docker-compose.yml|entrypoints.web.http.redirections.entrypoint.to=websecure', hprod:'docker-compose.yml|traefik.http.routers.litellm-prod.rule', hdev:'docker-compose.yml|traefik.http.routers.litellm-dev.rule', graf:'docker-compose.yml|traefik.http.routers.grafana.rule', howui:'compose.optional.yml|traefik.http.routers.openwebui.rule', hlens:'docs/lens.md|Traefik routes `https://$LENS_HOST`', // source: file | text that must be found there (the build turns it into a line number)
 rate:'traefik/dynamic.yml|edge-rate-limit:', strip:'traefik/dynamic.yml|edge-strip-identity-headers:', keydef:'litellm/config.base.yaml|default_key_generate_params:',
 policy:'litellm/modules/policies/eu-data-protection.yaml|policy_attachments:', exempt:'litellm/modules/policies/eu-data-protection.yaml|keys: ["weather-agent"]', presidio:'litellm/modules/guardrails/presidio.yaml|guardrail_name: presidio-pii',
 restore:'litellm/modules/guardrails/presidio.yaml|guardrail_name: pii-restore', assist:'litellm/modules/pii_assist.py|class PiiAssistGuardrail', vault:'litellm/modules/pii_vault.py|Reversible PII masking',
 inject:'litellm/modules/guardrails/prompt-injection.yaml|prompt-injection-tool-output', router:'litellm/modules/sovereign_models.py|def router_classifier', shared:'litellm/modules/sovereign_models.py|def shared_router_config',
 bedrock:'litellm/modules/sovereign_models.py|def bedrock_models', azure:'litellm/modules/sovereign_models.py|def azure_models', vertex:'litellm/modules/sovereign_models.py|def vertex_models', effort:'litellm/modules/sovereign_models.py|def effort_variants',
 spend:'litellm/config.base.yaml|store_prompts_in_spend_logs: false', otel:'compose.gateway.yml|OTEL_ENDPOINT:', prom:'litellm/prometheus.yml|job_name: litellm-prod', lensx:'docs/lens.md|Gateway exports carry no prompts',
 nginx:'gpu-host/nginx/tls.conf|location = /v1/systemone', rflow:'docs/claude-routers.md|How each request is routed', cache:'litellm/modules/capabilities/semantic-cache.yaml|similarity_threshold: 0.92', skip:'litellm/modules/gateway_features.py|def skipped_capabilities',
 embed:'litellm/modules/capabilities/embeddings.yaml|model_name: bge-m3', filter:'litellm/modules/capabilities/mcp-tool-filter.yaml|top_k: 3', vs:'litellm/modules/capabilities/vector-store.yaml|vector_store_id: sme-knowledge', conn:'docker-compose.yml|EMBEDDING__BASE_URL:',
 mcp:'litellm/config.base.yaml|mcp_servers:', browse:'litellm/modules/prepare_runtime_config.py|def _enable_browser', browseone:'browser/browser_server.py|process per call and ends it with the call', browsecut:'browser/browser_server.py|MAX_CHARACTERS = 60_000', xurl:'security/xberg-config.toml|scheme_allowlist', dnsr:'docs/xberg-egress-policy.md|Resolves names through `xberg-dns`', dns:'docs/xberg-egress-policy.md|Fail closed.', squid:'docs/xberg-egress-policy.md|Resolves names through `xberg-dns`', search:'litellm/modules/search.yaml|searxng-search',
 searchdoc:'docs/search-extraction-and-caching.md|One service is the exception', rest:'docs/search-extraction-and-caching.md|mcp-rest/tools/call', index:'litellm/modules/xberg_auto_index.py|async def async_post_mcp_tool_call_hook', idxtx:'litellm/modules/xberg_auto_index.py|async def _replace_source_chunks', redact:'litellm/modules/xberg_auto_index.py|async def _redact_content', idxemb:'litellm/modules/xberg_auto_index.py|async def _embed_chunks',
 owbase:'compose.optional.yml|OPENAI_API_BASE_URL:', owhead:'litellm/config.base.yaml|user_header_mappings:', owdb:'compose.optional.yml|DATABASE_URL: postgresql://openwebui@postgres', owjwt:'litellm/modules/prepare_runtime_config.py|def with_entra_jwt', owtool:'compose.optional.yml|TOOL_SERVER_CONNECTIONS: >-', owsearch:'compose.optional.yml|SEARXNG_QUERY_URL:', owweb:'compose.optional.yml|ENABLE_LOCAL_WEB_FETCH: "true"', owfile:'compose.optional.yml|EXTERNAL_DOCUMENT_LOADER_URL:', owscope:'compose.optional.yml|OPENAI_API_CONFIGS:',
 pipe:'agents/openwebui/a2a_agents_pipe.py|LITELLM_BASE_URL: str', a2a:'docs/dev/add-an-agent.md|How an agent fits', a2amodel:'docs/dev/add-an-agent.md|There are two ways to reach an agent', secret:'agents/weather/weather_agent.py|class RequireSharedSecret', meteo:'agents/weather/weather_agent.py|GEOCODING_URL =', rounds:'agents/weather/weather_agent.py|MAX_TOOL_ROUNDS = 3', fwd:'agents/weather/weather_agent.py|def forwarded_headers',
 lens:'docs/lens.md|Send traces:', lensan:'docs/lens.md|Analysis models through the gateway', lensch:'docs/lens.md|| `lens-clickhouse` | ClickHouse', mock:'litellm/config.dev.yaml|mock_response:', cc:'docs/claude-code-vscode.md|ANTHROPIC_BASE_URL', ccpii:'docs/claude-code-vscode.md|tokens are not restored on', chatui:'docs/search-extraction-and-caching.md|The beta LiteLLM Chat UI', guardapi:'docs/presidio-guardrails.md|administrator route', sso:'docs/entra-sso-and-scim.md|How it fits together',
 launch:'litellm/modules/prepare_runtime_config.py|def prepare_config', region:'litellm/modules/sovereign_models.py|def require_location', alloy:'alloy/config.alloy|otelcol.connector.spanlogs', alloylog:'alloy/config.alloy|loki.source.docker', rw:'docker-compose.yml|web.enable-remote-write-receiver', teams:'grafana/notifications/teams.yml|contactPoints', gro:'docker-compose.yml|CREATE ROLE grafana_ro', pginit:'docker-compose.yml|for db in litellm_prod litellm_dev',
 timeouts:'litellm/config.prod.yaml|request_timeout: 120', docsr:'compose.optional.yml|traefik.http.routers.docs.rule', scan:'docs/image-security.md|Vulnerabilities (KEV) catalog', textfile:'docker-compose.yml|collector.textfile.directory', bgedl:'compose.optional.yml|snapshot_download(repo_id', decdl:'gpu-host/compose.yml|decider-download:', bgepre:'compose.optional.yml|bge-m3-preflight:', tls:'traefik/dynamic.yml|minVersion', idx:'docker-compose.yml|XBERG_AUTO_INDEX_ENABLED', xcall:'docs/edge-and-abuse-protection.md|It does not mask the response of', sandbox:'docker-compose.yml|xberg-sandbox:',
};

function ingress(t,c,gw,route,opt={}){ const S=t.S;
 t.go(c,'traefik',route,'HTTPS on port 443, TLS 1.2 or newer. Port 80 only redirects.',R.red);
 if(S.fault==='rate') t.stop('traefik',c,'429 Too Many Requests','More than 500 requests a second on average (burst 2,000) from one address, or 1,024 requests already open. LiteLLM never sees it.',R.rate);
 t.go('traefik',gw,'Route by hostname','Removes the eight X-OpenWebUI identity headers first, so nobody outside can bill a request to someone else.',R.strip);
 auth(t,gw,c,opt); }
function auth(t,gw,c,opt={}){ const S=t.S;
 t.go(gw,'postgres',opt.auth||'Check key, model and budget',opt.authD||'Key grant, budget and rate limits live in the '+(gw==='litellm-dev'?'litellm_dev':'litellm_prod')+' database. A key made without limits gets 32 parallel requests and 1,200 a minute.',opt.authR||R.keydef);
 if(S.fault==='key') t.stop(gw,c,opt.title||'401 or 403',opt.deny||'The key is unknown or expired, or it may not use this model or tool. No model is called.',R.keydef);  if(S.fault==='limit') t.stop(gw,c,'Refused by the gateway','The key is over 32 parallel or 1,200 requests a minute, or the key, team or person is out of budget. A team made without limits gets $500 per 30 days and a person $50.',R.keydef);
}
function masks(t,gw){ return gw==='litellm-dev'||t.S.guard; }
function guardIn(t,gw,o={}){ const S=t.S;
 if(o.exempt){ t.at(gw,'Masking skipped on purpose',o.exempt,R.exempt); return; }
 if(!masks(t,gw)){ t.at(gw,'No masking in production','Production attaches no PII policy. The prompt goes out unmasked unless the request itself names presidio-pii.','litellm/modules/capabilities/pii-policy.yaml|Development only: production attaches no policy'); return; }
 const why=gw==='litellm-dev'?'The eu-data-protection policy applies it to every dev request.':'This request named the presidio-pii guardrail itself.';
 if(S.assist){ t.go(gw,'vllm','Ask the local model for names',(gw==='litellm-prod'?'In production the request must also name pii-assist. ':'')+'Sends new text unmasked to your own vLLM server: at most 3 calls of 4,000 characters, 20 s each. It must be an on-host or private address.',R.assist);
  t.back('vllm',gw,'Language and personal data','Sets the Presidio language (en, de or fr) and masks what was found. Organisation names stay. If it fails, Presidio carries on alone in English.',R.assist); }
 t.go(gw,'presidio-analyzer','Find personal data',why+' Large prompts are analysed in 100 KB pieces.',R.presidio);
 t.go(gw,'presidio-anonymizer','Mask it before the model sees it',S.restore?'Each value becomes a numbered token such as <PERSON_1>.':'Each value becomes a placeholder such as <PERSON>. This is one-way.',R.presidio);
 if(S.restore) t.at(gw,'Lock originals in a request vault','Originals are encrypted with AES-256-GCM under a key made for this request and dropped when it ends.',R.vault); }
function guardOut(t,gw,o={}){ const S=t.S; if(o.exempt||!masks(t,gw)) return;
 t.go(gw,'presidio-analyzer','Check the answer too','presidio-pii runs again after the call, so personal data the model wrote is masked as well.',R.presidio);
 t.go(gw,'presidio-anonymizer','Mask personal data in the answer','Uses plain placeholders.',R.presidio);
 if(S.restore) t.at(gw,o.noRestore?'Tokens are not restored here':'Put the original values back',o.noRestore?'pii-restore covers /v1/chat/completions only. On this API the caller receives tokens such as <PERSON_1>.':(gw==='litellm-prod'?'In production the request must also name pii-restore. ':'')+'pii-restore decrypts this request’s own tokens. A token the model altered stays as it is.',o.noRestore?R.ccpii:R.restore); }
function route(t,gw){ const S=t.S;
 if(S.pick==='keyword') t.at(gw,'A keyword sets the tier','The prompt contains a word from CLAUDE_ROUTER_<TIER>_KEYWORDS. The highest matching tier wins and nothing is classified. With session affinity on, only the first turn counts.',R.rflow);
 else if(S.pick==='pinned') t.at(gw,'The session is pinned','CLAUDE_ROUTER_SESSION_AFFINITY keeps the model the first turn chose. A user can write LITELLM ESCALATE to move up one tier.',R.rflow);
 else if(S.decider==='off') t.at(gw,'Score the prompt locally','No GPU host is connected, so LiteLLM’s heuristic picks the tier with no model call.',R.router);
 else { t.go(gw,'gpu-tls','Ask for a tier','HTTPS on port 8443 with a bearer key. Only POST /v1/systemone and GET /health are published.',R.nginx);
  t.go('gpu-tls','decider','Classify the prompt','Nginx checks the key and strips it. The Decider server has no login of its own.',R.nginx);
  if(S.decider==='slow'){ t.fail('decider',gw,'No answer within 3 seconds','CLAUDE_ROUTER_CLASSIFIER_TIMEOUT_MS defaults to 3000.',R.router); t.at(gw,'Fall back to the local score','A failed or slow classification never fails the request.',R.router); }
  else t.back('decider',gw,'SIMPLE, MEDIUM, COMPLEX or REASONING','The prompt goes to your own GPU host to be sorted. The answer comes from a cloud model.',R.router); }
 t.at(gw,'Choose a model in that tier','Random within the tier’s pool, or learned with CLAUDE_ROUTER_ADAPTIVE. A client that sends a session_id keeps the same model per tier. A prompt or image that does not fit moves up a tier.',R.shared); }
function model(t,gw,what='Call the model'){ const p=t.S.provider;
 const d={bedrock:['Uses the eu. or us. inference profile, never global.',R.bedrock],azure:['The declared resource region must be inside DATA_SOVEREIGNTY_REGION.',R.azure],vertex:['The location must be inside DATA_SOVEREIGNTY_REGION. Credentials come from a mounted file.',R.vertex]}[p];
 t.go(gw,p,what,d[0]+(gw==='litellm-dev'?' Dev gives up after 60 s.':' Prod gives up after 120 s.'),d[1]);
 t.back(p,gw,'Completion','The provider answers inside the chosen region.',d[1]); }
function record(t,gw,note,lens='chat'){ const S=t.S;
 t.bg(gw,'postgres','Write the spend log',note||'Tokens, cost, key and person, kept 180 days. No prompt or response text.',R.spend);
 t.bg(gw,'alloy','Send request spans','OTLP on port 4317, with no message content. Lost spans never block a request.',R.otel);
 if(lens&&S.profiles.has('lens')) t.bg(gw,'lens','Export the cost record','Only when the lens profile was running as the gateway started. One record per model call, so Lens can price traces. The message fields are empty.',R.lensx); }
function home(t,gw,c,d){ t.back(gw,'traefik','Response','Returns through the edge, streamed if the caller asked for that.',gw==='litellm-dev'?R.hdev:R.hprod); t.back('traefik',c,'Answer delivered',d||'The caller gets the result over HTTPS.',gw==='litellm-dev'?R.hdev:R.hprod); }
function xberg(t,gw){ const S=t.S;
 t.go(gw,'xberg','Run the extract tool','MCP on port 8001, across the internal xberg-sandbox network. Only 4 tools are allowed.',R.mcp);
 t.at('xberg','Check the URL','https:// only. Local paths and file:// are off.',R.xurl);
 t.go('xberg','xberg-egress-proxy','Ask the proxy for a tunnel','HTTPS CONNECT to port 443 only. Squid refuses private, loopback, link-local and bare IP destinations.',R.squid);
 t.go('xberg-egress-proxy','xberg-dns','Look up the host','Deny lists block adult and gaming sites by default. In that mode, the resolver does not start until the lists are downloaded.',R.dnsr);
 if(S.host==='denied'){ t.fail('xberg-dns','xberg-egress-proxy','NXDOMAIN','The name is on a deny list, so the tunnel fails.',R.dnsr); t.back('xberg-egress-proxy','xberg','No tunnel','',R.dnsr); t.back('xberg',gw,'Tool error','A model that asked for the page receives the error as the tool result.',R.dns); return false; }
 t.go('xberg-egress-proxy','web','Fetch the page','The proxy is the only way out of the sandbox.',R.squid);
 t.back('web','xberg','Document','Returned through the same tunnel.',R.squid);
 t.back('xberg',gw,'Extracted text','PDF, Office, HTML and other formats as text.',R.mcp);
 t.at(gw,'Screen for prompt injection','Phrases such as “ignore all previous instructions” are redacted from MCP results that pass through LiteLLM. Web search results, fetched pages and user prompts are not screened.',R.inject); return true; }
const noBge=S=>!S.profiles.has('bge-m3');

const GP=s=>s.gw==='litellm-dev'?'dev':'prod';
const PATHS=[
 {g:'Chat and coding',id:'chat',n:'Chat with a named model',c:['gw','guard','assist','restore','provider','fault'],need:s=>[GP(s)],s:'The basic path. A client names one configured model.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/chat/completions'); guardIn(t,gw); model(t,gw); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Chat and coding',id:'router',n:'Let a Claude router choose',c:['gw','guard','assist','restore','pick','decider','provider','fault'],need:s=>[GP(s)],s:'claude-router, -high-complexity and -max-complexity share one classifier and differ only in their models.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/chat/completions, claude-router'); guardIn(t,gw); route(t,gw); model(t,gw,'Call the chosen model'); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Chat and coding',id:'claude-code',n:'Claude Code session',c:['gw','guard','assist','restore','pick','decider','provider','fault'],need:s=>[GP(s)],s:'Claude Code uses the Messages API, and its model picker maps to the three routers.',
  run(t,S,gw){ ingress(t,'claude-code',gw,'POST /v1/messages'); guardIn(t,gw); route(t,gw); model(t,gw,'Call the chosen model'); guardOut(t,gw,{noRestore:true}); record(t,gw); home(t,gw,'claude-code'); }},
 {g:'Chat and coding',id:'responses',n:'Responses API',c:['gw','guard','assist','restore','provider','fault'],need:s=>[GP(s)],s:'The same path as chat, but masked values are never restored.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/responses'); guardIn(t,gw); model(t,gw); guardOut(t,gw,{noRestore:true}); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Chat and coding',id:'effort',n:'Model at a fixed effort',c:['gw','guard','assist','restore','provider','fault'],need:s=>[GP(s)],s:'A second name for the same deployment, with its thinking depth fixed.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/chat/completions, sonnet-high'); guardIn(t,gw); t.at(gw,'Add the reasoning effort','MODEL_EFFORT_VARIANTS copies the region-checked model and adds low, medium, high, xhigh or max.',R.effort); model(t,gw); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Chat and coding',id:'chatui',n:'LiteLLM’s built-in chat',c:['gw','assist','restore','provider','fault'],need:s=>[GP(s)],s:'A beta chat page at /ui/chat on either gateway.',
  run(t,S,gw){ ingress(t,'browser',gw,'Open /ui/chat and send',{auth:'Check the signed-in user',authD:'People sign in and can pick only the models their LiteLLM access allows.',authR:R.chatui}); guardIn(t,gw); model(t,gw); guardOut(t,gw); record(t,gw); home(t,gw,'browser'); }},
 {g:'Chat and coding',id:'mock',n:'Dev mock model',c:['assist','restore','fault'],fix:{gw:'litellm-dev'},need:()=>['dev'],s:'test-model answers with fixed text, so a client can be tested at no cost.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/chat/completions, test-model'); guardIn(t,gw); t.at(gw,'Return the canned reply','No provider is called and no prompt leaves the stack.',R.mock); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},

 {g:'Cache and retrieval',id:'cache',n:'Semantic cache',c:['assist','restore','cache','provider','fault'],fix:{gw:'litellm-dev'},need:()=>['dev','bge-m3'],s:'A similar earlier question can answer this one without a model call. Requests must opt in.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST chat, use-cache: true'); guardIn(t,gw);
   if(noBge(S)){ t.at(gw,'Cache capability is skipped','Without BGE_M3_API_BASE, dev drops the embeddings capability and everything built on it. The request still works.',R.skip); model(t,gw); }
   else { t.go(gw,'bge-m3','Embed the question','A bearer key is required. Inputs over 8,192 tokens are rejected, never cut short.',R.embed); t.back('bge-m3',gw,'1,024 numbers','Runs on this host’s GPU, offline.',R.embed);
    t.go(gw,'qdrant','Look for a close match','Only within the same end user, key, team and organisation. Similarity must reach 0.92. That masking runs first is inferred from LiteLLM’s design; the repo does not test it.',R.cache);
    if(S.cache==='hit') t.back('qdrant',gw,'Replay the saved answer','No generation model runs. The response carries x-litellm-semantic-similarity.',R.cache);
    else { t.back('qdrant',gw,'Nothing close enough','The request continues as normal.',R.cache); model(t,gw,'Call the model'); t.bg(gw,'qdrant','Save the answer','Kept in memory, 1 GB at most. Recreating Qdrant deletes it all.','docker-compose.yml|/qdrant/storage:rw'); } }
   guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Cache and retrieval',id:'embed',n:'Create embeddings',c:['fault'],fix:{gw:'litellm-dev'},need:()=>['dev','bge-m3'],s:'BGE-M3 through the normal embeddings API, in dev only.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/embeddings, bge-m3'); if(noBge(S)) t.stop(gw,'sdk','No such model','Without the bge-m3 settings the model is never registered.',R.skip);
   t.at(gw,'Masking is unproven for embeddings','The dev policy attaches to this call, but the repo does not show whether raw embedding input is masked. Treat it as unmasked. The text stays on this host.',R.policy); t.go(gw,'bge-m3','Embed the text','Port 8080 on the bge-m3-local network, which has no route out.',R.embed); t.back('bge-m3',gw,'1,024 numbers per input','The text never leaves the host.',R.embed); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Cache and retrieval',id:'vector',n:'Search the knowledge store',c:['fault'],fix:{gw:'litellm-dev'},need:()=>['dev','bge-m3'],s:'Finds passages in sme-knowledge. The connector calls back into dev for its embedding.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /v1/vector_stores/sme-knowledge/search'); if(noBge(S)) t.stop(gw,'sdk','Store is not registered','The vector-store capability needs embeddings, so dev skips it too.',R.skip);
   t.go(gw,'litellm-pgvector','Forward the search','Every request needs PG_VECTOR_API_KEY.',R.vs); t.go('litellm-pgvector',gw,'Ask dev to embed the query','The connector loops back to http://litellm-dev:4000, using the LiteLLM master key.',R.conn);
   t.go(gw,'bge-m3','Embed the query','The same model that embedded the stored chunks.',R.embed); t.back('bge-m3',gw,'Query vector','1,024 dimensions.',R.embed); t.back(gw,'litellm-pgvector','Query vector','',R.conn);
   t.go('litellm-pgvector','vector-postgres','Find the nearest chunks','An HNSW index over cosine distance.','pgvector/init.sql|embeddings_embedding_hnsw_idx'); t.back('vector-postgres','litellm-pgvector','Matching chunks','With their source metadata.',R.vs); t.back('litellm-pgvector',gw,'Search results','',R.vs); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Cache and retrieval',id:'index',n:'Auto-index an extraction',c:['autoindex','host','fault'],fix:{gw:'litellm-dev'},need:()=>['dev','bge-m3'],s:'After an extract call, made directly or by a model in chat, dev can file the text in the knowledge store in the background.',
  run(t,S,gw){ ingress(t,'mcp-client',gw,'POST /mcp-rest/tools/call, extract',{deny:'The key or its team has no grant for the xberg server.'}); const ok=xberg(t,gw); home(t,gw,'mcp-client',ok?'The caller does not wait for indexing.':'The caller receives the tool error.'); if(!ok) return;
   if(noBge(S)){ t.at(gw,'Indexing capability is skipped','xberg-index needs embeddings and the vector store.',R.skip); return; }
   if(!S.autoindex){ t.at(gw,'Indexing is off','XBERG_AUTO_INDEX_ENABLED defaults to false.',R.idx); return; }
   t.at(gw,'Cut the text into chunks','About 4,000 characters each with 400 overlapping, at most 256 chunks and 1,000,000 characters.','litellm/modules/xberg_auto_index.py|CHUNK_SIZE = 4_000');
   t.bg(gw,'presidio-analyzer','Find personal data in each chunk','Always analysed in English. Any failure cancels the indexing.',R.redact); t.bg(gw,'presidio-anonymizer','Mask every chunk','4 chunks at a time.',R.redact);
   t.bg(gw,'bge-m3','Embed the chunks','16 at a time, straight to BGE-M3.',R.idxemb); t.bg(gw,'vector-postgres','Replace this source’s chunks','One transaction, so repeating an extraction makes no duplicates. The job stops after 3 minutes.',R.idxtx); }},

 {g:'Tools and search',id:'tool',n:'Model asks Xberg for a page',c:['gw','guard','assist','restore','host','provider','fault'],need:s=>GP(s)==='dev'?['dev','bge-m3']:['prod'],s:'The gateway runs the tool call itself, so the app only sees the final answer.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST chat with the xberg MCP tool',{deny:'The key is invalid, or neither it nor its team is granted xberg.'}); guardIn(t,gw); t.go(gw,'xberg','List the tools','LiteLLM keeps the 4 tools on the allowlist.',R.mcp); t.back('xberg',gw,'Tool definitions','',R.mcp);
   if(gw==='litellm-dev'){ if(noBge(S)) t.at(gw,'Tool filter is skipped','It needs embeddings, so every allowed tool is offered.',R.skip); else { t.go(gw,'bge-m3','Rank tools by meaning','Dev offers the 3 closest tools scoring at least 0.3. It can narrow the list, never widen it.',R.filter); t.back('bge-m3',gw,'Closest tools','',R.filter); } }
   model(t,gw,'Prompt plus tool list'); xberg(t,gw); model(t,gw,'Prompt plus tool result'); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},
 {g:'Tools and search',id:'mcp',n:'Call Xberg directly',c:['gw','host','fault'],need:s=>[GP(s)],s:'An MCP client runs extract itself. No model is involved.',
  run(t,S,gw){ ingress(t,'mcp-client',gw,'POST /mcp-rest/tools/call',{deny:'Keys get no MCP server unless one is granted.'}); const ok=xberg(t,gw); if(ok) t.at(gw,'Returned without PII masking','Presidio cannot rewrite Xberg’s structured output, so grant this tool only to trusted keys.',R.xcall); record(t,gw,'The tool call, key and person, kept 180 days.',null); home(t,gw,'mcp-client'); }},
 {g:'Tools and search',id:'webpage',n:'Read a web page in the browser',c:['host','fault'],fix:{gw:'litellm-dev'},need:()=>['dev','browser'],s:'For pages that need JavaScript. Reads only: no sign-in, no clicking, and no access to anyone’s own computer.',
  run(t,S,gw){ ingress(t,'mcp-client',gw,'POST /browser/mcp',{deny:'Keys get no MCP server unless one is granted.'}); t.go(gw,'browser-mcp','Run read_page','Across the internal browser-sandbox network. The service holds no secrets.',R.browse); t.at('browser-mcp','Start a fresh browser','One process per call, so no cookies or pages pass between people. Two pages load at a time.',R.browseone);
   t.go('browser-mcp','xberg-egress-proxy','Ask the proxy for a tunnel','HTTPS only. The proxy refuses private addresses.',R.squid); t.go('xberg-egress-proxy','xberg-dns','Look up the host','The same destination policy as Xberg.',R.dnsr);
   if(S.host==='denied'){ t.fail('xberg-dns','xberg-egress-proxy','NXDOMAIN','The name is on a deny list, so the tunnel fails.',R.dnsr); t.back('xberg-egress-proxy','browser-mcp','No tunnel','',R.dnsr); t.back('browser-mcp',gw,'Tool error','The page could not be loaded.',R.browse); }
   else { t.go('xberg-egress-proxy','web','Load the page and its scripts','The proxy is the only way out.',R.squid); t.back('web','browser-mcp','Page content','Its JavaScript runs in the sandbox.',R.browseone); t.back('browser-mcp',gw,'Page as Markdown','Cut after 60,000 characters.',R.browsecut); t.at(gw,'Screen for prompt injection','Known phrases are redacted. Treat the rest of the page as untrusted.',R.inject); }
   record(t,gw,'The tool call, key and person, kept 180 days.',null); home(t,gw,'mcp-client'); }},
 {g:'Tools and search',id:'search',n:'Web search tool loop',c:['gw','guard','assist','restore','provider','fault'],need:s=>[GP(s)],s:'Here the app owns the loop. LiteLLM offers the search but does not run it for the model.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST chat with a web_search tool'); guardIn(t,gw); model(t,gw,'Prompt plus tool'); home(t,gw,'sdk','The answer is a tool call. The app must run it.');
   t.go('sdk','traefik','POST /v1/search/searxng-search','A second, separate request.',R.search); t.go('traefik',gw,'Route by hostname','The same key is checked again.',R.strip); t.go(gw,'searxng','Search','Presidio does not mask search queries.',R.search);
   t.go('searxng','engines','Query each engine','Scrapes public engines from one address. Check their terms before production use.','searxng/settings.yml|use_default_settings: true'); t.back('engines','searxng','Result pages','','searxng/settings.yml|use_default_settings: true'); t.back('searxng',gw,'JSON results','',R.search); home(t,gw,'sdk','Search results.');
   t.go('sdk','traefik','POST chat with the results','A third request, with the results in the messages.',R.search); t.go('traefik',gw,'Route by hostname','',R.strip); guardIn(t,gw); model(t,gw,'Prompt plus results'); guardOut(t,gw); record(t,gw); home(t,gw,'sdk'); }},

 {g:'Open WebUI',id:'ow-chat',n:'Chat as a signed-in person',c:['identity','pick','decider','provider','fault'],fix:{gw:'litellm-prod'},need:()=>['prod','openwebui'],s:'Open WebUI calls production inside the network and names the person on every request.',
  run(t,S,gw){ owIn(t,'Send a chat message'); owGw(t); guardIn(t,gw); route(t,gw); model(t,gw,'Call the chosen model'); guardOut(t,gw); record(t,gw,'The person’s email becomes the customer, so spend is per person.'); t.back(gw,'openwebui','Response','',R.owbase); owOut(t); }},
 {g:'Open WebUI',id:'ow-search',n:'Web search and page reading',c:['host','provider','fault'],fix:{gw:'litellm-prod'},need:()=>['prod','openwebui'],s:'Open WebUI searches and fetches by itself. LiteLLM sees only the model calls.',
  run(t,S,gw){ owIn(t,'Ask with web search on'); owGw(t); model(t,gw,'Model asks for search_web'); t.back(gw,'openwebui','Tool call','Native function calling is the default.',R.owsearch);
   t.go('openwebui','searxng','Search directly','Skips LiteLLM, so it is not logged there and no key permission applies.',R.owsearch); t.go('searxng','engines','Query each engine','',R.searchdoc); t.back('engines','searxng','Result pages','',R.searchdoc); t.back('searxng','openwebui','Snippets','',R.owsearch);
   t.go('openwebui','xberg-egress-proxy','fetch_url reads a page','Uses Xberg’s proxy, so the same deny lists and address rules apply.',R.owweb); t.go('xberg-egress-proxy','xberg-dns','Look up the host','',R.dns);
   if(S.host==='denied') t.fail('xberg-egress-proxy','openwebui','Page refused','Denied names, private addresses and plain http:// all fail.',R.squid); else { t.go('xberg-egress-proxy','web','Fetch the page','',R.squid); t.back('web','openwebui','Page text','Through the tunnel.',R.owweb); }
   t.go('openwebui',gw,'Send the findings','',R.owbase); model(t,gw,'Write the answer'); record(t,gw); t.back(gw,'openwebui','Response','',R.owbase); owOut(t); }},
 {g:'Open WebUI',id:'ow-xberg',n:'Xberg extraction tool',c:['host','provider','fault'],fix:{gw:'litellm-prod'},need:()=>['prod','openwebui'],s:'Unlike web search, this tool goes through the gateway and is logged per person.',
  run(t,S,gw){ owIn(t,'“Extract this page with Xberg”'); owGw(t); model(t,gw,'Model asks for extract'); t.back(gw,'openwebui','Tool call','',R.owtool); t.go('openwebui',gw,'MCP call to /xberg/mcp','The shared key must be granted xberg or, with Entra tokens forwarded, the person’s team or own key. The email is recorded; the user ID is not, on tool calls.',R.owtool); xberg(t,gw);
   t.back(gw,'openwebui','Tool result','',R.owtool); t.go('openwebui',gw,'Send the result','',R.owbase); model(t,gw,'Write the answer'); record(t,gw); t.back(gw,'openwebui','Response','',R.owbase); owOut(t); }},
 {g:'Open WebUI',id:'ow-file',n:'Upload a file',c:['fault'],fix:{gw:'litellm-prod'},need:()=>['prod','openwebui'],s:'A second Xberg process reads uploads. Nothing here touches LiteLLM.',
  run(t,S,gw){ owIn(t,'Attach a document'); t.go('openwebui','openwebui-xberg','PUT /process','The API needs the Xberg token and is reachable only on the sandbox network. Files are capped at 10 MiB.',R.owfile); t.back('openwebui-xberg','openwebui','Extracted text','Runs OCR on scans, in English only.',R.owfile);
   t.at('openwebui','Embed and store it','Uses the model bundled in the image and a Chroma index in the openwebui-data volume.','docs/open-webui.md|Uploaded files and their vector index'); owOut(t,'The file is ready to chat about.'); }},

 {g:'Agents and Lens',id:'agent',n:'Ask the weather agent',c:['agentroute','provider','fault'],fix:{gw:'litellm-dev'},need:s=>['dev','agents','openwebui','prod'],s:'One question, two gateway passes. Through the pipe, the agent’s model calls keep the person and the trace.',
  run(t,S,gw){ const pipe=S.agentroute==='pipe'; owIn(t,pipe?'Pick “A2A: Weather Agent”':'Pick the model a2a/weather-agent');
   t.go('openwebui',gw,pipe?'POST /a2a/weather-agent':'POST /v1/chat/completions','Goes to dev, not production. '+(pipe?'The pipe adds the user ID and email.':'A dev connection must be added in Open WebUI.'),pipe?R.pipe:R.a2amodel); auth(t,gw,'openwebui',{auth:'Check the agent grant',authD:'A key with no agent list can call every agent, so give each key an explicit list.',authR:'docs/dev/add-an-agent.md|A key with no agent list can call every',title:'403 Forbidden',deny:'The key’s agent list does not include weather-agent.'});
   guardIn(t,gw,{exempt:'Calls into this agent are exempt. Masked, it would receive <LOCATION> instead of the city.'});
   t.go(gw,'weather-agent','A2A message/send',pipe?'Carries the agent’s shared secret and the trace ID. The email goes too if the agent was registered with extra_headers for it.':'On this route no trace ID and no email are sent.',pipe?R.a2a:R.a2amodel); t.at('weather-agent','Verify the shared secret','Compared in constant time. Questions over 2,000 characters are refused.',R.secret);
   t.go('weather-agent',gw,'Ask a model what to do',pipe?'The agent’s own key, with the caller’s trace and email copied on.':'The agent’s own key. The person and trace are lost.',R.fwd); guardIn(t,gw,{exempt:'Needs both the agent-pii-exempt tag and the weather-agent key alias. Anyone can send a tag, so a tag alone does nothing.'}); model(t,gw,'Prompt plus weather tool'); t.back(gw,'weather-agent','Tool call: city name','At most 3 tool rounds, and 500 tokens per model call.',R.rounds);
   t.go('weather-agent','meteo','Look up the city, then the weather','Two fixed addresses. The model never picks a URL. Free for non-commercial use only.',R.meteo); t.back('meteo','weather-agent','Current conditions','',R.meteo); t.go('weather-agent',gw,'Send the reading','',R.fwd); model(t,gw,'Write the answer'); t.back(gw,'weather-agent','Answer text','',R.fwd); t.back('weather-agent',gw,'A2A task complete','',R.a2a); record(t,gw,pipe?'The agent’s model calls carry the same email and session ID. The row for the agent call itself was sometimes missing in one tested version.':'The agent’s model calls cannot be tied to the person.'); t.back(gw,'openwebui','Reply','',R.pipe); owOut(t); }},
 {g:'Agents and Lens',id:'lens-in',n:'Send agent traces to Lens',c:['fault'],need:s=>['lens'],s:'Your agents upload their own traces, with full content. The gateways never do.',
  run(t,S,gw){ t.go('otel-agent','traefik','POST /v1/traces','OTLP over HTTPS to LENS_HOST, with a tracing key. Uploads are capped at 32 MiB.','docs/lens.md|Lens accepts uploads up to 32 MiB'); if(S.fault==='rate') t.stop('traefik','otel-agent','429 Too Many Requests','Lens shares the same edge limits.',R.rate); t.go('traefik','lens','Route by hostname','Port 4318.',R.hlens); if(S.fault==='key') t.stop('lens','otel-agent','Upload refused','The tracing key is wrong.',R.lens); t.go('lens','lens-clickhouse','Store the trace','Kept 14 days by default, untruncated. Only Lens can reach this database.',R.lensch); t.back('lens','traefik','Accepted','',R.lens); t.back('traefik','otel-agent','Accepted','',R.lens); }},
 {g:'Agents and Lens',id:'lens-an',n:'Lens investigates a trace',c:['provider','fault'],fix:{gw:'litellm-prod'},need:()=>['prod','lens'],s:'Optional. Lens uses a model through the gateway, with its own budgeted key.',
  run(t,S,gw){ t.go('browser','traefik','Open Lens in the LiteLLM dashboard','',R.lensan); t.go('traefik',gw,'Dashboard session','Gateway administrators are Lens administrators.','docs/lens.md|administrator token is not requested. Gateway'); t.go(gw,'lens','Signed user identity','LENS_GATEWAY_SECRET signs who is asking.','docs/lens.md|sign each dashboard user'); t.go('lens','lens-clickhouse','Read the trace','',R.lensch); t.back('lens-clickhouse','lens','Trace content','',R.lensch);
   t.go('lens',gw,'Ask an analysis model','Needs LENS_GATEWAY_API_BASE and its key. Without them Lens only records and shows traces.',R.lensan); auth(t,gw,'lens'); guardIn(t,gw); model(t,gw,'Analyse the trace'); t.back(gw,'lens','Finding','The gateway keeps this call’s content out of its logs and out of Lens.','docs/lens.md|gateway then treats the call as Lens analysis'); t.go('lens','lens-clickhouse','Save the finding','',R.lensch); }},

 {g:'Around the request',id:'telemetry',n:'Where telemetry goes',c:['gw'],need:s=>[GP(s)],s:'What the stack records about every request, and who reads it.',
  run(t,S,gw){ t.bg(gw,'alloy','Request spans','OTLP on port 4317.',R.otel); t.bg('alloy','alloy-docker-proxy','Find this project’s containers','A read-only Docker API with POST disabled.',R.alloylog); t.bg('alloy','loki','Logs, and spans as log lines','Search terms are redacted from container logs. Loki keeps 7 days.',R.alloy); t.bg('prometheus',gw,'Scrape /metrics','Every 15 seconds, with the master key read from a file.',R.prom);
   t.bg('prometheus','traefik','Edge metrics','','litellm/prometheus.yml|job_name: traefik'); t.bg('prometheus','postgres-exporter','Database metrics','','litellm/prometheus.yml|job_name: postgres'); t.bg('prometheus','cadvisor','Container metrics','','litellm/prometheus.yml|job_name: cadvisor'); t.bg('prometheus','node-exporter','Host metrics','','litellm/prometheus.yml|job_name: node'); t.bg('prometheus','blackbox','Probe results','Checks Presidio and SearXNG, plus Lens and Open WebUI while they run.','litellm/prometheus.yml|job_name: blackbox-http'); if(S.profiles.has('dev')||S.profiles.has('vector-store')) t.bg('prometheus','pgvector-exporter','Vector database metrics','','litellm/prometheus.yml|job_name: pgvector'); if(S.profiles.has('bge-m3')) t.bg('prometheus','bge-m3','Embedding server metrics','','litellm/prometheus.yml|job_name: bge-m3');
   if(S.profiles.has('openwebui')){ t.bg('openwebui','alloy','Metrics and server spans','','compose.optional.yml|ENABLE_OTEL: "true"'); t.bg('alloy','prometheus','Remote-write its metrics','Open WebUI’s metrics are pushed, not scraped.',R.rw); }
   t.go('browser','traefik','Open Grafana','At GRAFANA_HOST. For operators: every Grafana user sees everything.',R.graf); t.go('traefik','grafana','Route by hostname','',R.graf); t.go('grafana','prometheus','Metrics and alert rules','','grafana/datasources/prometheus.yml|prometheus'); t.go('grafana','loki','Logs, traces and log alerts','','grafana/datasources/loki.yml|loki'); t.go('grafana','postgres','Spend, as grafana_ro','A read-only role on both gateway databases.',R.gro); t.bg('grafana','teams','Critical alerts','Only when GRAFANA_TEAMS_WEBHOOK_URL is set. Otherwise alerts stay in Grafana.',R.teams); }},
 {g:'Around the request',id:'signin',n:'Sign in with Entra ID',c:[],fix:{gw:'litellm-prod'},need:()=>['prod'],s:'Optional sign-in for LiteLLM’s own pages, on production only.',
  run(t,S,gw){ t.go('browser','traefik','Open /ui','/sso/cli and /authorize always answer 403, so lite login cannot hand people a key.','docker-compose.yml|litellm-prod-cli-login.middlewares'); t.go('traefik',gw,'Start sign-in','',R.sso); t.back(gw,'browser','Redirect to Microsoft','',R.sso); t.go('browser','entra','Sign in','Microsoft never connects to the host.',R.sso); t.back('entra','browser','Back to /sso/callback','',R.sso); t.go('browser',gw,'Hand over the code','Through Traefik.',R.sso); t.go(gw,'entra','Exchange it for the profile','',R.sso); t.back('entra',gw,'Profile and groups','',R.sso); t.go(gw,'postgres','Create or link the user','New people start with no models and cannot create keys.','litellm/modules/prepare_runtime_config.py|def _restrict_new_users'); t.back(gw,'browser','Signed in','',R.sso); }},
 {g:'Around the request',id:'mcp-signin',n:'Sign in to MCP tools',c:['host'],fix:{gw:'litellm-prod'},need:()=>['prod'],s:'People get tools by signing in from their MCP client, with no key to copy. Needs the Entra sign-in set up.',
  run(t,S,gw){ t.go('mcp-client','traefik','POST /mcp with no key','HTTPS to LITELLM_PROD_HOST.',R.hprod); t.go('traefik',gw,'Ask for the tools','',R.mcpsso); t.back(gw,'mcp-client','401, with where to sign in','The client finds the sign-in address itself.',R.mcpsso); t.go('mcp-client','browser','Open the sign-in page','',R.mcpsso); t.go('browser','entra','Sign in with Microsoft','Entra only proves who the person is.',R.mcpsso); t.back('entra','browser','Back to the gateway','',R.sso); t.go('browser',gw,'Finish on the connect page','Through Traefik.',R.mcpsso); t.back(gw,'mcp-client','One-hour token','For MCP tools only. The client renews it by itself.','docs/entra-sso-and-scim.md|One hour, renewed by the client'); t.go('mcp-client',gw,'Call extract','Through Traefik.',R.mcpsso); t.at(gw,'Check the team’s grant','Checked on every call. Without a grant there are no tools.','docs/entra-sso-and-scim.md|A person without a grant can sign in'); const ok=xberg(t,gw); t.back(gw,'mcp-client',ok?'Extracted text':'Tool error','',R.mcpsso); }},
 {g:'Around the request',id:'masktest',n:'Test the masking',c:['gw','fault'],need:s=>[GP(s)],s:'An administrator checks exactly what would be masked, with no model call.',
  run(t,S,gw){ ingress(t,'sdk',gw,'POST /guardrails/apply_guardrail',{auth:'Must be an administrator',authD:'An ordinary key gets 401.',authR:R.guardapi,deny:'Only a proxy administrator can call this route.'}); t.go(gw,'presidio-analyzer','Find personal data','',R.presidio); t.go(gw,'presidio-anonymizer','Mask it','',R.presidio); home(t,gw,'sdk','For example: Write to <PERSON> at <EMAIL_ADDRESS>.'); }},
 {g:'Around the request',id:'boot',n:'How a gateway starts',c:['gw'],need:s=>[GP(s)],s:'The launcher builds the config, and refuses to start on anything unsafe.',
  run(t,S,gw){ t.go('operator','postgres','docker compose up','Compose waits for PostgreSQL to be healthy.',R.pginit); t.go('postgres-init','postgres','Create databases and roles','Both gateway databases are made, whichever profile runs.',R.pginit); if(gw==='litellm-dev'){ t.at('xberg','Become healthy','Dev waits for Xberg and Qdrant to be healthy. The Presidio services only need to have started.','docker-compose.yml|Dev starts without waiting for a healthy Presidio'); } else t.at('presidio-analyzer','Become healthy','Production waits for both Presidio services to be healthy.','compose.gateway.yml|      presidio-analyzer:'); t.at(gw,'Merge the config layers','config.base.yaml, then '+(gw==='litellm-dev'?'config.dev.yaml and six capabilities.':'config.prod.yaml, which lists no capabilities.'),R.launch);
   if(gw==='litellm-dev'&&noBge(S)) t.at(gw,'Skip four capabilities plus embeddings','semantic-cache, vector-store, mcp-tool-filter and xberg-index all need BGE-M3. pii-policy stays.',R.skip);
   t.at(gw,S.decider==='off'?'Drop the strands-decider model':'Keep the strands-decider model',S.decider==='off'?'STRANDS_DECIDER_API_BASE is empty, so routers score locally.':'Must be https:// with a trusted CA bundle.','litellm/modules/prepare_runtime_config.py|def validate_decider_endpoint');
   t.at(gw,'Check every model’s region','A location outside DATA_SOVEREIGNTY_REGION, or a missing credential, stops the start.',R.region);
   t.at(gw,S.profiles.has('lens')?'Turn Lens on':'Turn Lens off','LITELLM_LENS=auto looks for the lens service once, at start. Recreate the gateway after changing the profile.','litellm/modules/gateway_features.py|def apply_integrations'); t.go(gw,'postgres','Connect and serve','Port 4000, reached through Traefik.','compose.gateway.yml|--port=4000'); if(gw==='litellm-dev') t.bg('litellm-demo-data-dev','postgres','Seed sample data','Runs with every dev start.','docker-compose.yml|litellm-demo-data-dev:'); else if(S.profiles.has('demo')) t.bg('litellm-demo-data-prod','postgres','Seed sample data','Only with the demo profile.','docker-compose.yml|litellm-demo-data-prod:'); }},
 {g:'Around the request',id:'jobs',n:'One-shot set-up jobs',c:[],need:()=>['prod','dev','openwebui','lens'],s:'Small jobs that run before the services they prepare, and stop them from starting on bad settings.',
  run(t,S){ t.go('traefik','traefik-docker-proxy','Find routed containers','Always on, not a job. Traefik never touches the Docker socket itself.','svc:traefik-docker-proxy'); t.go('grafana-db-init','postgres','Create the read-only role','grafana_ro can only read spend data.',R.gro); t.at('prometheus-secrets-init','Copy the metrics key','Puts the master key where Prometheus can read it as a file.','svc:prometheus-secrets-init');
   t.at('xberg-secrets-init','Check and copy the Xberg token','Both Xberg processes read it from a volume only they mount.','svc:xberg-secrets-init');
   t.at('openwebui-preflight','Check the Open WebUI settings','With the openwebui profile.','svc:openwebui-preflight'); t.go('openwebui-db-init','postgres','Create the openwebui database','With its own role.','svc:openwebui-db-init'); t.at('lens-preflight','Check the Lens secrets','With the lens profile.','svc:lens-preflight');
   t.at('pgvector-secrets-init','Copy the vector secrets','With dev. Includes the LiteLLM master key.','svc:pgvector-secrets-init'); t.go('pgvector-migrate','vector-postgres','Apply the schema','Before the connector starts.','svc:pgvector-migrate'); t.go('pgvector-access-init','vector-postgres','Create the exporter’s role','','svc:pgvector-access-init'); }},
 {g:'Around the request',id:'weights',n:'Fetch the local models',c:['decider'],fix:{},need:()=>['dev','bge-m3'],s:'Two one-shot jobs have internet access, so the model servers never need it.',
  run(t,S){ t.at('bge-m3-preflight','Check the settings','No network. Refuses a weak key or a wrong address.',R.bgepre); t.go('bge-m3-download','hf','Download BAAI/bge-m3','One pinned revision. A complete local copy is kept if the hub is down.',R.bgedl); t.back('hf','bge-m3-download','About 2.3 GB of weights','Into the bge-m3-models volume.','compose.optional.yml|2.3 GB of weights'); t.go('bge-m3-download','bge-m3','Start offline','Reads the volume, read-only.','compose.optional.yml|bge-m3-models:/models:ro'); if(S.decider==='off'){ t.at('bge-m3','GPU host not connected','Connect it to follow the Decider download too.',R.decdl); return; } t.go('decider-download','hf','Download the Decider','On the separate GPU host, at a pinned commit.',R.decdl); t.back('hf','decider-download','Weights and tokenizer','',R.decdl); t.go('decider-download','decider','Start offline','On a GPU of its own.',R.decdl); }},
 {g:'Around the request',id:'scan',n:'Scan the running images',c:[],need:()=>['security'],s:'Daily at 02:45 by default. It cannot stop or change a container.',
  run(t,S){ t.go('image-security-monitor','image-security-docker-proxy','List running images','Read-only, POST disabled.',R.scan); t.go('image-security-monitor','feeds','Scan each digest','Trivy with a fresh database, plus the CISA known-exploited list.',R.scan); t.back('feeds','image-security-monitor','Findings','',R.scan); t.bg('image-security-monitor','node-exporter','Write metrics to a file','Handed over through var/security-metrics.',R.textfile); t.bg('prometheus','node-exporter','Scrape them','',R.textfile); t.bg('grafana','prometheus','Raise alerts','Fixable criticals, known exploits and stale scans.','grafana/alerting/image-security.yml|image-security-kev'); }},
 {g:'Around the request',id:'docs',n:'Read the documentation site',c:[],need:()=>['docs'],s:'Static pages built into an image. No login, no secrets, no other service.',
  run(t,S){ t.go('browser','traefik','GET DOCS_HOST','',R.docsr); t.go('traefik','docs','GET and HEAD only','Adds a strict content security policy.',R.docsr); t.back('docs','traefik','Page','The newest 5 releases plus dev.','compose.optional.yml|DOCS_RELEASES:'); t.back('traefik','browser','Page','',R.docsr); }},
];
function owIn(t,what){ t.go('browser','traefik',what,'HTTPS to OPENWEBUI_HOST.',R.howui); if(t.S.fault==='rate') t.stop('traefik','browser','429 Too Many Requests','Open WebUI shares the same edge limits.',R.rate); t.go('traefik','openwebui','Route by hostname','Forged identity headers are removed here too.',R.strip); t.go('openwebui','postgres','Load the chat','Its own openwebui database and role. Unlike LiteLLM, it keeps full chat history.',R.owdb); }
function owGw(t){ const S=t.S,gw='litellm-prod';
 if(S.identity==='entra'){ t.go('openwebui',gw,'Send the person’s Entra token','Goes straight to port 4000, not through Traefik.',R.owscope); t.go(gw,'entra','Fetch signing keys','Checks issuer and audience. The token only proves who it is.',R.owjwt); t.back('entra',gw,'Keys','',R.owjwt); auth(t,gw,'openwebui',{auth:'Look up the person’s models',authD:'From LiteLLM teams or the person’s own key. Needs an Enterprise licence.',authR:R.owjwt,deny:'403: no licence, or the person is in no team. It does not fall back to the shared key.'}); }
 else { t.go('openwebui',gw,'Shared key plus user headers','Straight to port 4000, not through Traefik, with X-OpenWebUI-User-Id and -Email.',R.owbase); auth(t,gw,'openwebui',{auth:'Check key, match the person',authD:'The ID header becomes the LiteLLM user and the email becomes the customer.',authR:R.owhead}); } }
function owOut(t,d){ t.go('openwebui','postgres','Save the chat','',R.owdb); t.back('openwebui','traefik','Response','',R.howui); t.back('traefik','browser','Shown to the person',d||'',R.howui); }

const CONTROLS={
 gw:['Gateway',[['litellm-prod','prod'],['litellm-dev','dev']]],
 guard:['Request selects masking',[[false,'No'],[true,'Yes']],S=>S.gw==='litellm-prod'],
 assist:['Local PII model',[[false,'Off'],[true,'On']],S=>S.gw==='litellm-dev'||S.guard],
 restore:['Reversible masking',[[false,'Off'],[true,'On']],S=>S.gw==='litellm-dev'||S.guard],
 pick:['Tier comes from',[['classify','Classifier'],['keyword','Keyword'],['pinned','Pinned session']]],
 decider:['GPU host',[['off','Not connected'],['ok','Answers'],['slow','Too slow']]],
 provider:['Provider',[['bedrock','Bedrock'],['azure','Azure'],['vertex','Vertex']]],
 cache:['Cache',[['hit','Match'],['miss','No match']]],
 host:['Website',[['ok','Allowed'],['denied','Denied']]],
 autoindex:['Auto-index',[[true,'On'],[false,'Off']]],
 identity:['Identity',[['key','Shared key'],['entra','Entra token']]],
 agentroute:['Route',[['pipe','A2A pipe'],['model','Model name']]],
 fault:['Problem',[['none','None'],['rate','Too many requests'],['key','Not allowed'],['limit','Key limit or budget']]],
};
const DEFAULTS={gw:'litellm-prod',guard:false,pick:'classify',decider:'ok',provider:'bedrock',cache:'hit',host:'ok',autoindex:true,identity:'key',agentroute:'pipe',fault:'none',assist:false,restore:false};
const pathById=id=>PATHS.find(p=>p.id===id);
function effective(p,S){ return {...S,...(p.fix||{}),fault:p.c.includes('fault')?S.fault:'none',guard:p.c.includes('guard')?S.guard:false,assist:p.c.includes('assist')?S.assist:false,restore:p.c.includes('restore')?S.restore:false}; }
function trace(p,S0){ const S=effective(p,S0), t=tracer(S); t.end='done'; try{ p.run(t,S,S.gw); }catch(e){ if(!(e instanceof Stop)) throw e; } return {hops:t.hops,end:t.end,S}; }
