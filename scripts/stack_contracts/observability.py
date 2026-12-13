"""Grafana alerting, folder, and notification contracts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

import stack_yaml


EXPECTED_ALERT_UIDS = {
    "litellm-prod-unavailable",
    "litellm-postgres-unavailable",
    "litellm-host-disk-low",
    "litellm-backup-stale",
    "litellm-prod-provider-error-rate",
    "litellm-service-log-errors",
    "litellm-service-log-fatal",
}


def alert_rule_uids(alert_directory: Path) -> set[str]:
    uids: set[str] = set()
    for path in sorted(alert_directory.glob("*.yml")):
        if not path.is_file() or path.is_symlink():
            continue
        for group in stack_yaml.sequence(stack_yaml.mapping(stack_yaml.load(path)).get("groups")):
            for rule in stack_yaml.sequence(stack_yaml.mapping(group).get("rules")):
                uid = stack_yaml.mapping(rule).get("uid")
                if isinstance(uid, str) and re.fullmatch(r"[A-Za-z0-9_-]+", uid):
                    uids.add(uid)
    return uids


GRAFANA_FOLDER = "LiteLLM"
# The optional Open WebUI keeps its dashboards and alerts in a folder of its
# own; everything else stays in the LiteLLM folder.
OPENWEBUI_GRAFANA_FOLDER = "Open WebUI"
OPENWEBUI_DASHBOARD_PATH = "/etc/grafana/dashboards/openwebui"
OPENWEBUI_ALERT_FILE = "openwebui.yml"


def grafana_folder_failures(root: Path) -> list[str]:
    """Keep dashboards and alerts in the LiteLLM folder, and Open WebUI's in its own."""
    failures: list[str] = []
    provider = stack_yaml.mapping(stack_yaml.load(root / "grafana" / "dashboards" / "dashboards.yml"))
    providers = [stack_yaml.mapping(item) for item in stack_yaml.sequence(provider.get("providers"))]
    if [item.get("folder") for item in providers] != [GRAFANA_FOLDER, OPENWEBUI_GRAFANA_FOLDER]:
        failures.append(
            f"Grafana dashboards must be provisioned into the {GRAFANA_FOLDER} folder "
            f"and the {OPENWEBUI_GRAFANA_FOLDER} folder only"
        )
    if not providers or any(
        stack_yaml.mapping(item.get("options")).get("foldersFromFilesStructure") is not False
        for item in providers
    ):
        failures.append(
            "Grafana must not create a folder per dashboard directory "
            "(set foldersFromFilesStructure: false)"
        )
    if len(providers) > 1 and (
        stack_yaml.mapping(providers[1].get("options")).get("path") != OPENWEBUI_DASHBOARD_PATH
    ):
        failures.append(
            f"The {OPENWEBUI_GRAFANA_FOLDER} dashboards must load from {OPENWEBUI_DASHBOARD_PATH}, "
            "outside the LiteLLM provider's path"
        )
    for path in sorted((root / "grafana" / "alerting").glob("*.yml")):
        expected = OPENWEBUI_GRAFANA_FOLDER if path.name == OPENWEBUI_ALERT_FILE else GRAFANA_FOLDER
        for group in stack_yaml.sequence(stack_yaml.mapping(stack_yaml.load(path)).get("groups")):
            folder = stack_yaml.mapping(group).get("folder")
            if folder != expected:
                failures.append(
                    f"Grafana alert groups in {path.name} must use the {expected} folder, not {folder}"
                )
    return failures


HOME_DASHBOARD_UID = "stack-health"
GRAFANA_DASHBOARD_MOUNT = "/etc/grafana/provisioning/dashboards/"


