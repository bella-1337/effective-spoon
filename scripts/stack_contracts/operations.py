"""Shared helpers that backup, restore, and rollback scripts must use."""

from __future__ import annotations

import re
from typing import Mapping, Sequence

from maintenance_common import (
    IMAGE_REF_RE,
    ROOT,
)


BACKUP_FRESHNESS_METRIC = "litellm_backup_last_success_timestamp_seconds"


RESTORE_DATABASE_CLIENTS = (
    "litellm-prod",
    "litellm-dev",
    "litellm-pgvector",
    "grafana",
    "opensearch-bridge",
    "pgvector-exporter",
)


ACTIVE_ROLLBACK_OVERRIDE = ROOT / "docker-compose.override.yml"


ACTIVE_ROLLBACK_MARKER = "x-litellm-stack-active-rollback: true"


def backup_freshness_metrics(timestamp: int) -> str:
    if timestamp < 0:
        raise ValueError("backup metric timestamp must be non-negative")
    return (
        f"# HELP {BACKUP_FRESHNESS_METRIC} "
        "Unix timestamp of the last complete database backup.\n"
        f"# TYPE {BACKUP_FRESHNESS_METRIC} gauge\n"
        f"{BACKUP_FRESHNESS_METRIC} {timestamp}\n"
    )


def restore_database_names(database: str, process_id: int) -> tuple[str, str]:
    if not re.fullmatch(r"[a-z0-9_]+", database):
        raise ValueError("unsafe database identifier")
    if process_id <= 0:
        raise ValueError("process ID must be positive")
    return (
        f"{database}_restore_{process_id}",
        f"{database}_pre_restore_{process_id}",
    )


def terminate_database_connections_sql(database: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]+", database):
        raise ValueError("unsafe database identifier")
    return (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE datname = '{database}' AND pid <> pg_backend_pid()"
    )


def render_rollback_override(
    services: Sequence[str], images: Mapping[str, str]
) -> str:
    if not services:
        raise ValueError("rollback override requires at least one service")
    lines = [ACTIVE_ROLLBACK_MARKER, "services:"]
    for service in services:
        if service not in {"litellm-prod", "litellm-dev"}:
            raise ValueError(f"unsupported rollback service: {service}")
        image = images.get(service, "")
        if not IMAGE_REF_RE.fullmatch(image):
            raise ValueError(f"invalid immutable image for {service}")
        lines.extend((f"  {service}:", f"    image: {image}"))
    return "\n".join(lines) + "\n"
