"""Run post-upgrade, read-mostly regression checks for the LiteLLM stack."""

from __future__ import annotations

import base64
import http.client
import json
import os
import secrets
import ssl
import string
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib import error as urlerror
from urllib import request as urlrequest

import truststore

from maintenance_common import (
    LOG,
    SCRIPTS_DIR,
    ScriptError,
    capture,
    compose,
    compose_capture,
    container_http_request,
    container_environment,
    container_secret,
    env_or_dotenv,
    verification_chat_model,
    fail,
    public_host,
    require_docker,
    run_main,
    run_python_script,
    service_is_running,
)
from maintenance_contracts import traefik_dynamic_config_failures
import xberg_allowlist
from commands.lens import check_status as check_lens_status

ALL_CHECKS = (
    "compose-config", "compose-health", "network-exposure", "prod-auth", "dev-auth", "isolation",
    "dev-vllm-embedding", "coding-routing", "pgvector", "presidio", "searxng", "xberg-mcp", "xberg-access",
    "xberg-egress", "lens", "observability", "logs",
)
USAGE = """Usage: scripts/maintenance.py upgrade verify [--only CHECK[,CHECK...]] [--skip CHECK[,CHECK...]] [--list]

Runs a safe, non-destructive post-upgrade regression suite against the
already-running Compose stack. Start the desired profile(s) first:

  docker compose --profile prod up -d
  docker compose --profile dev up -d

Checks (run in this order unless filtered):
  compose-config compose-health network-exposure prod-auth dev-auth isolation
  dev-vllm-embedding coding-routing pgvector presidio searxng xberg-mcp
  xberg-access xberg-egress lens observability logs

`xberg-access` creates two short-lived production keys, one with the `xberg`
MCP grant and one without, calls each Xberg tool through /xberg/mcp, checks
how the gateway attributes forwarded Open WebUI user headers, and deletes the
keys. With VERIFY_CHAT_MODEL (or a provider model) it also runs a chat that
calls an Xberg tool.

The `lens` check verifies Lens health and each gateway's Lens connection when
the optional lens profile is running, and otherwise that the gateways run
without a Lens connection.
Prometheus, Grafana, Loki, and Alloy are core services: `compose-health`,
`observability`, and `logs` fail when they are not running. `logs` also checks
that gateway spans reach Loki as {job="traces"} lines through Alloy.

Options:
  --only CHECK[,CHECK...]  Run only the listed checks (comma-separated)
  --skip CHECK[,CHECK...]  Run every check except the listed ones
  --list                   Print the available check names and exit
  -h, --help               Print this help and exit
"""

# Core observability services (no profile).
CORE_OBSERVABILITY_SERVICES = ("prometheus", "loki", "alloy", "grafana")
TRACE_HINT = "check that alloy runs and that the gateway's OTEL_ENDPOINT is http://alloy:4317"

# Arguments for each tool in litellm/config.base.yaml's xberg allowed_tools,
# by the gateway's namespaced name. detect_mime_type takes only a local path,
# which Xberg refuses on its MCP HTTP transport, so a granted call reaches
# Xberg and returns Xberg's refusal rather than the gateway's.
XBERG_TOOL_ARGUMENTS: dict[str, dict[str, object]] = {
    "xberg-detect_mime_type": {"path": "/etc/hostname"},
    "xberg-extract": {"input": {"kind": "uri", "uri": "https://docs.xberg.io/guides/docker/"}},
    "xberg-get_version": {},
    "xberg-list_formats": {},
}
XBERG_TOOLS_WITH_RESULT = ("xberg-extract", "xberg-get_version", "xberg-list_formats")
MCP_GRANT_REFUSAL = "not allowed to access the requested MCP servers"
OPENWEBUI_USER_HEADERS = ("X-OpenWebUI-User-Id", "X-OpenWebUI-User-Email")
# Runs in the litellm-prod container, which shares the internal network with
# Open WebUI, so the identity headers reach the gateway without Traefik's
# strip. The request comes on stdin, keeping the key out of the process list.
INTERNAL_REQUEST_PROGRAM = """
import json
import sys
import urllib.error
import urllib.request

config = json.load(sys.stdin)
request = urllib.request.Request(
    config["url"], data=json.dumps(config["payload"]).encode(), headers=config["headers"], method="POST"
)
try:
    with urllib.request.urlopen(request, timeout=config["timeout"]) as response:
        status, body = response.status, response.read()
except urllib.error.HTTPError as error:
    status, body = error.code, error.read()
except urllib.error.URLError:
    status, body = 0, b""
print(json.dumps({"status": status, "body": body.decode(errors="replace")}))
""".strip()
SPEND_ROWS_QUERY = """SELECT call_type, COALESCE("user", ''), COALESCE(end_user, ''),
       COALESCE(mcp_namespaced_tool_name, ''), status
  FROM "LiteLLM_SpendLogs"
 WHERE metadata->>'user_api_key_alias' = :'alias';
"""


def mcp_messages(body: bytes | str) -> list[dict[str, object]]:
    """Return the JSON-RPC messages of an MCP response, sent as JSON or as server-sent events."""
    text = body.decode(errors="replace") if isinstance(body, bytes) else body
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = []
        for line in text.splitlines():
            if line.startswith("data:") and line[5:].strip():
                try:
                    parsed.append(json.loads(line[5:]))
                except json.JSONDecodeError:
                    continue
    items = parsed if isinstance(parsed, list) else [parsed]
    return [item for item in items if isinstance(item, dict)]


def mcp_outcome(status: int, messages: list[dict[str, object]]) -> str:
    """Classify an MCP tools/call response as 'refused', 'error', or 'ok'."""
    if status == 403 or MCP_GRANT_REFUSAL in json.dumps(messages):
        return "refused"
    if status != 200 or not messages or "error" in messages[0]:
        return "error"
    result = messages[0].get("result")
    if not isinstance(result, dict) or result.get("isError"):
        return "error"
    return "ok"



def usage(stream: object = sys.stdout) -> None:
    print(USAGE, file=stream, end="")


def services_without_output(services: list[str]) -> set[str]:
    """Return the services whose containers have written no log line at all.

    Lens, for example, logs nothing in normal operation, so a log pipeline
    cannot be expected to hold lines for it.
    """
    silent: set[str] = set()
    for service in services:
        result = compose(["logs", "--no-log-prefix", "--tail", "1", service], capture_output=True, check=False)
        if result.returncode == 0 and not (result.stdout or "").strip():
            silent.add(service)
    return silent