def grafana_home_dashboard_failures(root: Path) -> list[str]:
    """Keep the provisioned Stack health dashboard as Grafana's home page."""
    compose = stack_yaml.mapping(stack_yaml.load(root / "docker-compose.yml"))
    grafana = stack_yaml.mapping(stack_yaml.mapping(compose.get("services")).get("grafana"))
    path = stack_yaml.mapping(grafana.get("environment")).get("GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH")
    if not isinstance(path, str) or not path.startswith(GRAFANA_DASHBOARD_MOUNT):
        return [
            "Grafana must set GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH to a dashboard under "
            f"{GRAFANA_DASHBOARD_MOUNT} (grafana/dashboards/)"
        ]
    relative = path[len(GRAFANA_DASHBOARD_MOUNT):]
    source = root / "grafana" / "dashboards" / relative
    if ".." in Path(relative).parts or not source.is_file() or source.is_symlink():
        return [f"Grafana's home dashboard {path} is not a file in grafana/dashboards/"]
    try:
        uid = json.loads(source.read_text(encoding="utf-8")).get("uid")
    except (json.JSONDecodeError, AttributeError):
        return [f"Grafana's home dashboard grafana/dashboards/{relative} is not a JSON object"]
    if uid != HOME_DASHBOARD_UID:
        return [f"Grafana's home dashboard must be the {HOME_DASHBOARD_UID} dashboard, not {uid}"]
    return []


# The Stack health dashboard's service-status panels (one per group, under User
# health and Admin health) list every long-running Compose service once, so
# one that is not running shows as "Not deployed".
STATUS_PANEL_PREFIX = "Service status"
STATUS_SERVICE_RE = re.compile(r'label_replace\(vector\(0\), "service", "([^"]+)", "", ""\)')
LONG_RUNNING_RESTART = frozenset({"always", "unless-stopped"})
CADVISOR_DOCKER_ENDPOINT = "--docker=tcp://alloy-docker-proxy:2375"


def status_panel_groups(dashboard: Any) -> dict[str, set[str]]:
    """Map each service-status panel title to the services its query lists."""
    groups: dict[str, set[str]] = {}
    panels = dashboard.get("panels", []) if isinstance(dashboard, dict) else []
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        title = str(panel.get("title", ""))
        if title.startswith(STATUS_PANEL_PREFIX):
            groups[title] = {
                name
                for target in panel.get("targets", []) if isinstance(target, dict)
                for name in STATUS_SERVICE_RE.findall(str(target.get("expr", "")))
            }
    return groups


def status_panel_services(dashboard: Any) -> set[str]:
    return set().union(*status_panel_groups(dashboard).values())


