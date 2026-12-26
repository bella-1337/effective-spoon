#!/bin/sh
# Grafana entrypoint: assemble the alerting provisioning, then start Grafana.
#
# The stack's alert rules always come from grafana/alerting/. The Microsoft
# Teams contact point and its critical-alert route (grafana/notifications/
# teams.yml) are added only while GRAFANA_TEAMS_WEBHOOK_URL is set. When the
# variable is removed after it was used, teams-removed.yml is provisioned once,
# so Grafana stops notifying the channel instead of keeping the stored URL.
set -eu

target=/etc/grafana/provisioning/alerting
stack=/etc/grafana/stack
marker=/var/lib/grafana/.litellm-teams-provisioned

cp "$stack"/alerting/*.yml "$target"/

# The provisioning files read these two from the environment. Compose mounts
# them as files; an empty one is unset.
for name in GRAFANA_DATABASE_PASSWORD GRAFANA_TEAMS_WEBHOOK_URL; do
  if [ -s "/run/secrets/$name" ]; then
    export "$name=$(cat "/run/secrets/$name")"
  fi
done

url="${GRAFANA_TEAMS_WEBHOOK_URL:-}"
if [ -n "$url" ]; then
  case "$url" in
    https://*) ;;
    *)
      echo "GRAFANA_TEAMS_WEBHOOK_URL must be an https:// URL" >&2
      exit 64
      ;;
  esac
  # Grafana interpolates $NAME in provisioning files; refuse characters that
  # could change the YAML or the interpolation.
  case "$url" in
    *[[:space:]\"\'\$\\\`]*)
      echo "GRAFANA_TEAMS_WEBHOOK_URL must not contain whitespace, quotes, \$, backquotes, or backslashes" >&2
      exit 64
      ;;
  esac
  cp "$stack"/notifications/teams.yml "$target"/
  : > "$marker"
  echo "Grafana alerting: critical alerts notify Microsoft Teams"
elif [ -f "$marker" ]; then
  cp "$stack"/notifications/teams-removed.yml "$target"/
  rm -f "$marker"
  echo "Grafana alerting: GRAFANA_TEAMS_WEBHOOK_URL is unset; removing the Microsoft Teams contact point"
else
  echo "Grafana alerting: no notification channel; set GRAFANA_TEAMS_WEBHOOK_URL to notify Microsoft Teams"
fi

exec /run.sh "$@"
