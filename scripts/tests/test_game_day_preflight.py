from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

XBERG_PROXY_ENVIRONMENT = {
    key: "http://xberg-egress-proxy:3128" for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
}
XBERG_CONFIG_MOUNT = {
    "type": "bind",
    "source": "/repo/security/xberg-config.toml",
    "target": "/etc/xberg/xberg.toml",
}
XBERG_SECRETS_MOUNT = {
    "type": "volume",
    "source": "xberg-secrets",
    "target": "/run/secrets",
    "read_only": True,
}

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def load_script() -> ModuleType:
    path = SCRIPTS / "commands" / "game_day_preflight.py"
    spec = importlib.util.spec_from_file_location("game_day_preflight", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GameDayPreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_script()

    def valid_config(self) -> dict[str, object]:
        return {
            "services": {
                "litellm-prod": {
                    "secrets": [{"source": "XBERG_API_TOKEN"}],
                    "labels": {
                        "traefik.http.routers.litellm-prod-cli-login.rule": "(PathPrefix(`/sso/cli`) || Path(`/authorize`))",
                        "traefik.http.routers.litellm-prod-cli-login.middlewares": "deny-all@file",
                    },
                    "depends_on": {
                        "postgres": {"condition": "service_healthy"},
                        "presidio-analyzer": {"condition": "service_healthy"},
                        "lens": {"condition": "service_healthy", "required": False},
                    },
                    "command": [
                        "exec python /app/modules/prepare_runtime_config.py "
                        "/app/config.yaml /app/runtime-config.yaml -- /app/docker/prod_entrypoint.sh"
                    ],
                    "environment": {
                        "LITELLM_LENS_URL": "http://lens:4318",
                        "UI_LOGO_PATH": "/app/branding/logo.png",
                        "UI_LOGO_PATH_DARK": "/app/branding/logo-dark.png",
                        "LITELLM_FAVICON_URL": "/app/branding/favicon.png",
                    },
                    "volumes": [{"target": "/app/branding", "read_only": True}],
                    "cap_drop": ["NET_RAW"],
                },
                "alloy-docker-proxy": {"environment": {"NETWORKS": "1"}},
                "prometheus": {},
                "alloy": {},
                "grafana-db-init": {},
                "grafana": {},
                "loki": {
                    "healthcheck": {"test": ["CMD", "/usr/bin/loki", "-version"]},
                },
                "lens-preflight": {"profiles": ["lens"]},
                "lens-clickhouse": {
                    "profiles": ["lens"],
                    "depends_on": {"lens-preflight": {}},
                    "networks": {"lens-storage": {}},
                },
                "lens": {
                    "profiles": ["lens"],
                    "depends_on": {"lens-preflight": {}, "lens-clickhouse": {}},
                    "networks": {"edge": {}, "internal": {}, "lens-storage": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "environment": {"LENS_PUBLIC_URL": "https://lens.example.test"},
                },
                "openwebui-preflight": {"profiles": ["openwebui"], "network_mode": "none"},
                "openwebui-db-init": {
                    "profiles": ["openwebui"],
                    "depends_on": {"openwebui-preflight": {}},
                    "networks": {"internal": {}},
                },
                "openwebui": {
                    "profiles": ["openwebui"],
                    "secrets": [{"source": "XBERG_API_TOKEN"}],
                    "depends_on": {
                        "openwebui-preflight": {},
                        "openwebui-db-init": {},
                        "litellm-prod": {"condition": "service_healthy", "required": False},
                    },
                    "networks": {"edge": {}, "internal": {}, "xberg-sandbox": {}},
                    "cap_drop": ["ALL"],
                    "environment": {
                        "WEBUI_URL": "https://chat.example.test",
                        "WEBUI_NAME": "Foo-Bar AI Chat",
                        "DATABASE_URL": "postgresql://openwebui@postgres:5432/openwebui",
                        "BYPASS_MODEL_ACCESS_CONTROL": "true",
                        "OPENAI_API_BASE_URL": "http://litellm-prod:4000/v1",
                        "ENABLE_OLLAMA_API": "false",
                        "ENABLE_FORWARD_USER_INFO_HEADERS": "true",
                        "OFFLINE_MODE": "true",
                        "ENABLE_COMMUNITY_SHARING": "false",
                        "DEFAULT_USER_ROLE": "pending",
                        "ENABLE_OAUTH_PERSISTENT_CONFIG": "false",
                        "ENABLE_OAUTH_ID_TOKEN_COOKIE": "false",
                        "MICROSOFT_CLIENT_ID": "",
                        "MICROSOFT_REDIRECT_URI": "https://chat.example.test/oauth/microsoft/callback",
                        "MICROSOFT_OAUTH_SCOPE": "openid email profile offline_access",
                        "ENABLE_OAUTH_SIGNUP": "false",
                        "OAUTH_MERGE_ACCOUNTS_BY_EMAIL": "false",
                        "WEBUI_SESSION_COOKIE_SECURE": "true",
                        "WEBUI_AUTH_COOKIE_SECURE": "true",
                        "WEB_SEARCH_ENGINE": "searxng",
                        "SEARXNG_QUERY_URL": "http://searxng:8080/search",
                        "BYPASS_WEB_SEARCH_WEB_LOADER": "true",
                        "HTTP_PROXY": "http://xberg-egress-proxy:3128",
                        "HTTPS_PROXY": "http://xberg-egress-proxy:3128",
                        "NO_PROXY": "localhost,127.0.0.1,litellm-prod,searxng",
                        "ENABLE_LOCAL_WEB_FETCH": "true",
                        "WEB_FETCH_FILTER_LIST": "!localhost,!127.0.0.0/8,!::1,!litellm-prod,!searxng",
                        "CONTENT_EXTRACTION_ENGINE": "external",
                        "EXTERNAL_DOCUMENT_LOADER_URL": "http://openwebui-xberg:8000",
                        "ENABLE_OTEL": "true",
                        "ENABLE_OTEL_TRACES": "true",
                        "ENABLE_OTEL_METRICS": "true",
                        "ENABLE_OTEL_LOGS": "false",
                        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://alloy:4317",
                        "TOOL_SERVER_CONNECTIONS": json.dumps(
                            [
                                {
                                    "type": "mcp",
                                    "url": "http://litellm-prod:4000/xberg/mcp",
                                    "auth_type": "bearer",
                                    "info": {"id": "xberg"},
                                }
                            ]
                        ),
                    },
                    "labels": {
                        "traefik.http.routers.openwebui.rule": "Host(`chat.example.test`)"
                    },
                },
                "openwebui-xberg": {
                    "profiles": ["openwebui"],
                    "image": "ghcr.io/xberg-io/xberg:test",
                    "command": ["serve", "--config", "/etc/xberg/xberg.toml"],
                    "entrypoint": ["/bin/sh", "-ec", "cat /run/secrets/XBERG_API_TOKEN"],
                    "depends_on": {"xberg-secrets-init": {"condition": "service_completed_successfully"}},
                    "volumes": [XBERG_CONFIG_MOUNT, XBERG_SECRETS_MOUNT],
                    "environment": {
                        **XBERG_PROXY_ENVIRONMENT,
                        "XBERG_CORS_ORIGINS": "http://openwebui-xberg:8000",
                    },
                    "dns": ["172.29.0.53"],
                    "networks": {"xberg-sandbox": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                },
                "docs": {
                    "profiles": ["docs"],
                    "networks": {"edge": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "labels": {
                        "traefik.http.routers.docs.rule": "Host(`gateway-deployment-docs.example.test`)"
                    },
                },
                "image-security-docker-proxy": {"profiles": ["security"]},
                "image-security-monitor": {"profiles": ["security"]},
                "bge-m3-preflight": {
                    "profiles": ["bge-m3"],
                    "network_mode": "none",
                    "user": "0:0",
                    "cap_drop": ["ALL"],
                    "cap_add": ["CHOWN"],
                },
                "bge-m3-download": {
                    "profiles": ["bge-m3"],
                    "image": "ghcr.io/berriai/litellm:v1@sha256:" + "a" * 64,
                    "user": "10001:10001",
                    "depends_on": {"bge-m3-preflight": {}},
                    "networks": {"bge-m3-download": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "environment": {"BGE_M3_MODEL_DIR": "/models/bge-m3/" + "b" * 40},
                },
                "bge-m3": {
                    "profiles": ["bge-m3"],
                    "image": "ghcr.io/huggingface/text-embeddings-inference:cuda@sha256:" + "c" * 64,
                    "user": "10001:10001",
                    "command": ["--model-id", "/models/bge-m3/" + "b" * 40, "--served-model-name", "bge-m3"],
                    "depends_on": {"bge-m3-download": {}},
                    "networks": {"bge-m3-local": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "environment": {"HF_HUB_OFFLINE": "1", "API_KEY": "k" * 64},
                    "volumes": [{"target": "/models", "read_only": True}],
                },
                "xberg-secrets-init": {
                    "volumes": [{"type": "volume", "source": "xberg-secrets", "target": "/target"}],
                    "secrets": [{"source": "XBERG_API_TOKEN"}],
                },
                "xberg": {
                    "image": "ghcr.io/xberg-io/xberg:test",
                    "entrypoint": ["/bin/sh", "-ec", "cat /run/secrets/XBERG_API_TOKEN"],
                    "depends_on": {"xberg-secrets-init": {"condition": "service_completed_successfully"}},
                    "volumes": [XBERG_CONFIG_MOUNT, XBERG_SECRETS_MOUNT],
                    "environment": {"NO_PROXY": "127.0.0.1,localhost", **XBERG_PROXY_ENVIRONMENT},
                    "dns": ["172.29.0.53"],
                    "networks": {"xberg-sandbox": {}},
                    "command": [
                        "mcp",
                        "--config",
                        "/etc/xberg/xberg.toml",
                    ],
                    "healthcheck": {
                        "test": [
                            "CMD-SHELL",
                            "getent hosts docs.xberg.io >/dev/null && curl --fail",
                        ]
                    },
                },
                "xberg-dns": {
                    "networks": {
                        "egress": {},
                        "xberg-sandbox": {"ipv4_address": "172.29.0.53"},
                    }
                },
                "searxng": {"networks": {"internal": {}}},
                "browser-mcp": {
                    "profiles": ["browser"],
                    "environment": {"BROWSER_PROXY_HOST": "xberg-egress-proxy"},
                    "dns": ["127.0.0.1"],
                    "networks": {"browser-sandbox": {}},
                    "read_only": True,
                    "cap_drop": ["ALL"],
                    "security_opt": ["no-new-privileges:true"],
                },
            }
        }

    def test_valid_config_passes(self) -> None:
        config = self.valid_config()

        self.assertEqual(self.module.validate_compose_contracts(config), [])

    def test_custom_xberg_dns_address_passes_when_services_match(self) -> None:
        config = self.valid_config()
        config["services"]["xberg"]["dns"] = ["172.29.0.54"]
        config["services"]["openwebui-xberg"]["dns"] = ["172.29.0.54"]
        config["services"]["xberg-dns"]["networks"]["xberg-sandbox"][
            "ipv4_address"
        ] = "172.29.0.54"

        self.assertEqual(self.module.validate_compose_contracts(config), [])

    def test_bge_m3_profile_contracts_fail_closed(self) -> None:
        cases = {
            "must stay in the bge-m3 profile: bge-m3": lambda s: s["bge-m3"].update(profiles=["prod"]),
            "bge-m3 must depend on bge-m3-download": lambda s: s["bge-m3"].update(depends_on={}),
            "litellm-prod must not require bge-m3": lambda s: s["litellm-prod"]["depends_on"].update(
                {"bge-m3": {"condition": "service_healthy"}}
            ),
            "bge-m3-preflight must run without a network": lambda s: s["bge-m3-preflight"].pop(
                "network_mode"
            ),
            "bge-m3 must join only the bge-m3-local network": lambda s: s["bge-m3"]["networks"].update(
                {"internal": {}}
            ),
            "bge-m3-download must join only the bge-m3-download network": lambda s: s[
                "bge-m3-download"
            ].update(networks={"internal": {}}),
            "bge-m3 must not be published or routed": lambda s: s["bge-m3"].update(
                ports=[{"target": 8080, "published": "8080"}]
            ),
            "bge-m3 must run as a non-root user": lambda s: s["bge-m3"].pop("user"),
            "bge-m3-download must keep a read-only root filesystem": lambda s: s[
                "bge-m3-download"
            ].update(read_only=False),
            "bge-m3 must drop all Linux capabilities": lambda s: s["bge-m3"].update(
                cap_add=["SYS_ADMIN"]
            ),
            "bge-m3 must run offline": lambda s: s["bge-m3"]["environment"].pop("HF_HUB_OFFLINE"),
            "through API_KEY": lambda s: s["bge-m3"]["environment"].pop("API_KEY"),
            "mount its model volume read-only": lambda s: s["bge-m3"].update(
                volumes=[{"target": "/models", "read_only": False}]
            ),
            "serve the pinned model directory": lambda s: s["bge-m3"].update(
                command=["--model-id", "/models/bge-m3/" + "c" * 40]
            ),
            "pinned model directory bge-m3-download": lambda s: s["bge-m3-download"].update(
                environment={"BGE_M3_MODEL_DIR": "/models/bge-m3/main"}
            ),
            "may join bge-m3-local: searxng": lambda s: s["searxng"]["networks"].update({"bge-m3-local": {}}),
            "may join bge-m3-local: litellm-prod": lambda s: s["litellm-prod"].update(
                networks={"internal": {}, "bge-m3-local": {}}
            ),
            "Optional BGE-M3 service is missing: bge-m3-preflight": lambda s: s.pop("bge-m3-preflight"),
        }
        for expected, mutate in cases.items():
            with self.subTest(expected=expected):
                config = self.valid_config()
                mutate(config["services"])
                failures = self.module.validate_compose_contracts(config)
                self.assertTrue(any(expected in failure for failure in failures), failures)

    def test_docs_profile_contracts_fail_closed(self) -> None:
        cases = {
            "Optional documentation service is missing: docs": lambda s: s.pop("docs"),
            "must stay in the docs profile": lambda s: s["docs"].update(profiles=["prod"]),
            "must join only the edge network": lambda s: s["docs"]["networks"].update(
                {"internal": {}}
            ),
            "must not publish host ports": lambda s: s["docs"].update(
                ports=[{"target": 8080, "published": "8080"}]
            ),
            "must not mount volumes": lambda s: s["docs"].update(
                volumes=[{"type": "bind", "source": "./site", "target": "/usr/share/nginx/html"}]
            ),
            "must keep a read-only root filesystem": lambda s: s["docs"].update(read_only=False),
            "must drop all Linux capabilities": lambda s: s["docs"].update(cap_drop=["NET_RAW"]),
            "needs its Traefik route on DOCS_HOST": lambda s: s["docs"].update(labels={}),
            "litellm-prod must not depend on the optional documentation service": lambda s: s[
                "litellm-prod"
            ]["depends_on"].update({"docs": {"condition": "service_healthy"}}),
        }
        for expected, mutate in cases.items():
            with self.subTest(expected=expected):
                config = self.valid_config()
                mutate(config["services"])
                failures = self.module.validate_compose_contracts(config)
                self.assertTrue(any(expected in failure for failure in failures), failures)

    def test_browser_contracts_fail_closed(self) -> None:
        cases = {
            "browser-mcp service is missing": lambda s: s.pop("browser-mcp"),
            "stay in the browser profile": lambda s: s["browser-mcp"].update(profiles=["dev"]),
            "join only the browser-sandbox": lambda s: s["browser-mcp"]["networks"].update({"internal": {}}),
            "must not resolve outside names": lambda s: s["browser-mcp"].pop("dns"),
            "hold no secret or volume": lambda s: s["browser-mcp"].update(secrets=[{"source": "X"}]),
            "may set only BROWSER_PROXY_HOST": lambda s: s["browser-mcp"]["environment"].update(
                OBSCURA_ALLOW_PRIVATE_NETWORK="1"
            ),
            "must not be published": lambda s: s["browser-mcp"].update(ports=[{"target": 8002}]),
            "read-only root": lambda s: s["browser-mcp"].pop("read_only"),
            "drop all Linux capabilities": lambda s: s["browser-mcp"].update(cap_add=["SYS_ADMIN"]),
            "set no-new-privileges": lambda s: s["browser-mcp"].pop("security_opt"),
            "litellm-prod must not require the optional browser-mcp": lambda s: s["litellm-prod"][
                "depends_on"
            ].update({"browser-mcp": {"condition": "service_healthy"}}),
            "may join browser-sandbox: xberg": lambda s: s["xberg"]["networks"].update({"browser-sandbox": {}}),
        }
        for expected, mutate in cases.items():
            with self.subTest(expected=expected):
                config = self.valid_config()
                mutate(config["services"])
                failures = self.module.validate_compose_contracts(config)
                self.assertTrue(any(expected in failure for failure in failures), failures)

    def test_dev_gateway_and_prometheus_may_join_bge_m3_local(self) -> None:
        config = self.valid_config()
        config["services"]["litellm-dev"] = {"networks": {"bge-m3-local": {}}}
        config["services"]["prometheus"] = {"networks": {"internal": {}, "bge-m3-local": {}}}

        failures = self.module.validate_compose_contracts(config)

        self.assertFalse([failure for failure in failures if "bge-m3" in failure.lower()], failures)

    def test_grafana_may_not_join_bge_m3_local(self) -> None:
        config = self.valid_config()
        config["services"]["grafana"]["networks"] = {"internal": {}, "bge-m3-local": {}}

        failures = self.module.validate_compose_contracts(config)

        self.assertTrue(any("may join bge-m3-local: grafana" in f for f in failures), failures)

    def test_auxiliary_production_dependency_fails(self) -> None:
        config = self.valid_config()
        config["services"]["litellm-prod"]["depends_on"] = {
            "postgres": {"condition": "service_healthy"},
            "lens": {"condition": "service_healthy"},
        }

        failures = self.module.validate_compose_contracts(config)

        self.assertTrue(
            any("auxiliary services" in failure for failure in failures),
            failures,
        )

    def test_docker_metadata_and_health_contracts_fail_closed(self) -> None:
        config = self.valid_config()
        config["services"]["alloy-docker-proxy"]["environment"] = {}
        config["services"]["xberg"]["environment"] = {"NO_PROXY": ""}
        config["services"]["xberg"]["healthcheck"] = {
            "test": ["CMD", "curl", "--silent"]
        }

        failures = self.module.validate_compose_contracts(config)

        self.assertTrue(any("network metadata" in failure for failure in failures))
        self.assertTrue(any("loopback health" in failure for failure in failures))
        self.assertTrue(any("HTTP error" in failure for failure in failures))
        self.assertTrue(any("DNS resolution" in failure for failure in failures))

    def test_grafana_is_default_opensearch_stays_retired_and_optional_uis_are_profiled(self) -> None:
        config = self.valid_config()
        config["services"]["opensearch"] = {}
        config["services"]["data-prepper"] = {}
        config["services"]["grafana"] = {"profiles": ["grafana"]}
        del config["services"]["loki"]
        config["services"]["lens"]["profiles"] = []

        failures = self.module.validate_compose_contracts(config)

        self.assertTrue(
            any("Retired OpenSearch services are defined again: data-prepper, opensearch" in f for f in failures),
            failures,
        )
        self.assertTrue(any("must not require a profile: grafana" in f for f in failures), failures)
        self.assertTrue(any("service is missing: loki" in f for f in failures), failures)
        self.assertTrue(any("lens profile: lens" in f for f in failures), failures)

    def test_searxng_must_not_be_publicly_routed(self) -> None:
        exposures = (
            ("networks", {"edge": {}, "internal": {}}, "internal network only"),
            ("labels", {"traefik.enable": "true"}, "Traefik route"),
            ("labels", ["traefik.enable=true"], "Traefik route"),
            ("ports", [{"target": 8080, "published": "8080"}], "host ports"),
        )
        for key, value, message in exposures:
            with self.subTest(key=key, value=value):
                config = self.valid_config()
                config["services"]["searxng"][key] = value

                failures = self.module.validate_compose_contracts(config)

                self.assertTrue(any(message in f for f in failures), failures)

    def test_lens_services_must_stay_optional_and_profiled(self) -> None:
        config = self.valid_config()
        config["services"]["lens"]["profiles"] = []
        del config["services"]["lens-preflight"]
        config["services"]["lens-clickhouse"]["depends_on"] = {}
        config["services"]["litellm-prod"]["depends_on"]["lens"] = {
            "condition": "service_healthy"
        }

        failures = self.module.validate_compose_contracts(config)

        self.assertIn("Optional Lens service must stay in the lens profile: lens", failures)
        self.assertIn("Optional Lens service is missing: lens-preflight", failures)
        self.assertIn("lens-clickhouse must depend on lens-preflight", failures)
        self.assertTrue(any("auxiliary services: lens" in f for f in failures), failures)
        self.assertIn(
            "litellm-prod must treat healthy Lens as an optional dependency", failures
        )

    def test_openwebui_must_stay_optional_on_production_gateway(self) -> None:
        config = self.valid_config()
        webui = config["services"]["openwebui"]
        webui["profiles"] = []
        webui["ports"] = [{"target": 8080, "published": "8080"}]
        webui["cap_drop"] = ["NET_RAW"]
        webui["depends_on"]["litellm-prod"] = {"condition": "service_healthy"}
        webui["environment"]["OPENAI_API_BASE_URL"] = "https://api.openai.com/v1"
        webui["environment"]["OFFLINE_MODE"] = "false"
        webui["environment"]["DEFAULT_USER_ROLE"] = "user"
        webui["environment"]["WEBUI_URL"] = "http://chat.example.test"
        del config["services"]["openwebui-preflight"]

        failures = self.module.validate_compose_contracts(config)

        for expected in (
            "Optional Open WebUI service must stay in the openwebui profile: openwebui",
            "Optional Open WebUI service is missing: openwebui-preflight",
            "Open WebUI must not publish host ports; route it through Traefik",
            "Open WebUI must drop all Linux capabilities",
            "Open WebUI must treat litellm-prod as an optional dependency",
            "Open WebUI must set OPENAI_API_BASE_URL=http://litellm-prod:4000/v1",
            "Open WebUI must set OFFLINE_MODE=true",
            "Open WebUI must set DEFAULT_USER_ROLE=pending",
            "Open WebUI public URL must use HTTPS so its session cookies stay secure",
        ):
            self.assertIn(expected, failures)

    def test_openwebui_entra_sign_in_stays_on_its_public_host(self) -> None:
        config = self.valid_config()
        environment = config["services"]["openwebui"]["environment"]
        environment["MICROSOFT_REDIRECT_URI"] = "http://chat.example.test/oauth/microsoft/callback"
        environment["MICROSOFT_OAUTH_SCOPE"] = "openid email profile"
        environment["ENABLE_OAUTH_PERSISTENT_CONFIG"] = "true"
        environment["ENABLE_OAUTH_ID_TOKEN_COOKIE"] = "true"
        del environment["OAUTH_MERGE_ACCOUNTS_BY_EMAIL"]

        failures = self.module.validate_compose_contracts(config)

        for expected in (
            "Open WebUI MICROSOFT_REDIRECT_URI must be https://chat.example.test/oauth/microsoft/callback",
            "Open WebUI MICROSOFT_OAUTH_SCOPE must include offline_access, or provider tokens expire after an hour",
            "Open WebUI must set ENABLE_OAUTH_PERSISTENT_CONFIG=false",
            "Open WebUI must set ENABLE_OAUTH_ID_TOKEN_COOKIE=false",
            "Open WebUI must set OAUTH_MERGE_ACCOUNTS_BY_EMAIL explicitly when Entra sign-in is wired",
        ):
            self.assertIn(expected, failures)

    def test_openwebui_branding_stays_within_its_licence(self) -> None:
        config = self.valid_config()
        webui = config["services"]["openwebui"]
        webui["environment"]["WEBUI_NAME"] = "Foo-Bar AI Chat (Open WebUI)"
        webui["environment"]["CUSTOM_NAME"] = "foo-bar"
        webui["volumes"] = [
            {"type": "volume", "source": "openwebui-data", "target": "/app/backend/data"},
            {"type": "bind", "source": "./branding/foo-bar/favicon.png", "target": "/app/build/static/favicon.png"},
            {"type": "bind", "source": "./branding/foo-bar", "target": "/app/backend/open_webui/static"},
        ]

        failures = self.module.validate_compose_contracts(config)

        self.assertIn(
            'WEBUI_NAME must not contain "(Open WebUI)"; Open WebUI appends it itself', failures
        )
        self.assertIn(
            "Open WebUI must not set CUSTOM_NAME: it downloads branding from api.openwebui.com",
            failures,
        )
        mounts = [f for f in failures if "must not mount over its built-in branding" in f]
        self.assertEqual(len(mounts), 2, failures)

        webui["environment"]["WEBUI_NAME"] = " AI Chat"
        self.assertIn(
            "Open WebUI must take its name (WEBUI_NAME) from BRAND_COMPANY_NAME",
            self.module.validate_compose_contracts(config),
        )

    def test_openwebui_tools_stay_behind_the_stack(self) -> None:
        config = self.valid_config()
        environment = config["services"]["openwebui"]["environment"]
        environment["SEARXNG_QUERY_URL"] = "https://searx.example.org/search"
        environment["BYPASS_WEB_SEARCH_WEB_LOADER"] = "false"
        environment["TOOL_SERVER_CONNECTIONS"] = json.dumps(
            [
                {"type": "mcp", "url": "http://xberg:8001/mcp", "auth_type": "none", "info": {"id": "xberg"}},
            ]
        )

        failures = self.module.validate_compose_contracts(config)

        for expected in (
            "Open WebUI must set SEARXNG_QUERY_URL=http://searxng:8080/search",
            "Open WebUI must set BYPASS_WEB_SEARCH_WEB_LOADER=true",
            "Open WebUI tool server xberg must go through http://litellm-prod:4000/",
            "Open WebUI tool server xberg must authenticate with Open WebUI's gateway key (bearer)",
        ):
            self.assertIn(expected, failures)

        environment["TOOL_SERVER_CONNECTIONS"] = "[{not json"
        self.assertIn(
            "Open WebUI TOOL_SERVER_CONNECTIONS must be valid JSON",
            self.module.validate_compose_contracts(config),
        )

    def test_openwebui_tools_use_the_same_identity_as_models(self) -> None:
        from stack_contracts.compose import openwebui_tool_server_failures

        def check(auth: dict[str, str], forwards_tokens: bool) -> list[str]:
            server = {"url": "http://litellm-prod:4000/xberg/mcp", "info": {"id": "xberg"}, **auth}
            return openwebui_tool_server_failures(json.dumps([server]), forwards_tokens=forwards_tokens)

        shared, person = {"auth_type": "bearer", "key": "k"}, {"auth_type": "system_oauth", "key": ""}
        self.assertEqual(check(shared, False), [])
        self.assertEqual(check(person, True), [])
        self.assertIn("each person's Entra token", check(shared, True)[0])
        self.assertIn("each person's Entra token", check({**person, "key": "k"}, True)[0])
        self.assertIn("gateway key (bearer)", check(person, False)[0])

    def test_openwebui_web_fetches_go_through_the_egress_proxy(self) -> None:
        config = self.valid_config()
        environment = config["services"]["openwebui"]["environment"]
        self.assertEqual(self.module.validate_compose_contracts(config), [])

        environment["NO_PROXY"] = "localhost,127.0.0.1,litellm-prod,searxng,grafana"
        environment["WEB_FETCH_FILTER_LIST"] = "!localhost,!litellm-prod,!searxng"
        del environment["HTTPS_PROXY"]
        failures = self.module.validate_compose_contracts(config)
        for expected in (
            "Open WebUI must set HTTPS_PROXY=http://xberg-egress-proxy:3128",
            "Open WebUI WEB_FETCH_FILTER_LIST must block grafana: it is fetched without the egress proxy",
            "Open WebUI WEB_FETCH_FILTER_LIST must block 127.0.0.1: it is fetched without the egress proxy",
            "Open WebUI WEB_FETCH_FILTER_LIST must block ::1: it is fetched without the egress proxy",
        ):
            self.assertIn(expected, failures)

        environment["NO_PROXY"] = "*"
        self.assertIn(
            "Open WebUI NO_PROXY must not be *: every web fetch would skip the egress proxy",
            self.module.validate_compose_contracts(config),
        )

    def test_xberg_requires_its_token_everywhere(self) -> None:
        config = self.valid_config()
        self.assertEqual(self.module.validate_compose_contracts(config), [])
        services = config["services"]
        services["xberg"]["environment"]["XBERG_ALLOW_UNAUTHENTICATED"] = "true"
        services["openwebui-xberg"]["volumes"] = [XBERG_CONFIG_MOUNT]
        services["openwebui-xberg"]["entrypoint"] = ["xberg"]
        services["litellm-prod"]["secrets"] = []
        services["openwebui"]["secrets"] = []
        services["docs"]["volumes"] = [XBERG_SECRETS_MOUNT]
        failures = self.module.validate_compose_contracts(config)
        for expected in (
            "xberg must not set XBERG_ALLOW_UNAUTHENTICATED",
            "openwebui-xberg must mount the xberg-secrets volume read-only at /run/secrets",
            "openwebui-xberg must load XBERG_API_TOKEN in its entrypoint",
            "litellm-prod must read XBERG_API_TOKEN, which xberg requires",
            "openwebui must read XBERG_API_TOKEN, which openwebui-xberg requires",
            "Only the Xberg services may mount xberg-secrets: docs",
        ):
            self.assertIn(expected, failures)

    def test_openwebui_extractor_stays_in_the_xberg_sandbox(self) -> None:
        config = self.valid_config()
        extractor = config["services"]["openwebui-xberg"]
        extractor["networks"] = {"xberg-sandbox": {}, "internal": {}}
        extractor["read_only"] = False
        extractor["dns"] = ["1.1.1.1"]
        extractor["command"] = ["serve"]
        extractor["environment"] = {}
        extractor["volumes"] = []
        config["services"]["openwebui"]["environment"]["CONTENT_EXTRACTION_ENGINE"] = ""

        failures = self.module.validate_compose_contracts(config)

        for expected in (
            "openwebui-xberg must join only the xberg-sandbox network",
            "openwebui-xberg must keep a read-only root filesystem",
            "openwebui-xberg must resolve names through the sandbox DNS relay",
            "openwebui-xberg must run `xberg serve` with the operator-owned SSRF policy",
            "openwebui-xberg must send egress through the Xberg proxy (HTTPS_PROXY)",
            "openwebui-xberg must mount the same SSRF policy file as xberg",
            "openwebui-xberg must not allow every browser origin (XBERG_CORS_ORIGINS)",
            "Open WebUI must set CONTENT_EXTRACTION_ENGINE=external",
        ):
            self.assertIn(expected, failures)

        del config["services"]["openwebui-xberg"]
        self.assertIn(
            "Optional Open WebUI service is missing: openwebui-xberg",
            self.module.validate_compose_contracts(config),
        )

    def test_gateway_must_launch_through_lens_gate_on_private_network(self) -> None:
        config = self.valid_config()
        production = config["services"]["litellm-prod"]
        production["command"] = ["exec /app/docker/prod_entrypoint.sh"]
        production["environment"]["LITELLM_LENS_URL"] = "https://lens.example.test"

        failures = self.module.validate_compose_contracts(config)

        self.assertIn("litellm-prod must reach Lens on the private Compose network", failures)
        self.assertIn(
            "litellm-prod must start through prepare_runtime_config.py so Lens stays optional",
            failures,
        )

    def test_lens_store_and_service_must_stay_private_and_hardened(self) -> None:
        exposures = (
            ("lens-clickhouse", "networks", {"internal": {}, "lens-storage": {}}, "lens-storage network only"),
            ("lens-clickhouse", "ports", [{"target": 8123, "published": "8123"}], "must not be published"),
            ("lens-clickhouse", "labels", ["traefik.enable=true"], "must not be published"),
            ("lens", "ports", [{"target": 4318, "published": "4318"}], "must not publish host ports"),
            ("lens", "read_only", False, "read-only root filesystem"),
            ("lens", "cap_drop", ["NET_RAW"], "drop all Linux capabilities"),
            ("lens", "environment", {"LENS_PUBLIC_URL": "http://lens.example.test"}, "must use HTTPS"),
            ("searxng", "networks", {"internal": {}, "lens-storage": {}}, "Only Lens and its ClickHouse"),
        )
        for service, key, value, message in exposures:
            with self.subTest(service=service, key=key):
                config = self.valid_config()
                config["services"][service][key] = value

                failures = self.module.validate_compose_contracts(config)

                self.assertTrue(any(message in f for f in failures), failures)

    def test_loki_healthcheck_must_not_need_a_shell_or_http_client(self) -> None:
        for test in (
            ["CMD", "/busybox/wget", "-q", "-O", "-", "http://localhost:3100/ready"],
            ["CMD-SHELL", "/usr/bin/loki -version"],
            None,
        ):
            with self.subTest(test=test):
                config = self.valid_config()
                config["services"]["loki"]["healthcheck"] = {"test": test}

                failures = self.module.validate_compose_contracts(config)

                self.assertTrue(any("Loki healthcheck" in f for f in failures), failures)

    def test_explicit_symlinked_environment_files_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            core = root / ".env"
            optional = root / ".env.optional"
            core_target = root / "core.env"
            optional_target = root / "optional.env"
            core_target.write_text("CORE=value\n", encoding="utf-8")
            optional_target.write_text("OPTIONAL=value\n", encoding="utf-8")
            core.symlink_to(core_target)
            optional.write_text("OPTIONAL=value\n", encoding="utf-8")

            with patch.object(
                sys,
                "argv",
                [
                    "game-day-preflight.py",
                    "--env-file",
                    str(core),
                    "--optional-env-file",
                    str(optional),
                ],
            ), patch.object(self.module, "load_compose_config") as load_config:
                self.assertEqual(self.module.main(), 2)
                load_config.assert_not_called()

            core.unlink()
            core.write_text("CORE=value\n", encoding="utf-8")
            optional.unlink()
            optional.symlink_to(optional_target)

            with patch.object(
                sys,
                "argv",
                [
                    "game-day-preflight.py",
                    "--env-file",
                    str(core),
                    "--optional-env-file",
                    str(optional),
                ],
            ), patch.object(self.module, "load_compose_config") as load_config:
                self.assertEqual(self.module.main(), 2)
                load_config.assert_not_called()

    def test_default_symlinked_optional_environment_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("CORE=value\n", encoding="utf-8")
            optional_target = root / "optional.env"
            optional_target.write_text("OPTIONAL=value\n", encoding="utf-8")
            (root / ".env.optional").symlink_to(optional_target)

            with patch.object(self.module, "ROOT", root), patch.object(
                sys, "argv", ["game-day-preflight.py"]
            ), patch.object(self.module, "load_compose_config") as load_config:
                self.assertEqual(self.module.main(), 2)
                load_config.assert_not_called()


class OpenWebUiPreflightScriptTests(unittest.TestCase):
    """Run the openwebui-preflight script from compose.optional.yml with sh."""

    CLIENT_ID = "11111111-2222-3333-4444-555555555555"
    TENANT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    @classmethod
    def setUpClass(cls) -> None:
        import shutil

        import yaml

        if shutil.which("sh") is None:
            raise unittest.SkipTest("sh is not available")
        compose = yaml.safe_load((SCRIPTS.parent / "compose.optional.yml").read_text(encoding="utf-8"))
        service = compose["services"]["openwebui-preflight"]
        # Compose turns $$ into a literal $ before the shell sees the script.
        cls.script = service["command"][0].replace("$$", "$")
        cls.defaults = {
            key: str(value).split(":-", 1)[1].rstrip("}") if ":-" in str(value) else ""
            for key, value in service["environment"].items()
        }

    def run_preflight(self, **overrides: str) -> tuple[int, str]:
        import subprocess

        env = {
            **self.defaults,
            "PATH": "/usr/bin:/bin",
            "OPENWEBUI_SECRET_KEY": "s" * 32,
            "OPENWEBUI_DATABASE_PASSWORD": "d" * 32,
            "OPENWEBUI_LITELLM_API_KEY": "sk-openwebui",
            "OPENWEBUI_ADMIN_EMAIL": "admin@example.test",
            "OPENWEBUI_ADMIN_PASSWORD": "p" * 16,
            "LITELLM_MASTER_KEY": "sk-master",
            **overrides,
        }
        result = subprocess.run(
            ["sh", "-ec", self.script], env=env, capture_output=True, text=True, check=False
        )
        return result.returncode, result.stderr

    def entra(self, **overrides: str) -> dict[str, str]:
        return {
            "OPENWEBUI_MICROSOFT_CLIENT_ID": self.CLIENT_ID,
            "OPENWEBUI_MICROSOFT_CLIENT_SECRET": "Abc8Q~x.y_z-0123456789",
            "OPENWEBUI_MICROSOFT_TENANT_ID": self.TENANT_ID,
            **overrides,
        }

    def test_defaults_without_sso_pass(self) -> None:
        self.assertEqual(self.run_preflight(), (0, ""))

    def test_complete_entra_settings_pass(self) -> None:
        code, stderr = self.run_preflight(
            **self.entra(),
            OPENWEBUI_OAUTH_SIGNUP="true",
            OPENWEBUI_OAUTH_ROLE_MANAGEMENT="true",
            OPENWEBUI_OAUTH_ALLOWED_ROLES="Chat.User,Chat.Admin",
            OPENWEBUI_OAUTH_ADMIN_ROLES="Chat.Admin",
        )
        self.assertEqual((code, stderr), (0, ""))

    def test_token_forwarding_settings_pass(self) -> None:
        self.assertEqual(self.run_preflight(**self.forwarding()), (0, ""))
        # The licence may be added last; until then the preflight only warns.
        code, stderr = self.run_preflight(**self.forwarding(LITELLM_LICENSE=""))
        self.assertEqual(code, 0)
        self.assertIn("refused until LITELLM_LICENSE is set", stderr)

    def forwarding(self, **overrides: str) -> dict[str, str]:
        api = "33333333-3333-3333-3333-333333333333"
        return self.entra(**{"OPENWEBUI_LITELLM_API_CLIENT_ID": api, "LITELLM_LICENSE": "placeholder", **overrides})

    def test_bad_entra_settings_are_refused(self) -> None:
        cases = {
            "token forwarding without Entra sign-in": (
                {"OPENWEBUI_LITELLM_API_CLIENT_ID": self.TENANT_ID, "LITELLM_LICENSE": "placeholder"},
                "needs Entra sign-in",
            ),
            "one registration for both": (
                self.forwarding(OPENWEBUI_LITELLM_API_CLIENT_ID=self.CLIENT_ID), "separate app registration"
            ),
            "a gateway API ID that is not a GUID": (
                self.forwarding(OPENWEBUI_LITELLM_API_CLIENT_ID="api"), "OPENWEBUI_LITELLM_API_CLIENT_ID must be an Entra GUID"
            ),
            "a missing secret": (self.entra(OPENWEBUI_MICROSOFT_CLIENT_SECRET=""), "or none of them"),
            "a client ID that is not a GUID": (
                self.entra(OPENWEBUI_MICROSOFT_CLIENT_ID="my-app"), "OPENWEBUI_MICROSOFT_CLIENT_ID must be an Entra GUID"
            ),
            "a tenant name instead of its ID": (
                self.entra(OPENWEBUI_MICROSOFT_TENANT_ID="contoso.onmicrosoft.com"),
                "OPENWEBUI_MICROSOFT_TENANT_ID must be an Entra GUID",
            ),
            "the personal accounts tenant": (
                self.entra(OPENWEBUI_MICROSOFT_TENANT_ID="9188040d-6c67-4c5b-b112-36a304b66dad"),
                "personal Microsoft accounts tenant",
            ),
            "a secret with a space": (
                self.entra(OPENWEBUI_MICROSOFT_CLIENT_SECRET="abc def"), "client secret's Value"
            ),
            "a non-boolean switch": ({"OPENWEBUI_OAUTH_SIGNUP": "yes"}, "OPENWEBUI_OAUTH_SIGNUP in .env.optional to true or false"),
            "an empty role list": ({"OPENWEBUI_OAUTH_ADMIN_ROLES": ""}, "OPENWEBUI_OAUTH_ADMIN_ROLES"),
            "a role list with a quote": ({"OPENWEBUI_OAUTH_ALLOWED_ROLES": "user'"}, "OPENWEBUI_OAUTH_ALLOWED_ROLES"),
        }
        for name, (overrides, message) in cases.items():
            with self.subTest(name):
                code, stderr = self.run_preflight(**overrides)
                self.assertEqual(code, 64, stderr)
                self.assertIn(message, stderr)


class LiteLLMSignInContractTests(unittest.TestCase):
    def test_command_line_sign_in_stays_blocked(self) -> None:
        from stack_contracts.compose import litellm_sso_failures

        router = "traefik.http.routers.litellm-prod-cli-login."
        host = "Host(`llm.example.test`) && "
        labels = {
            router + "rule": host + "(PathPrefix(`/sso/cli`) || Path(`/authorize`))",
            router + "middlewares": "deny-all@file",
        }
        self.assertEqual(litellm_sso_failures({"litellm-prod": {"labels": labels}}), [])
        self.assertEqual(litellm_sso_failures({"litellm-prod": {"labels": [f"{k}={v}" for k, v in labels.items()]}}), [])
        self.assertEqual(len(litellm_sso_failures({"litellm-prod": {"labels": {}}})), 1)
        # Without /authorize, "lite login --pkce" works; with a prefix, MCP sign-in does not.
        for rule in ("PathPrefix(`/sso/cli`)", "(PathPrefix(`/sso/cli`) || PathPrefix(`/authorize`))"):
            changed = {**labels, router + "rule": host + rule}
            self.assertEqual(len(litellm_sso_failures({"litellm-prod": {"labels": changed}})), 1, rule)


class OpenWebUITokenContractTests(unittest.TestCase):
    AUDIENCE = "33333333-3333-3333-3333-333333333333"

    def failures(
        self, gateway: dict[str, str], webui: dict[str, str], command: str = "python /opt/stack/per_user_models.py"
    ) -> list[str]:
        from stack_contracts.compose import openwebui_token_failures

        return openwebui_token_failures({
            "litellm-prod": {"environment": gateway},
            "openwebui": {"environment": {"BYPASS_MODEL_ACCESS_CONTROL": "true", **webui}, "command": [command]},
        })

    def test_open_webui_keeps_no_model_permissions_of_its_own(self) -> None:
        self.assertEqual(self.failures({}, {}), [])
        self.assertIn("only LiteLLM", self.failures({}, {"BYPASS_MODEL_ACCESS_CONTROL": "false"})[0])

    def test_both_sides_must_agree(self) -> None:
        gateway = {"ENTRA_JWT_AUDIENCE": self.AUDIENCE, "ENTRA_JWT_TENANT_ID": "t"}
        webui = {
            "MICROSOFT_OAUTH_SCOPE": f"openid offline_access api://{self.AUDIENCE}/access_as_user",
            "OPENAI_API_CONFIGS": '{"0":{"auth_type":"system_oauth"}}',
            "MICROSOFT_CLIENT_TENANT_ID": "t",
        }
        off = {"MICROSOFT_OAUTH_SCOPE": "openid offline_access", "OPENAI_API_CONFIGS": ""}
        self.assertEqual(self.failures(gateway, webui), [])
        self.assertEqual(self.failures({"ENTRA_JWT_AUDIENCE": ""}, off), [])
        self.assertEqual(len(self.failures(gateway, off)), 3)
        self.assertEqual(len(self.failures({"ENTRA_JWT_AUDIENCE": ""}, webui)), 2)
        self.assertIn("per_user_models.py", self.failures(gateway, webui, "bash start.sh")[0])
        self.assertEqual(self.failures({}, off, "bash start.sh"), [])


if __name__ == "__main__":
    unittest.main()
