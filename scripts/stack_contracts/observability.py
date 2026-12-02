"""Grafana alerting, folder, and notification contracts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import stack_yaml


EXPECTED_ALERT_UIDS = {
    "litellm-prod-unavailable",
    "litellm-postgres-unavailable",
    "litellm-host-disk-low",
    "litellm-backup-stale",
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


def grafana_folder_failures(root: Path) -> list[str]:
    """Keep every provisioned dashboard and alert group in the one LiteLLM folder."""
    failures: list[str] = []
    provider = stack_yaml.mapping(stack_yaml.load(root / "grafana" / "dashboards" / "dashboards.yml"))
    providers = [stack_yaml.mapping(item) for item in stack_yaml.sequence(provider.get("providers"))]
    if [item.get("folder") for item in providers] != [GRAFANA_FOLDER]:
        failures.append(f"Grafana dashboards must be provisioned into the single {GRAFANA_FOLDER} folder")
    if not providers or stack_yaml.mapping(providers[0].get("options")).get("foldersFromFilesStructure") is not False:
        failures.append(
            "Grafana must not create a folder per dashboard directory "
            "(set foldersFromFilesStructure: false)"
        )
    for path in sorted((root / "grafana" / "alerting").glob("*.yml")):
        for group in stack_yaml.sequence(stack_yaml.mapping(stack_yaml.load(path)).get("groups")):
            folder = stack_yaml.mapping(group).get("folder")
            if folder != GRAFANA_FOLDER:
                failures.append(
                    f"Grafana alert groups in {path.name} must use the {GRAFANA_FOLDER} folder, not {folder}"
                )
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