class Suite:
    def __init__(self) -> None:
        self.prod_host = public_host("LITELLM_PROD_HOST")
        self.dev_host = public_host("LITELLM_DEV_HOST")
        self.grafana_host = public_host("GRAFANA_HOST")
        # Former public SearXNG name; the probe proves Traefik no longer routes it.
        self.searxng_legacy_host = "search." + public_host("STACK_DOMAIN")
        self.prod_url, self.dev_url = f"https://{self.prod_host}", f"https://{self.dev_host}"
        self.grafana_url = f"https://{self.grafana_host}"
        self.prod_running, self.dev_running = service_is_running("litellm-prod"), service_is_running("litellm-dev")
        self.nonce = ""
        self.nonce_service = ""
        self._tls_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._mkcert_context: ssl.SSLContext | None = None
        self._mkcert_checked = False

    @staticmethod
    def pass_(message: str) -> None:
        LOG.info(f"PASS: {message}")

    @staticmethod
    def fail_(message: str) -> None:
        LOG.error(f"FAIL: {message}")

    @staticmethod
    def skip(message: str) -> int:
        LOG.info(f"SKIP: {message}")
        return 2

    @staticmethod
    def info(message: str) -> None:
        LOG.info(f"INFO: {message}")

    @staticmethod
    def mkcert_root_ca() -> Path | None:
        configured = os.environ.get("CAROOT")
        if configured:
            root = Path(configured).expanduser()
        elif os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA")
            root = (
                Path(local_app_data)
                if local_app_data
                else Path.home() / "AppData" / "Local"
            ) / "mkcert"
        elif os.environ.get("XDG_DATA_HOME"):
            root = Path(os.environ["XDG_DATA_HOME"]).expanduser() / "mkcert"
        elif sys.platform == "darwin":
            root = Path.home() / "Library" / "Application Support" / "mkcert"
        else:
            root = Path.home() / ".local" / "share" / "mkcert"
        candidate = root / "rootCA.pem"
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
        return None

    def _open_request(
        self,
        url: str,
        method: str,
        headers: dict[str, str] | None,
        payload: object | None,
        timeout: int,
    ) -> tuple[int, dict[str, str], bytes]:
        data = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else None
        request = urlrequest.Request(url, data=data, headers=headers or {}, method=method)
        context = self._mkcert_context or self._tls_context
        try:
            with urlrequest.urlopen(request, timeout=timeout, context=context) as response:
                return response.status, dict(response.headers.items()), response.read()
        except urlerror.HTTPError as response:
            return response.code, dict(response.headers.items()), response.read()
        except (urlerror.URLError, OSError, http.client.HTTPException) as initial_error:
            reason = (
                initial_error.reason
                if isinstance(initial_error, urlerror.URLError)
                else initial_error
            )
            if (
                not isinstance(reason, ssl.SSLCertVerificationError)
                or self._mkcert_checked
            ):
                return 0, {}, b""
            self._mkcert_checked = True
            candidate = self.mkcert_root_ca()
            if candidate is None:
                return 0, {}, b""
            self._mkcert_context = ssl.create_default_context(cafile=str(candidate))
            try:
                with urlrequest.urlopen(
                    request,
                    timeout=timeout,
                    context=self._mkcert_context,
                ) as response:
                    return response.status, dict(response.headers.items()), response.read()
            except urlerror.HTTPError as response:
                return response.code, dict(response.headers.items()), response.read()
            except (urlerror.URLError, OSError, http.client.HTTPException):
                return 0, {}, b""

    def request(self, url: str, method: str = "GET", headers: dict[str, str] | None = None,
                payload: object | None = None, timeout: int = 30) -> tuple[int, object | None]:
        status, _, body = self._open_request(url, method, headers, payload, timeout)
        try:
            return status, json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return status, None

    def request_with_headers(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        payload: object | None = None,
        timeout: int = 30,
    ) -> tuple[int, dict[str, str], object | None]:
        status, response_headers, body = self._open_request(url, method, headers, payload, timeout)
        try:
            return status, {key.lower(): value for key, value in response_headers.items()}, json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return status, {key.lower(): value for key, value in response_headers.items()}, None

    @staticmethod
    def vector_generation_query() -> str:
        return """SELECT COALESCE(
  FLOOR(EXTRACT(EPOCH FROM MAX(created_at)) * 1000000)::bigint,
  0
)
FROM embeddings
WHERE vector_store_id = 'sme-knowledge'
  AND metadata->>'indexed_by' = 'xberg-auto-index'
  AND metadata->>'source' = 'https://docs.xberg.io/guides/docker/';"""

    @staticmethod
    def vector_count_query() -> str:
        return """SELECT COUNT(*) FROM embeddings
WHERE vector_store_id = 'sme-knowledge'
  AND metadata->>'indexed_by' = 'xberg-auto-index'
  AND metadata->>'source' = 'https://docs.xberg.io/guides/docker/';"""

    def vector_scalar(self, query: str) -> str | None:
        result = compose(
            [
                "exec", "-T", "vector-postgres", "psql", "--no-psqlrc", "--quiet",
                "--tuples-only", "--no-align", "--username", "vector", "--dbname", "vector_store",
                "--command", query,
            ],
            capture_output=True,
            check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def master_key(self, service: str | None = None) -> str | None:
        service = service or ("litellm-dev" if self.dev_running else "litellm-prod" if self.prod_running else "")
        if not service:
            return None
        return container_secret(service, "LITELLM_MASTER_KEY") or None

    def auth_headers(self, service: str | None = None) -> dict[str, str] | None:
        key = self.master_key(service)
        return {"Authorization": f"Bearer {key}", "x-litellm-api-key": key} if key else None

    def grafana_admin_password(self) -> str | None:
        if not service_is_running("grafana"):
            return None
        return container_secret("grafana", "GRAFANA_ADMIN_PASSWORD") or None

    @staticmethod
    def basic_headers(password: str) -> dict[str, str]:
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        return {"Authorization": f"Basic {token}"}

    def grafana_headers(self) -> dict[str, str] | None:
        password = self.grafana_admin_password()
        return self.basic_headers(password) if password else None

    def loki_streams(self, headers: dict[str, str], query: str, start: int, end: int,
                     limit: int = 5) -> list[object] | None:
        """Run a LogQL range query through Grafana's Loki data source proxy."""
        params = {"query": query, "start": f"{start}000000000", "end": f"{end}000000000", "limit": str(limit)}
        url = f"{self.grafana_url}/api/datasources/proxy/uid/loki/loki/api/v1/query_range?{urlencode(params)}"
        _, response = self.request(url, headers=headers)
        if not isinstance(response, dict) or response.get("status") != "success":
            return None
        result = response.get("data", {}).get("result") if isinstance(response.get("data"), dict) else None
        return result if isinstance(result, list) else None

    def check_compose_config(self) -> int:
        bad = False
        profiles = [("prod", "production"), ("dev", "development")]
        for profile, label in profiles:
            if compose(["--profile", profile, "config", "--quiet"], check=False).returncode == 0:
                self.pass_(f"{label} Compose profile config is valid")
            else:
                self.fail_(f"{label} Compose profile config failed validation")
                bad = True
        return int(bad)

    def compose_ps(self) -> list[dict[str, object]]:
        output = compose_capture(["ps", "--all", "--format", "json"])
        try:
            parsed = json.loads(output)
            return parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            return [json.loads(line) for line in output.splitlines() if line.strip()]

    def check_compose_health(self) -> int:
        try:
            containers = self.compose_ps()
        except (json.JSONDecodeError, ScriptError):
            self.fail_("docker compose ps failed")
            return 1
        if not containers:
            self.fail_("no Compose services are known to this project; start a profile first")
            return 1
        states = {str(item.get("Service")): str(item.get("State")) for item in containers}
        bad = False
        shared = ["traefik", "postgres", "presidio-analyzer", "presidio-anonymizer", "searxng", "xberg",
                  *CORE_OBSERVABILITY_SERVICES]
        jobs = ["postgres-init", "pgvector-migrate", "pgvector-secrets-init", "prometheus-secrets-init", "xberg-secrets-init", "grafana-db-init", "lens-preflight"]
        if states.get("lens") == "running":
            shared += ["lens-clickhouse", "lens"]
        for service in shared:
            if states.get(service) != "running":
                self.fail_(f"shared service '{service}' is not running (state: {states.get(service, 'missing')})")
                bad = True
        for item in containers:
            if item.get("Health") == "unhealthy":
                self.fail_(f"unhealthy service(s): {item.get('Service')}")
                bad = True
        for job in jobs:
            for item in containers:
                if item.get("Service") == job and str(item.get("ExitCode", "")) not in {"", "0"}:
                    self.fail_(f"one-off job '{job}' exited with code {item.get('ExitCode')}")
                    bad = True
        if self.prod_running and states.get("litellm-prod") != "running":
            self.fail_("litellm-prod is not running")
            bad = True
        if self.dev_running and states.get("litellm-dev") != "running":
            self.fail_("litellm-dev is not running")
            bad = True
        if not bad:
            self.pass_("Compose services report expected running/health state")
        return int(bad)

    def check_network_exposure(self) -> int:
        try:
            containers = self.compose_ps()
            leaks = [
                str(item.get("Service"))
                for item in containers
                if item.get("Service") != "traefik"
                and any(publisher.get("URL") for publisher in (item.get("Publishers") or []) if isinstance(publisher, dict))
            ]
        except (json.JSONDecodeError, ScriptError):
            self.fail_("docker compose ps failed")
            return 1
        if leaks:
            self.fail_(f"service(s) unexpectedly publish ports to the host: {' '.join(leaks)}")
            return 1
        self.pass_("only traefik publishes ports to the host")
        return 0

    def profile_auth(self, label: str, url: str) -> int:
        headers = self.auth_headers()
        if not headers:
            self.fail_(f"{label}: could not read LITELLM_MASTER_KEY")
            return 1
        bad = False
        for authorised, expected in ((False, 401), (True, 200)):
            selected = {"Authorization": headers["Authorization"]} if authorised else {}
            status, _ = self.request(f"{url}/v1/models", headers=selected)
            if status == expected:
                self.pass_(f"{label}: {'authenticated' if authorised else 'unauthenticated'} request returned HTTP {expected}")
            else:
                self.fail_(f"{label}: {'authenticated' if authorised else 'unauthenticated'} request returned HTTP {status} (expected {expected})")
                bad = True
        return int(bad)

    def check_prod_auth(self) -> int:
        return self.skip("prod-auth: litellm-prod is not running") if not self.prod_running else self.profile_auth("production", self.prod_url)

    def check_dev_auth(self) -> int:
        return self.skip("dev-auth: litellm-dev is not running") if not self.dev_running else self.profile_auth("development", self.dev_url)

    def check_isolation(self) -> int:
        if not self.prod_running or not self.dev_running:
            return self.skip("isolation: requires both litellm-prod and litellm-dev running")
        headers = self.auth_headers()
        if not headers:
            self.fail_("isolation: could not read LITELLM_MASTER_KEY")
            return 1
        bad = False
        database_query = "SELECT datname FROM pg_database WHERE datname IN ('litellm_prod','litellm_dev')"
        database_result = compose(
            [
                "exec", "-T", "postgres", "psql",
                "--username", container_environment("postgres", "POSTGRES_USER"),
                "--dbname", "postgres", "--tuples-only", "--no-align",
                "--command", database_query,
            ],
            capture_output=True,
            check=False,
        )
        databases = database_result.stdout
        if database_result.returncode:
            self.fail_("isolation: could not query postgres for litellm_prod/litellm_dev")
            bad = True
        elif {"litellm_prod", "litellm_dev"} <= set(databases.split()):
            self.pass_("isolation: litellm_prod and litellm_dev exist as separate databases")
        else:
            self.fail_("isolation: expected both litellm_prod and litellm_dev databases to exist")
            bad = True
        status, prod = self.request(f"{self.prod_url}/v1/models", headers={"Authorization": headers["Authorization"]})
        status2, dev = self.request(f"{self.dev_url}/v1/models", headers={"Authorization": headers["Authorization"]})
        prod_models = {item.get("id") for item in prod.get("data", []) if isinstance(item, dict)} if isinstance(prod, dict) else set()
        dev_models = {item.get("id") for item in dev.get("data", []) if isinstance(item, dict)} if isinstance(dev, dict) else set()
        if not prod_models or not dev_models:
            self.fail_("isolation: could not read model lists from one or both profiles")
            bad = True
        else:
            dev_only = dev_models - prod_models
            if dev_only: self.pass_("isolation: development declares model(s) not present in production")
            else: self.info("isolation: no development-only models are currently configured")
            for model in dev_only:
                result, _ = self.request(f"{self.prod_url}/v1/chat/completions", "POST", {"Authorization": headers["Authorization"], "Content-Type": "application/json"}, {"model": model, "messages": [{"role": "user", "content": "ping"}]})
                if result // 100 != 4:
                    self.fail_(f"isolation: production unexpectedly returned HTTP {result} for dev-only model")
                    bad = True
            if dev_only and not bad:
                self.pass_("isolation: production rejects every development-only model")
            prod_only = prod_models - dev_models
            if prod_only:
                accepted = True
                for model in prod_only:
                    result, _ = self.request(
                        f"{self.dev_url}/v1/chat/completions",
                        "POST",
                        {"Authorization": headers["Authorization"], "Content-Type": "application/json"},
                        {"model": model, "messages": [{"role": "user", "content": "ping"}]},
                    )
                    if result // 100 != 4:
                        self.fail_(f"isolation: development unexpectedly returned HTTP {result} for production-only model")
                        accepted = False
                        bad = True
                if accepted:
                    self.pass_("isolation: development rejects every production-only model")
        _, stores = self.request(f"{self.prod_url}/vector_store/list", headers={"Authorization": headers["Authorization"]})
        if isinstance(stores, dict) and stores.get("data") == []:
            self.pass_("isolation: production lists no pgvector stores")
        else:
            self.fail_("isolation: production unexpectedly lists vector stores")
            bad = True
        return int(bad)

    def check_dev_vllm_embedding(self) -> int:
        if not self.dev_running: return self.skip("dev-vllm-embedding: litellm-dev is not running")
        headers = self.auth_headers()
        if not headers: self.fail_("dev-vllm-embedding: could not read LITELLM_MASTER_KEY"); return 1
        dimensions = 0
        for attempt in range(2):
            _, data = self.request(f"{self.dev_url}/v1/embeddings", "POST", {"Authorization": headers["Authorization"], "Content-Type": "application/json"}, {"model": "bge-m3", "input": "litellm upgrade verification probe"}, 90)
            dimensions = len(data.get("data", [{}])[0].get("embedding", [])) if isinstance(data, dict) else 0
            if dimensions == 1024: break
            if attempt == 0: time.sleep(15)
        if dimensions == 1024:
            self.pass_("dev-vllm-embedding: bge-m3 returned a 1024-dimension embedding")
            return 0
        self.fail_(f"dev-vllm-embedding: bge-m3 returned an unexpected embedding (dimensions: {dimensions or 'none'})")
        return 1

    def check_coding_routing(self) -> int:
        if not self.dev_running:
            return self.skip("coding-routing: litellm-dev is not running")
        headers = self.auth_headers()
        if not headers:
            self.fail_("coding-routing: could not read LITELLM_MASTER_KEY")
            return 1
        decision_status, decision = self.request(
            f"{self.dev_url}/v1/systemone",
            "POST",
            {
                "Authorization": headers["Authorization"],
                "Content-Type": "application/json",
            },
            {
                "model": "strands-decider",
                "state": "Refactor authentication across several modules and preserve compatibility.",
                "questions": {
                    "tier": {
                        "type": "choice",
                        "instructions": "Choose the required coding effort.",
                        "criteria": {
                            "SIMPLE": "Small local and reversible change",
                            "MEDIUM": "Bounded multi-step implementation",
                            "COMPLEX": "Cross-module or compatibility work",
                            "REASONING": "Security, data-loss, or architecture risk",
                        },
                    }
                },
            },
            30,
        )
        tier = (
            decision.get("answers", {}).get("tier", {}).get("choice")
            if isinstance(decision, dict)
            else None
        )
        if decision_status != 200 or tier not in {
            "SIMPLE", "MEDIUM", "COMPLEX", "REASONING"
        }:
            self.fail_(
                "coding-routing: Strands Decider probe failed "
                f"(HTTP {decision_status}, tier {tier or 'none'})"
            )
            return 1
        self.nonce = "probe-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(16))
        status, response_headers, response = self.request_with_headers(
            f"{self.dev_url}/v1/chat/completions",
            "POST",
            {"Authorization": headers["Authorization"], "Content-Type": "application/json"},
            {
                "model": "claude-router",
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Analyze this software architecture and compare its tradeoffs. "
                            f"Request reference: {self.nonce}"
                        ),
                    }
                ],
                "temperature": 0,
                "max_tokens": 32,
            },
            120,
        )
        routed_model = response.get("model", "") if isinstance(response, dict) else ""
        choices = response.get("choices", []) if isinstance(response, dict) else []
        classifier_cause = response_headers.get("x-litellm-complexity-router-cause", "")
        if (
            status == 200
            and isinstance(routed_model, str)
            and bool(routed_model)
            and choices
            and classifier_cause == "jev_classifier"
        ):
            self.nonce_service = "litellm-dev"
            self.pass_("coding-routing: the Strands Decider classified a request and LiteLLM Auto Router completed it")
            return 0
        self.fail_(
            "coding-routing: Auto Router did not use the Strands Decider classifier "
            f"(HTTP {status}, model {routed_model or 'none'}, cause {classifier_cause or 'none'})"
        )
        return 1

    def check_pgvector(self) -> int:
        if not self.dev_running: return self.skip("pgvector: litellm-dev is not running")
        if not service_is_running("litellm-pgvector"): return self.skip("pgvector: litellm-pgvector is not running")
        if run_python_script(SCRIPTS_DIR / "maintenance.py", ["check", "pgvector"]).returncode == 0: return 0
        self.fail_("pgvector: maintenance.py check pgvector reported a failure")
        return 1

    def check_presidio(self) -> int:
        if not service_is_running("presidio-analyzer"): return self.skip("presidio: presidio-analyzer is not running")
        if not service_is_running("presidio-anonymizer"): return self.skip("presidio: presidio-anonymizer is not running")
        text = "My name is Jordan Example and I work at Example Client Limited."
        status, body = container_http_request(
            "presidio-analyzer",
            "http://localhost:3000/analyze",
            method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"text": text, "language": "en"}).encode(),
        )
        try:
            analysis = json.loads(body) if status == 200 else None
        except json.JSONDecodeError: self.fail_("presidio: could not reach the analyzer API"); return 1
        if not isinstance(analysis, list):
            self.fail_("presidio: could not reach the analyzer API")
            return 1
        entities = {item.get("entity_type") for item in analysis if isinstance(item, dict)}
        bad = False
        if "PERSON" in entities: self.pass_("presidio: analyzer detected a PERSON entity")
        else: self.fail_("presidio: analyzer did not detect the PERSON entity in the probe text"); bad = True
        if "ORGANIZATION" not in entities: self.pass_("presidio: analyzer did not detect an ORGANIZATION entity (intentional current configuration)")
        else: self.fail_("presidio: analyzer unexpectedly detected an ORGANIZATION entity"); bad = True
        anonymize_status, anonymize_body = container_http_request(
            "presidio-analyzer",
            "http://presidio-anonymizer:3000/anonymize",
            method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"text": text, "analyzer_results": analysis}).encode(),
        )
        try:
            anonymized_payload = json.loads(anonymize_body) if anonymize_status == 200 else {}
            anonymized = anonymized_payload.get("text", "") if isinstance(anonymized_payload, dict) else ""
        except json.JSONDecodeError:
            self.fail_("presidio: could not reach the anonymizer API")
            return 1
        if anonymized and "Jordan Example" not in anonymized and "Example Client Limited" in anonymized:
            self.pass_("presidio: anonymizer masked the PERSON name and left the organization name intact")
        else:
            self.fail_("presidio: anonymizer output did not match the expected masking behavior")
            bad = True
        # German and French pipelines (presidio/Dockerfile) and the placeholder
        # allow-list the pii-assist guardrail adds to every gateway analysis.
        for language, probe in (
            ("de", "Bitte rufen Sie Frau Brunhilde Beispiel in München an."),
            ("fr", "Veuillez appeler Madame Brunhilde Exemple à Lyon."),
        ):
            status, body = container_http_request(
                "presidio-analyzer",
                "http://localhost:3000/analyze",
                method="POST",
                headers={"Content-Type": "application/json"},
                data=json.dumps({"text": probe + " <LOCATION>", "language": language,
                                 "allow_list": [r"^[\W_]*(?-i:LOCATION)[\W_]*$"], "allow_list_match": "regex"}).encode(),
            )
            try:
                found = json.loads(body) if status == 200 else None
            except json.JSONDecodeError:
                found = None
            person = any(
                isinstance(item, dict) and item.get("entity_type") == "PERSON"
                and "Brunhilde" in probe[item.get("start", 0):item.get("end", 0)]
                for item in found or []
            )
            placeholder = any(isinstance(item, dict) and item.get("start", 0) >= len(probe) for item in found or [])
            if isinstance(found, list) and person and not placeholder:
                self.pass_(f"presidio: {language} analysis found the PERSON name and ignored a placeholder")
            else:
                self.fail_(f"presidio: {language} analysis is unavailable or did not behave as expected")
                bad = True
        headers = self.auth_headers()
        if headers:
            # The eu-data-protection policy is the dev-only pii-policy capability
            # (register entry D2P-023): dev attaches it, prod attaches no policy.
            # /policies/resolve returns the names sorted, so compare them as a
            # set; the repository contract pins the order in the policy file.
            expected = {"prod": [], "dev": sorted(["pii-assist", "presidio-pii", "pii-restore"])}
            for profile, running, url in (("prod", self.prod_running, self.prod_url), ("dev", self.dev_running, self.dev_url)):
                if not running:
                    continue
                status, resolution = self.request(f"{url}/policies/resolve", "POST",
                                                  {"Authorization": headers["Authorization"], "Content-Type": "application/json"},
                                                  {"model": verification_chat_model() or "strands-decider"})
                guards = resolution.get("effective_guardrails") if status == 200 and isinstance(resolution, dict) else None
                if isinstance(guards, list) and sorted(guards) == expected[profile]:
                    self.pass_(f"presidio: {profile} policy resolution applies {expected[profile] or 'no guardrails'}")
                else:
                    self.fail_(
                        f"presidio: {profile} policy resolution should apply {expected[profile] or 'no guardrails'}: "
                        f"HTTP {status}, {guards}"
                    )
                    bad = True
        return int(bad)

    def check_searxng(self) -> int:
        if not service_is_running("searxng"): return self.skip("searxng: searxng is not running")
        headers = self.auth_headers()
        if not headers: self.fail_("searxng: could not read LITELLM_MASTER_KEY"); return 1
        bad = False
        container_id = compose_capture(["ps", "-q", "searxng"]).strip()
        try:
            inspected = json.loads(capture(["docker", "inspect", container_id]))[0]
        except (json.JSONDecodeError, IndexError, ScriptError):
            self.fail_("searxng: could not inspect the searxng container"); return 1
        labels = inspected.get("Config", {}).get("Labels") or {}
        networks = {
            str(name).rpartition("_")[2]
            for name in (inspected.get("NetworkSettings", {}).get("Networks") or {})
        }
        published = [
            binding
            for bindings in (inspected.get("NetworkSettings", {}).get("Ports") or {}).values()
            for binding in (bindings or [])
        ]
        if any(str(key).startswith("traefik.") for key in labels) or "edge" in networks or published:
            self.fail_("searxng: container is exposed (Traefik labels, edge network, or published port)"); bad = True
        else:
            self.pass_("searxng: container has no Traefik route, edge network, or published port")
        # Inspect the file-provider config Traefik actually loaded, so routes to
        # SearXNG under any hostname are caught, not just the legacy one.
        dynamic = compose(["exec", "-T", "traefik", "cat", "/etc/traefik/dynamic.yml"], capture_output=True, check=False)
        if dynamic.returncode:
            self.fail_("searxng: could not read Traefik's loaded dynamic configuration"); bad = True
        elif traefik_dynamic_config_failures(str(dynamic.stdout)):
            self.fail_("searxng: Traefik dynamic configuration routes to SearXNG"); bad = True
        else:
            self.pass_("searxng: Traefik dynamic configuration has no SearXNG route")
        # Probe through a gateway hostname that is actually deployed; Traefik
        # selects routers by Host header, so this proves the legacy name is unrouted.
        gateway = next((url for running, url in ((self.prod_running, self.prod_url), (self.dev_running, self.dev_url)) if running), None)
        if gateway is None:
            self.info("searxng: skipping the legacy-hostname probe because no LiteLLM gateway is running")
        else:
            status, _ = self.request(f"{gateway}/", headers={"Host": self.searxng_legacy_host})
            if status == 404:
                self.pass_(f"searxng: Traefik does not route {self.searxng_legacy_host} (HTTP 404)")
            else:
                self.fail_(f"searxng: Traefik returned HTTP {status} for {self.searxng_legacy_host} via {gateway} (expected 404)"); bad = True
        for name, running, url in (("prod", self.prod_running, self.prod_url), ("dev", self.dev_running, self.dev_url)):
            if not running: continue
            status, _ = self.request(f"{url}/v1/search/searxng-search", "POST", {"Content-Type": "application/json"}, {"query": "litellm upgrade verification", "max_results": 1})
            if status == 401: self.pass_(f"searxng: {name} unauthenticated search request returned HTTP 401")
            else: self.fail_(f"searxng: {name} unauthenticated search request returned HTTP {status} (expected 401)"); bad = True
            _, response = self.request(
                f"{url}/v1/search/searxng-search",
                "POST",
                {"Authorization": headers["Authorization"], "Content-Type": "application/json"},
                {"query": "litellm upgrade verification", "max_results": 1},
            )
            if isinstance(response, dict) and "results" in response:
                self.pass_(f"searxng: {name} authenticated search returned a results payload")
            else:
                self.fail_(f"searxng: {name} authenticated search did not return a results payload")
                bad = True
        return int(bad)

    def check_xberg_mcp(self) -> int:
        if not service_is_running("xberg"): return self.skip("xberg-mcp: xberg is not running")
        headers = self.auth_headers()
        if not headers:
            self.fail_("xberg-mcp: could not read LITELLM_MASTER_KEY")
            return 1
        if not headers["x-litellm-api-key"]:
            self.fail_("xberg-mcp: LITELLM_MASTER_KEY is empty")
            return 1
        bad = False
        for name, running, url in (("prod", self.prod_running, self.prod_url), ("dev", self.dev_running, self.dev_url)):
            if not running:
                continue
            status, _ = container_http_request(
                f"litellm-{name}", "http://xberg:8001/mcp", method="POST",
                headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
            )
            if status == 401:
                self.pass_(f"xberg-mcp: Xberg refuses {name} network callers without its token")
            else:
                self.fail_(f"xberg-mcp: Xberg answered a {name} network caller without its token: HTTP {status} (expected 401)")
                bad = True
            status, _ = self.request(f"{url}/mcp-rest/tools/list?server_id=xberg")
            if status == 401:
                self.pass_(f"xberg-mcp: {name} unauthenticated tool discovery returned HTTP 401")
            else:
                self.fail_(f"xberg-mcp: {name} unauthenticated tool discovery returned HTTP {status} (expected 401)")
                bad = True
            discovery_status, tools = self.request(
                f"{url}/mcp-rest/tools/list?server_id=xberg",
                headers={"x-litellm-api-key": headers["x-litellm-api-key"]},
            )
            if discovery_status == 0:
                self.fail_(f"xberg-mcp: {name} authenticated tool discovery failed")
                bad = True
                continue
            names = sorted(item.get("name") for item in tools.get("tools", []) if isinstance(item, dict)) if isinstance(tools, dict) else []
            if names == ["detect_mime_type", "extract", "get_version", "list_formats"]:
                self.pass_(f"xberg-mcp: {name} exposes only the approved read-only tools")
            else:
                self.fail_(f"xberg-mcp: {name} tool list does not match the approved allowlist")
                bad = True
            generation_before = self.vector_scalar(self.vector_generation_query()) if name == "dev" else ""
            extract_payload = {
                "server_id": "xberg",
                "name": "extract",
                "arguments": {"input": {"kind": "uri", "uri": "https://docs.xberg.io/guides/docker/"}},
            }
            extract_status, response = self.request(
                f"{url}/mcp-rest/tools/call", "POST",
                {"x-litellm-api-key": headers["x-litellm-api-key"], "Content-Type": "application/json"},
                extract_payload,
                120,
            )
            if extract_status == 0:
                self.fail_(f"xberg-mcp: {name} Docker guide extraction request failed")
                bad = True
                continue
            evidence = json.dumps(response) if response is not None else ""
            if all(item in evidence for item in ("Official Docker images", "ghcr.io/xberg-io/xberg:latest", "MCP server")):
                self.pass_(f"xberg-mcp: {name} extracted the expected official Docker guide content")
            else:
                self.fail_(f"xberg-mcp: {name} response did not contain the expected Docker guide evidence")
                bad = True
            if name == "dev":
                generation = generation_before
                for _ in range(60):
                    time.sleep(1)
                    generation = self.vector_scalar(self.vector_generation_query())
                    if generation != generation_before:
                        break
                indexed_count = self.vector_scalar(self.vector_count_query())
                if indexed_count is not None and indexed_count.isdigit() and int(indexed_count) > 0:
                    self.pass_(f"xberg-mcp: dev extract automatically indexed {indexed_count} chunk(s)")
                else:
                    self.fail_("xberg-mcp: dev extract did not create automatic index chunks")
                    bad = True
                repeat_generation_before = generation
                repeated_status, _ = self.request(
                    f"{url}/mcp-rest/tools/call", "POST",
                    {"x-litellm-api-key": headers["x-litellm-api-key"], "Content-Type": "application/json"},
                    extract_payload,
                    120,
                )
                if repeated_status == 0:
                    self.fail_("xberg-mcp: dev repeated extraction request failed")
                    bad = True
                generation = repeat_generation_before
                for _ in range(60):
                    time.sleep(1)
                    generation = self.vector_scalar(self.vector_generation_query())
                    if generation != repeat_generation_before:
                        break
                repeated_count = self.vector_scalar(self.vector_count_query())
                if (
                    indexed_count is not None
                    and repeated_count == indexed_count
                    and generation != repeat_generation_before
                ):
                    self.pass_("xberg-mcp: repeated dev extraction replaced chunks without duplicates")
                else:
                    self.fail_("xberg-mcp: repeated dev extraction changed the source chunk count")
                    bad = True
                search_url = f"{url}/v1/vector_stores/sme-knowledge/search"
                _, search = self.request(search_url, "POST",
                                          {"x-litellm-api-key": headers["x-litellm-api-key"], "Content-Type": "application/json"},
                                          {"query": "What Docker image runs the Xberg MCP server?", "max_num_results": 3}, 120)
                if "ghcr.io/xberg-io/xberg" in json.dumps(search):
                    self.pass_("xberg-mcp: automatically indexed content is searchable through LiteLLM")
                else:
                    self.fail_("xberg-mcp: automatically indexed Docker guide content was not searchable")
                    bad = True
                chat_model = verification_chat_model()
                if chat_model is None:
                    self.skip("xberg-mcp: no provider model is configured, so the semantic filter chat check was skipped")
                    continue
                semantic_status, semantic_headers, semantic_response = self.request_with_headers(
                    f"{url}/v1/chat/completions",
                    "POST",
                    {"x-litellm-api-key": headers["x-litellm-api-key"], "Content-Type": "application/json"},
                    {
                        "model": chat_model,
                        "messages": [{"role": "user", "content": "Use the appropriate tool to report the installed Xberg version."}],
                        "tools": [{"type": "mcp", "server_url": "litellm_proxy"}],
                        "tool_choice": "required",
                        "max_tokens": 128,
                    },
                    180,
                )
                filter_summary = semantic_headers.get("x-litellm-semantic-filter", "").replace(" ", "").replace("\r", "")
                filtered_tools = semantic_headers.get("x-litellm-semantic-filter-tools", "").replace(" ", "").replace("\r", "")
                choices = semantic_response.get("choices", []) if isinstance(semantic_response, dict) else []
                if semantic_status == 200 and filter_summary == "4->3" and "xberg-get_version" in filtered_tools and choices:
                    self.pass_("xberg-mcp: dev bge-m3 semantic filter reduced 4 tools to 3 and retained get_version")
                else:
                    self.fail_("xberg-mcp: dev bge-m3 semantic filter did not return the expected 4->3 selection")
                    bad = True
        return int(bad)

    def mcp_tool_call(self, key: str, tool: str, headers: dict[str, str] | None = None) -> tuple[int, list[dict[str, object]]]:
        """Call one tool on the production gateway's /xberg/mcp route through Traefik."""
        status, _, body = self._open_request(
            f"{self.prod_url}/xberg/mcp",
            "POST",
            {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                **(headers or {}),
            },
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": tool, "arguments": XBERG_TOOL_ARGUMENTS[tool]}},
            120,
        )
        return status, mcp_messages(body)

    def mcp_tool_list(self, key: str) -> tuple[int, list[dict[str, object]]]:
        status, _, body = self._open_request(
            f"{self.prod_url}/xberg/mcp",
            "POST",
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
             "Accept": "application/json, text/event-stream"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            60,
        )
        return status, mcp_messages(body)

    @staticmethod
    def internal_request(path: str, key: str, headers: dict[str, str], payload: object,
                         timeout: int = 180) -> tuple[int, str]:
        """POST to litellm-prod on the Compose network, as Open WebUI does, bypassing Traefik."""
        config = {
            "url": f"http://litellm-prod:4000{path}",
            "headers": {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream", **headers},
            "payload": payload,
            "timeout": timeout,
        }
        result = compose(["exec", "-T", "litellm-prod", "python3", "-c", INTERNAL_REQUEST_PROGRAM],
                         input_data=json.dumps(config), capture_output=True, check=False)
        try:
            parsed = json.loads(result.stdout) if result.returncode == 0 else {}
        except (json.JSONDecodeError, TypeError):
            parsed = {}
        return int(parsed.get("status", 0)), str(parsed.get("body", ""))

    @staticmethod
    def spend_rows(alias: str) -> list[tuple[str, ...]] | None:
        """Spend-log rows of one key alias as (call_type, user, end_user, tool, status)."""
        try:
            postgres_user = container_environment("postgres", "POSTGRES_USER")
        except ScriptError:
            return None
        result = compose(
            ["exec", "-T", "postgres", "psql", "--no-psqlrc", "--quiet", "--username", postgres_user,
             "--dbname", "litellm_prod", "--tuples-only", "--no-align", "--set", f"alias={alias}"],
            input_data=SPEND_ROWS_QUERY,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            return None
        return [tuple(line.split("|")) for line in result.stdout.splitlines() if line.count("|") == 4]

    def generate_key(self, admin_key: str, alias: str, models: list[str], granted: bool) -> str | None:
        body: dict[str, object] = {
            "key_alias": alias, "duration": "15m", "max_budget": 0.5, "models": models,
            "metadata": {"created_by": "maintenance.py upgrade verify --only xberg-access"},
        }
        if granted:
            body["object_permission"] = {"mcp_servers": ["xberg"]}
        status, response = self.request(
            f"{self.prod_url}/key/generate", "POST",
            {"Authorization": f"Bearer {admin_key}", "Content-Type": "application/json"}, body,
        )
        key = response.get("key") if status == 200 and isinstance(response, dict) else None
        return key if isinstance(key, str) and key else None

    def check_xberg_access(self) -> int:
        """Claims in docs/open-webui.md#tools: the xberg grant gates every tool, and
        forwarded users are attributed on /xberg/mcp."""
        if not self.prod_running:
            return self.skip("xberg-access: litellm-prod is not running")
        if not service_is_running("xberg"):
            return self.skip("xberg-access: xberg is not running")
        admin_key = self.master_key("litellm-prod")
        if not admin_key:
            self.fail_("xberg-access: could not read LITELLM_MASTER_KEY")
            return 1
        chat_model = verification_chat_model()
        nonce = secrets.token_hex(4)
        aliases = {"granted": f"verify-xberg-granted-{nonce}", "ungranted": f"verify-xberg-ungranted-{nonce}"}
        keys: dict[str, str] = {}
        bad = False
        try:
            for name, alias in aliases.items():
                key = self.generate_key(admin_key, alias, [chat_model] if chat_model else [], name == "granted")
                if not key:
                    self.fail_(f"xberg-access: could not create the {name} test key")
                    return 1
                keys[name] = key

            # The grant decides access to every tool.
            status, messages = self.mcp_tool_list(keys["granted"])
            result = messages[0].get("result") if messages else None
            tools = result.get("tools") if isinstance(result, dict) else None
            listed = sorted(item.get("name") for item in tools if isinstance(item, dict)) if isinstance(tools, list) else []
            if listed == sorted(XBERG_TOOL_ARGUMENTS):
                self.pass_(f"xberg-access: a key with the xberg grant lists {len(listed)} tools on /xberg/mcp")
            else:
                self.fail_(f"xberg-access: a key with the xberg grant listed {listed} (HTTP {status})")
                bad = True
            for tool in XBERG_TOOL_ARGUMENTS:
                outcome = mcp_outcome(*self.mcp_tool_call(keys["granted"], tool))
                if outcome == "ok" or (outcome == "error" and tool not in XBERG_TOOLS_WITH_RESULT):
                    self.pass_(f"xberg-access: granted key may call {tool} (Xberg answered: {outcome})")
                else:
                    self.fail_(f"xberg-access: granted key call to {tool} returned {outcome}")
                    bad = True
            status, messages = self.mcp_tool_list(keys["ungranted"])
            if status == 403 or MCP_GRANT_REFUSAL in json.dumps(messages):
                self.pass_("xberg-access: a key without the xberg grant is refused tool discovery")
            else:
                self.fail_(f"xberg-access: a key without the xberg grant was not refused tool discovery (HTTP {status})")
                bad = True
            outcomes = {tool: mcp_outcome(*self.mcp_tool_call(keys["ungranted"], tool)) for tool in XBERG_TOOL_ARGUMENTS}
            if set(outcomes.values()) == {"refused"}:
                self.pass_("xberg-access: a key without the xberg grant is refused every tool call")
            else:
                self.fail_(f"xberg-access: a key without the xberg grant got {outcomes}")
                bad = True

            # Forwarded users: on the internal network the headers reach the
            # gateway; through Traefik they are stripped.
            user_id = f"verify-user-{nonce}"
            identity = dict(zip(OPENWEBUI_USER_HEADERS, (user_id, f"{user_id}@example.test")))
            public_id = f"verify-public-{nonce}"
            public_identity = dict(zip(OPENWEBUI_USER_HEADERS, (public_id, f"{public_id}@example.test")))
            internal_status, internal_body = self.internal_request(
                "/xberg/mcp", keys["granted"], identity,
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "xberg-get_version", "arguments": {}}},
            )
            if mcp_outcome(internal_status, mcp_messages(internal_body)) != "ok":
                self.fail_(f"xberg-access: internal /xberg/mcp call with user headers failed (HTTP {internal_status})")
                bad = True
            self.mcp_tool_call(keys["granted"], "xberg-get_version", public_identity)
            chat_status = 0
            if chat_model:
                chat_status, _ = self.internal_request(
                    "/v1/chat/completions", keys["granted"], identity,
                    {"model": chat_model, "messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 256},
                )
            # Tool calls with MCP tools: the gateway runs the tool, the model answers.
            version = ""
            if chat_model:
                _, messages = self.mcp_tool_call(keys["granted"], "xberg-get_version")
                result = messages[0].get("result") if messages else None
                structured = result.get("structuredContent") if isinstance(result, dict) else None
                version = str(structured.get("version", "")) if isinstance(structured, dict) else ""
                chat_payload = {
                    "model": chat_model,
                    "messages": [{"role": "user", "content":
                                  "Call the xberg get_version tool and tell me the Xberg version it returns."}],
                    "tools": [{"type": "mcp", "server_url": "litellm_proxy/mcp/xberg", "require_approval": "never"}],
                    "max_tokens": 1024,
                }
                for name in ("granted", "ungranted"):
                    status, response = self.request(
                        f"{self.prod_url}/v1/chat/completions", "POST",
                        {"Authorization": f"Bearer {keys[name]}", "Content-Type": "application/json"},
                        chat_payload, 300,
                    )
                    choices = response.get("choices") if isinstance(response, dict) else None
                    message = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
                    content = str(message.get("content") or "") if isinstance(message, dict) else ""
                    if name == "granted" and status == 200 and version and version in content:
                        self.pass_(f"xberg-access: {chat_model} chat called xberg-get_version and answered {version}")
                    elif name == "ungranted" and (status == 403 or MCP_GRANT_REFUSAL in json.dumps(response)):
                        self.pass_("xberg-access: a chat with Xberg tools is refused for a key without the grant")
                    else:
                        self.fail_(f"xberg-access: {name} chat with Xberg tools returned HTTP {status}: {content[:120]!r}")
                        bad = True
            else:
                self.skip("xberg-access: no chat model is configured (VERIFY_CHAT_MODEL), so the chat checks were skipped")

            # Spend logs are written in batches.
            rows: list[tuple[str, ...]] | None = []
            expected_chat = chat_status == 200
            for _ in range(24):
                rows = self.spend_rows(aliases["granted"])
                mcp_rows = [row for row in rows or [] if row[0] == "call_mcp_tool" and row[2] == identity[OPENWEBUI_USER_HEADERS[1]]]
                chat_rows = [row for row in rows or [] if row[0] == "acompletion" and row[2] == identity[OPENWEBUI_USER_HEADERS[1]]]
                if mcp_rows and (chat_rows or not expected_chat):
                    break
                time.sleep(5)
            if rows is None:
                self.fail_("xberg-access: could not read LiteLLM_SpendLogs in litellm_prod")
                return 1
            if mcp_rows:
                self.pass_("xberg-access: internal /xberg/mcp call recorded with end_user = the forwarded "
                           "X-OpenWebUI-User-Email")
                recorded_user = mcp_rows[0][1]
                if recorded_user == user_id:
                    self.info("xberg-access: the MCP call also recorded user = the forwarded X-OpenWebUI-User-Id")
                else:
                    self.info(f"xberg-access: the MCP call recorded user = {recorded_user or 'none'}; LiteLLM applies "
                              "the X-OpenWebUI-User-Id mapping to model requests only")
            else:
                self.fail_("xberg-access: no call_mcp_tool spend-log row carries the forwarded user's email as end_user")
                bad = True
            if expected_chat:
                if chat_rows and chat_rows[0][1] == user_id:
                    self.pass_("xberg-access: the chat request with the same headers recorded user and end_user")
                else:
                    self.fail_("xberg-access: the chat request with user headers was not attributed to the user")
                    bad = True
            leaked = [row for row in rows if public_id in row[1] or public_id in row[2]]
            if leaked:
                self.fail_("xberg-access: identity headers sent through Traefik reached the gateway")
                bad = True
            else:
                self.pass_("xberg-access: identity headers sent through Traefik were stripped before the gateway")
        finally:
            if keys:
                status, _ = self.request(
                    f"{self.prod_url}/key/delete", "POST",
                    {"Authorization": f"Bearer {admin_key}", "Content-Type": "application/json"},
                    {"key_aliases": [aliases[name] for name in keys]},
                )
                if status != 200:
                    self.fail_(f"xberg-access: could not delete the test keys {sorted(aliases.values())}; they expire in 15 minutes")
                    bad = True
        return int(bad)

    @staticmethod
    def xberg_resolves(name: str) -> bool:
        """Whether Xberg's sandbox resolver answers `name` (seen from inside Xberg)."""
        result = compose(["exec", "-T", "xberg", "getent", "hosts", name], capture_output=True, check=False)
        return result.returncode == 0 and bool(str(result.stdout).strip())

    def check_xberg_egress(self) -> int:
        if not service_is_running("xberg"):
            return self.skip("xberg-egress: xberg is not running")
        root = SCRIPTS_DIR.parent
        try:
            policy = xberg_allowlist.load_policy(root)
        except xberg_allowlist.DestinationError as error:
            self.fail_(f"xberg-egress: security/xberg-destinations.toml is invalid: {error}")
            return 1
        bad = False
        self.info(f"xberg-egress: mode is {policy.mode}")
        probe = env_or_dotenv("XBERG_HEALTHCHECK_DOMAIN", "docs.xberg.io") or "docs.xberg.io"
        if policy.mode == "denylist":
            status = xberg_allowlist.list_zone_status(root)
            if status is None:
                self.fail_("xberg-egress: the deny lists are not downloaded; run `maintenance.py xberg denylist update`")
                return 1
            self.pass_(f"xberg-egress: deny lists built {status.get('generated')} hold {status.get('entries')} names")
            if self.xberg_resolves(probe):
                self.pass_(f"xberg-egress: the resolver answers an allowed public name ({probe})")
            else:
                self.fail_(f"xberg-egress: the resolver does not answer {probe}; is xberg-dns running with its lists?")
                bad = True
            denied = [(item.get("name"), item.get("sample")) for item in status.get("lists", [])]
            denied += [("manual [[deny]]", host) for host in policy.deny[:1]]
            for label, name in denied:
                if not isinstance(name, str) or not name:
                    continue
                for candidate in (name, f"www.{name}"):
                    if self.xberg_resolves(candidate):
                        self.fail_(f"xberg-egress: {candidate} from {label} resolves; the deny list is not in force")
                        bad = True
                    else:
                        self.pass_(f"xberg-egress: {candidate} from {label} is denied by the resolver")
        else:
            if self.xberg_resolves(probe):
                self.pass_(f"xberg-egress: the resolver answers the allowlisted {probe}")
            else:
                self.fail_(f"xberg-egress: the resolver does not answer the allowlisted {probe}")
                bad = True
            unlisted = "example.com"
            if xberg_allowlist.host_allowed(policy, unlisted):
                self.info(f"xberg-egress: {unlisted} is allowlisted; skipping the unlisted-name probe")
            elif self.xberg_resolves(unlisted):
                self.fail_(f"xberg-egress: unlisted {unlisted} resolves; the resolver is not deny-by-default")
                bad = True
            else:
                self.pass_(f"xberg-egress: unlisted {unlisted} is not resolved")
        return int(bad)

    def check_lens(self) -> int:
        lens_running = service_is_running("lens")
        if not (lens_running or self.prod_running or self.dev_running):
            return self.skip("lens: neither Lens nor a LiteLLM gateway is running")
        bad = False
        if lens_running:
            status, _ = self.request(f"https://{public_host('LENS_HOST')}/health/ready")
            if status == 200:
                self.pass_("lens: public readiness endpoint returned HTTP 200 through Traefik")
            else:
                self.fail_(f"lens: public readiness endpoint returned HTTP {status} (expected 200)")
                bad = True
        if not check_lens_status():
            bad = True
        return int(bad)

    def gateway_span_privacy_failures(self) -> bool:
        """Gateway spans go to Alloy and Loki: no message content, baggage, or server spans."""
        expected = {
            "LITELLM_OTEL_V2": "true",
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "no_content",
            "OTEL_PYTHON_FASTAPI_EXCLUDED_URLS": ".*",
        }
        bad = False
        for service in ("litellm-prod", "litellm-dev"):
            if not service_is_running(service):
                continue
            values = {
                key: compose(["exec", "-T", service, "printenv", key], capture_output=True, check=False).stdout.strip()
                for key in expected
            }
            baggage = [
                compose(["exec", "-T", service, "printenv", key], capture_output=True, check=False).stdout.strip()
                for key in ("LITELLM_OTEL_BAGGAGE_PROMOTED_KEYS", "LITELLM_OTEL_BAGGAGE_METADATA_KEYS", "LITELLM_OTEL_BAGGAGE_TEAM_METADATA_KEYS")
            ]
            if values == expected and not any(baggage):
                self.pass_(f"observability: {service} uses privacy-hardened OTel v2 with message content and server spans disabled")
            else:
                self.fail_(f"observability: {service} OTel environment is not privacy-hardened")
                bad = True
        return bad

    def check_observability(self) -> int:
        bad = self.gateway_span_privacy_failures()
        headers: dict[str, str] | None = None
        if service_is_running("grafana"):
            admin_password = self.grafana_admin_password()
            if not admin_password:
                self.fail_("observability: could not read a non-empty Grafana admin password")
                return 1
            headers = self.basic_headers(admin_password)
            status, _ = self.request(f"{self.grafana_url}/api/health")
            if status == 200: self.pass_("observability: Grafana health endpoint returned HTTP 200")
            else: self.fail_(f"observability: Grafana health endpoint returned HTTP {status} (expected 200)"); bad = True
            for datasource in ("prom", "loki"):
                _, data = self.request(f"{self.grafana_url}/api/datasources/uid/{datasource}/health", headers=headers)
                if isinstance(data, dict) and data.get("status") in {"OK", "success"}:
                    self.pass_(f"observability: Grafana datasource '{datasource}' reports healthy")
                else:
                    self.fail_(f"observability: Grafana datasource '{datasource}' did not report healthy")
                    bad = True
            dashboard_uids = ["stack-health", "litellm-stack", "litellm-cost", "litellm-admin", "litellm-team-cost"]
            for uid in dashboard_uids:
                _, data = self.request(f"{self.grafana_url}/api/dashboards/uid/{uid}", headers=headers)
                if isinstance(data, dict) and isinstance(data.get("dashboard"), dict) and data["dashboard"].get("uid") == uid:
                    self.pass_(f"observability: Grafana dashboard '{uid}' is provisioned")
                else:
                    self.fail_(f"observability: Grafana dashboard '{uid}' is not provisioned")
                    bad = True
            # Grafana answers the default home page with a redirect to
            # /d/<uid>/<slug>; the slug comes from the "Stack health" title.
            _, data = self.request(f"{self.grafana_url}/api/dashboards/home", headers=headers)
            home = data if isinstance(data, dict) else {}
            home_dashboard = home.get("dashboard") if isinstance(home.get("dashboard"), dict) else {}
            if str(home.get("redirectUri", "")).endswith("/stack-health") or home_dashboard.get("title") == "Stack health":
                self.pass_("observability: Grafana's home page is the Stack health dashboard")
            else:
                self.fail_("observability: Grafana's home page is not the Stack health dashboard")
                bad = True
            # The log alerts query Loki: a broken LogQL expression shows as rule
            # health "error", not as a provisioning failure.
            _, data = self.request(f"{self.grafana_url}/api/prometheus/grafana/api/v1/rules", headers=headers)
            groups = data.get("data", {}).get("groups", []) if isinstance(data, dict) else []
            rule_health = {
                rule.get("uid"): rule.get("health")
                for group in groups if isinstance(group, dict)
                for rule in group.get("rules", []) if isinstance(rule, dict)
            }
            for uid in ("litellm-service-log-errors", "litellm-service-log-fatal", "litellm-prod-provider-error-rate"):
                health = rule_health.get(uid)
                if health in {"ok", "nodata"}:
                    self.pass_(f"observability: Grafana alert rule '{uid}' evaluates ({health})")
                elif health is None:
                    self.fail_(f"observability: Grafana alert rule '{uid}' is not loaded")
                    bad = True
                else:
                    self.fail_(f"observability: Grafana alert rule '{uid}' does not evaluate (health {health})")
                    bad = True
        else:
            self.fail_("observability: grafana (a core service) is not running; checking Prometheus directly")
            bad = True
        demo_query = """WITH demo_spend AS (
  SELECT team_id, "user" AS user_id, api_key, SUM(spend) AS spend
  FROM "LiteLLM_SpendLogs"
  WHERE request_id LIKE 'demo-%'
  GROUP BY team_id, "user", api_key
)
SELECT
  (SELECT COUNT(*) FROM "LiteLLM_TeamTable" WHERE team_id LIKE 'demo-%'),
  (SELECT COUNT(*) FROM "LiteLLM_UserTable" WHERE user_id LIKE 'demo-%'),
  (SELECT COUNT(*) FROM "LiteLLM_SpendLogs" WHERE request_id LIKE 'demo-%'),
  (SELECT COUNT(*)
   FROM "LiteLLM_TeamTable" team
   JOIN (SELECT team_id, SUM(spend) AS spend FROM demo_spend GROUP BY team_id) logs
     USING (team_id)
   WHERE team.team_id LIKE 'demo-%'
     AND ROUND(team.spend::numeric, 6) = ROUND(logs.spend::numeric, 6)),
  (SELECT COUNT(*)
   FROM "LiteLLM_UserTable" demo_user
   JOIN (SELECT user_id, SUM(spend) AS spend FROM demo_spend GROUP BY user_id) logs
     USING (user_id)
   WHERE demo_user.user_id LIKE 'demo-%'
     AND ROUND(demo_user.spend::numeric, 6) = ROUND(logs.spend::numeric, 6)),
  (SELECT COUNT(*)
   FROM "LiteLLM_VerificationToken" demo_key
   JOIN (SELECT api_key, SUM(spend) AS spend FROM demo_spend GROUP BY api_key) logs
     ON logs.api_key = demo_key.token
   WHERE demo_key.token LIKE 'demo-token-%'
     AND ROUND(demo_key.spend::numeric, 6) = ROUND(logs.spend::numeric, 6)
     AND ROUND(demo_key.total_spend::numeric, 6) = ROUND(logs.spend::numeric, 6));"""
        for service, database in (("litellm-prod", "litellm_prod"), ("litellm-dev", "litellm_dev")):
            if not service_is_running(service):
                continue
            try:
                postgres_user = container_environment("postgres", "POSTGRES_USER")
            except ScriptError as error:
                self.fail_(f"observability: could not query {database}: {error}")
                bad = True
                continue
            result = compose(
                [
                    "exec", "-T", "postgres", "psql", "--username", postgres_user,
                    "--dbname", database, "--tuples-only", "--no-align", "--command", demo_query,
                ],
                capture_output=True,
                check=False,
            )
            counts = "".join(result.stdout.split()) if result.returncode == 0 else ""
            if counts == "2|4|12|2|4|4":
                self.pass_(f"observability: {database} demo counts and team, user, and key spend counters match")
            elif database == "litellm_prod" and counts == "0|0|0|0|0|0":
                self.pass_("observability: litellm_prod has no synthetic demo data (production demo profile is opt-in)")
            elif database == "litellm_prod":
                self.fail_(
                    "observability: litellm_prod demo data result was "
                    f"'{counts}' (expected either complete opt-in data 2|4|12|2|4|4 or no demo data 0|0|0|0|0|0)"
                )
                bad = True
            else:
                self.fail_(f"observability: litellm_dev demo data result was '{counts}' (expected 2|4|12|2|4|4)")
                bad = True
        targets = self.prometheus_targets(headers)
        if targets is None:
            self.fail_("observability: could not query Prometheus targets")
            return 1
        active = targets.get("data", {}).get("activeTargets", []) if isinstance(targets, dict) else []
        for job in ("traefik", "postgres", "pgvector", "node", "cadvisor", "blackbox-http"):
            matching = [target for target in active if isinstance(target, dict) and target.get("labels", {}).get("job") == job]
            if not matching:
                self.fail_(f"observability: Prometheus job '{job}' has no active target")
                bad = True
            elif any(target.get("health") != "up" for target in matching):
                self.fail_(f"observability: Prometheus job '{job}' has {sum(target.get('health') != 'up' for target in matching)} unhealthy target(s)")
                bad = True
        for job, running in (
            ("litellm-prod", self.prod_running),
            ("litellm-dev", self.dev_running),
            ("lens", service_is_running("lens")),
        ):
            if not running:
                continue
            matching = [target for target in active if isinstance(target, dict) and target.get("labels", {}).get("job") == job]
            if not matching:
                self.fail_(f"observability: Prometheus job '{job}' has no active target")
                bad = True
            elif any(target.get("health") != "up" for target in matching):
                self.fail_(f"observability: Prometheus job '{job}' is unhealthy")
                bad = True
        if not bad:
            self.pass_("observability: expected Prometheus scrape targets are healthy")
        return int(bad)

    def prometheus_targets(self, grafana_headers: dict[str, str] | None = None) -> dict[str, object] | None:
        # Prometheus is internal-only; reuse a Python runtime on the same network.
        for service in ("litellm-prod", "litellm-dev"):
            if service_is_running(service):
                status, body = container_http_request(service, "http://prometheus:9090/api/v1/targets")
                if status == 200:
                    try:
                        parsed = json.loads(body)
                    except json.JSONDecodeError:
                        return None
                    return parsed if isinstance(parsed, dict) else None
        # Otherwise ask through Grafana's Prometheus data source proxy.
        if grafana_headers:
            status, parsed = self.request(
                f"{self.grafana_url}/api/datasources/proxy/uid/prom/api/v1/targets", headers=grafana_headers
            )
            if status == 200 and isinstance(parsed, dict):
                return parsed
        return None

    def check_logs(self) -> int:
        for service in ("loki", "alloy", "grafana"):
            if not service_is_running(service):
                self.fail_(f"logs: {service} (a core service) is not running")
                return 1
        headers = self.grafana_headers()
        if not headers:
            self.fail_("logs: could not read Grafana admin password")
            return 1
        now = int(time.time())
        label_url = f"{self.grafana_url}/api/datasources/proxy/uid/loki/loki/api/v1/label/compose_service/values?{urlencode({'start': f'{now - 604800}000000000', 'end': f'{now}000000000'})}"
        _, labels = self.request(label_url, headers=headers)
        bad = False
        if not isinstance(labels, dict) or labels.get("status") != "success":
            self.fail_("logs: Loki label query did not succeed")
            bad = True
        else:
            available = set(labels.get("data", []))
            missing = [service for service in compose_capture(["ps", "--services", "--status", "running"]).splitlines() if service not in available]
            silent = services_without_output(missing)
            if silent:
                self.info(f"logs: {' '.join(sorted(silent))} wrote no log lines, so none can reach Loki")
                missing = [service for service in missing if service not in silent]
            if missing:
                self.fail_(f"logs: Loki has no log label for running service(s): {' '.join(missing)}")
                bad = True
            else:
                self.pass_("logs: Loki has log labels for every currently running Compose service that logs")
        for service, url, running in (
            ("litellm-prod", self.prod_url, self.prod_running),
            ("litellm-dev", self.dev_url, self.dev_running),
        ):
            if not running:
                continue
            # Alloy writes one Loki line per span, labelled job="traces"; the
            # line carries the span's service name.
            start = int(time.time()) - 2
            service_headers = self.auth_headers(service)
            probe_status, _ = self.request(
                f"{url}/v1/models",
                headers={"Authorization": service_headers["Authorization"]} if service_headers else {},
            )
            streams: list[object] | None = None
            if probe_status == 200:
                for _ in range(12):
                    time.sleep(5)
                    streams = self.loki_streams(headers, f'{{job="traces"}} |= `{service}`',
                                                start, int(time.time()) + 1, 1)
                    if streams:
                        break
            if probe_status == 200 and streams:
                self.pass_(f'logs: {service} spans reached Loki through alloy as {{job="traces"}} lines')
            else:
                state = "query failed" if streams is None else "no span lines"
                self.fail_(
                    f'logs: {service} trace probe found no {{job="traces"}} lines in Loki '
                    f"(HTTP {probe_status}, {state}); {TRACE_HINT}"
                )
                bad = True
        if self.nonce and self.nonce_service:
            response = self.loki_streams(headers, f'{{compose_service="{self.nonce_service}"}} |= `{self.nonce}`',
                                         now - 600, now)
            count = len(response) if response is not None else -1
            if count == 0:
                self.pass_(f"logs: the chat probe text was not found in {self.nonce_service} logs (message logging stays off)")
            else:
                self.fail_(f"logs: the chat probe text appeared in {self.nonce_service} logs; prompt content may be leaking into logs")
                bad = True
            response = self.loki_streams(headers, f'{{job="traces"}} |= `{self.nonce}`', now - 600, int(time.time()))
            count = len(response) if response is not None else -1
            if count == 0:
                self.pass_('logs: the chat probe text was not found in {job="traces"} span lines')
            else:
                self.fail_('logs: the chat probe text appeared in {job="traces"} span lines or the query failed')
                bad = True
        else:
            self.info("logs: skipping the log-leak probe because no deterministic chat probe ran")
        return int(bad)


def main() -> None:
    only = skip = ""
    args = sys.argv[1:]
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in {"--only", "--skip"}:
            if index + 1 >= len(args) or not args[index + 1]:
                fail(f"{arg} requires a non-empty argument")
            if arg == "--only": only = args[index + 1]
            else: skip = args[index + 1]
            index += 2
        elif arg.startswith("--only="):
            only, index = arg.partition("=")[2], index + 1
            if not only:
                fail("--only requires a non-empty argument")
        elif arg.startswith("--skip="):
            skip, index = arg.partition("=")[2], index + 1
            if not skip:
                fail("--skip requires a non-empty argument")
        elif arg == "--list":
            print("\n".join(ALL_CHECKS)); return
        elif arg in {"-h", "--help"}:
            usage(); return
        else:
            usage(sys.stderr); raise SystemExit(2)
    if only and skip: fail("--only and --skip are mutually exclusive")
    requested = only.split(",") if only else skip.split(",") if skip else []
    for name in requested:
        if name not in ALL_CHECKS: fail(f"unknown check name: {name} (use --list)")
    selected = [name for name in ALL_CHECKS if (not only or name in only.split(",")) and (not skip or name not in skip.split(","))]
    require_docker()
    compose(["config", "--quiet"])
    suite = Suite()
    passed = failed = skipped = 0
    skipped_names: list[str] = []
    failed_names: list[str] = []
    for name in selected:
        LOG.info(f"--- {name} ---")
        try:
            result = getattr(suite, f"check_{name.replace('-', '_')}")()
        except ScriptError as error:
            suite.fail_(f"{name}: check could not complete: {error}")
            result = 1
        if result == 0: passed += 1
        elif result == 2: skipped += 1; skipped_names.append(name)
        else: failed += 1; failed_names.append(name)
        LOG.info("")
    LOG.info("==========================================")
    LOG.info(f"Summary: {passed} passed, {failed} failed, {skipped} skipped")
    if skipped_names: LOG.info(f"Skipped (documented prerequisite absent): {' '.join(skipped_names)}")
    if failed_names: LOG.info(f"Failed: {' '.join(failed_names)}")
    if failed: raise SystemExit(1)


if __name__ == "__main__":
    run_main(main)