def service_status_failures(services: Mapping[str, Any], root: Path) -> list[str]:
    """Keep the status panel's services, and cAdvisor's Docker source, in step with Compose."""
    failures: list[str] = []
    long_running = {
        name for name, service in services.items()
        if isinstance(service, Mapping) and service.get("restart") in LONG_RUNNING_RESTART
    }
    source = root / "grafana" / "dashboards" / "stack-health" / "stack-health.json"
    try:
        groups = status_panel_groups(json.loads(source.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        groups = {}
    listed = set().union(*groups.values())
    seen: set[str] = set()
    for title in sorted(groups):
        twice = sorted(seen & groups[title])
        if twice:
            failures.append(f"The Stack health panel {title} repeats services from another group: " + ", ".join(twice))
        seen |= groups[title]
    if not listed:
        failures.append(f"The Stack health dashboard has no {STATUS_PANEL_PREFIX} panels listing services")
    else:
        missing = sorted(long_running - listed)
        extra = sorted(listed - long_running)
        if missing:
            failures.append("The Stack health service-status panels miss services: " + ", ".join(missing))
        if extra:
            failures.append("The Stack health service-status panels list unknown services: " + ", ".join(extra))
    cadvisor = services.get("cadvisor")
    cadvisor = cadvisor if isinstance(cadvisor, Mapping) else {}
    command = cadvisor.get("command")
    networks = cadvisor.get("networks")
    depends_on = cadvisor.get("depends_on")
    proxy_dependency = depends_on.get("alloy-docker-proxy") if isinstance(depends_on, Mapping) else None
    if (
        not isinstance(command, list)
        or CADVISOR_DOCKER_ENDPOINT not in command
        or "alloy-monitor" not in (networks or {})
        or not isinstance(proxy_dependency, Mapping)
        or proxy_dependency.get("condition") != "service_healthy"
    ):
        failures.append(
            "cAdvisor must read Docker metadata through alloy-docker-proxy "
            f"({CADVISOR_DOCKER_ENDPOINT}, on alloy-monitor, after the proxy is healthy)"
        )
    proxy = services.get("alloy-docker-proxy")
    environment = proxy.get("environment") if isinstance(proxy, Mapping) else None
    if not isinstance(environment, Mapping) or str(environment.get("INFO")) != "1" or str(environment.get("POST")) != "0":
        failures.append("alloy-docker-proxy must allow Docker /info for cAdvisor and stay read-only (POST=0)")
    return failures


def rendered_observability_failures(config: Mapping[str, Any], root: Path | None = None) -> list[str]:
    """Checks that need the full rendered Compose model of every profile."""
    services = config.get("services")
    if not isinstance(services, Mapping):
        return ["Docker Compose configuration has no services"]
    return service_status_failures(services, root or Path(__file__).resolve().parents[2])


def alloy_openwebui_failures(root: Path) -> list[str]:
    """Keep Open WebUI's URL-named client and database spans out of Loki."""
    source = (root / "alloy" / "config.alloy").read_text(encoding="utf-8")
    failures: list[str] = []
    if not re.search(
        r'resource\.attributes\[\\"service\.name\\"\] == \\"open-webui\\" and kind != SPAN_KIND_SERVER',
        source,
    ):
        failures.append(
            "Alloy must drop Open WebUI's non-server spans: they are named by full URL, "
            "query strings included"
        )
    if not re.search(r"traces\s*=\s*\[otelcol\.processor\.filter\.spans\.input\]", source):
        failures.append("Alloy's OTLP receiver must send spans through the Open WebUI span filter")
    return failures


def _contains_url(value: Any) -> bool:
    if isinstance(value, str):
        return re.search(r"https?://", value) is not None
    if isinstance(value, dict):
        return any(_contains_url(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_url(item) for item in value)
    return False


def grafana_notification_failures(root: Path) -> list[str]:
    """Keep the Teams channel env-only, critical-only, and assembled at start."""
    failures: list[str] = []
    teams = stack_yaml.mapping(stack_yaml.load(root / "grafana" / "notifications" / "teams.yml"))
    receivers = [
        stack_yaml.mapping(receiver)
        for point in stack_yaml.sequence(teams.get("contactPoints"))
        for receiver in stack_yaml.sequence(stack_yaml.mapping(point).get("receivers"))
    ]
    urls = [stack_yaml.mapping(receiver.get("settings")).get("url") for receiver in receivers]
    if not urls or any(url != "$GRAFANA_TEAMS_WEBHOOK_URL" for url in urls):
        failures.append("Grafana's Teams contact point must read its URL from GRAFANA_TEAMS_WEBHOOK_URL")
    if _contains_url(teams):
        failures.append("grafana/notifications/teams.yml must not contain a literal URL")
    policies = [stack_yaml.mapping(policy) for policy in stack_yaml.sequence(teams.get("policies"))]
    routes = [
        stack_yaml.mapping(route)
        for policy in policies
        for route in stack_yaml.sequence(policy.get("routes"))
    ]
    matchers = [matcher for route in routes for matcher in stack_yaml.sequence(route.get("object_matchers"))]
    if (
        len(policies) != 1
        or policies[0].get("receiver") != "empty"
        or matchers != [["severity", "=", "critical"]]
    ):
        failures.append("Grafana must route only severity=critical alerts to Teams, with the built-in empty receiver as root")
    compose = stack_yaml.mapping(stack_yaml.load(root / "docker-compose.yml"))
    grafana = stack_yaml.mapping(stack_yaml.mapping(compose.get("services")).get("grafana"))
    tmpfs = [str(entry) for entry in stack_yaml.sequence(grafana.get("tmpfs"))]
    if grafana.get("entrypoint") != ["/bin/sh", "/etc/grafana/stack/start.sh"] or not any(
        entry.startswith("/etc/grafana/provisioning/alerting:") for entry in tmpfs
    ):
        failures.append("Grafana must assemble its alerting provisioning with grafana/start.sh in a tmpfs")
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    if not re.search(r"^GRAFANA_TEAMS_WEBHOOK_URL=$", env_example, re.MULTILINE):
        failures.append(".env.example must leave GRAFANA_TEAMS_WEBHOOK_URL empty")
    return failures
