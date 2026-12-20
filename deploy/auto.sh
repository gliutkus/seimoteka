#!/usr/bin/env bash
# Deploy each push to main by itself, once its checks on GitHub have passed.
#
#   bash deploy/auto.sh install   # once, on the server: run every two minutes
#   bash deploy/auto.sh           # look now
#   journalctl -u seimoteka-deploy -n 50   # what it did
#
# The server asks GitHub, so GitHub holds no key to the server. If the new
# version does not build or start, the old one is put back, and after three
# tries that commit is left alone until a newer one is pushed.
set -euo pipefail

REPO=gliutkus/seimoteka
cd "$(dirname "${BASH_SOURCE[0]}")/.."
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/seimoteka
FAILED=$STATE/failed

compose() { docker compose -f deploy/compose.yml --env-file deploy/.env "$@"; }

# success, failure, ... or empty while the checks are still running
checks() {
    curl -fsS -m 20 "https://api.github.com/repos/$REPO/actions/workflows/checks.yml/runs?head_sha=$1&branch=main&event=push" |
        jq -r '.workflow_runs[0].conclusion // ""'
}

# schema.sql only adds what is missing; roles.sql grants access to it
database() {
    git diff --quiet "$1" "$2" -- db/schema.sql db/roles.sql && return 0
    echo "Updating the database schema and roles"
    compose exec -T db psql -X -q -U seimas -d seimas -v ON_ERROR_STOP=1 \
        <db/schema.sql >/dev/null &&
        compose run --rm -T roles >/dev/null
}

start() {
    compose build --quiet app retention &&
        database "$1" "$2" &&
        compose up -d --wait --wait-timeout 240 2>&1 | tail -n 8
}

put_back() {
    git reset -q --hard "$1"
    for name in app retention; do
        docker tag "seimoteka-$name:previous" "seimoteka-$name:latest"
    done
    compose up -d --no-build --wait --wait-timeout 240 2>&1 | tail -n 8
}

deploy() {
    mkdir -p "$STATE"
    exec 9>"$STATE/lock"
    flock -n 9 || exit 0

    git fetch -q origin main
    local old new result tries
    old=$(git rev-parse HEAD)
    new=$(git rev-parse origin/main)
    [ "$old" != "$new" ] || exit 0
    tries=$(grep -cs "$new" "$FAILED" || true)
    [ "${tries:-0}" -lt 3 ] || exit 0
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "Files were changed on the server; not deploying over them" >&2
        exit 1
    fi
    result=$(checks "$new")
    if [ "$result" != success ]; then
        echo "${new:0:7} waits: its checks are ${result:-not finished}"
        exit 0
    fi

    echo "Deploying $(git log -1 --format='%h %s' "$new")"
    for name in app retention; do
        docker tag "seimoteka-$name:latest" "seimoteka-$name:previous"
    done
    git merge -q --ff-only "$new"
    if start "$old" "$new"; then
        rm -f "$FAILED"
        docker image prune -f >/dev/null
        docker builder prune -f --filter until=168h >/dev/null
        echo "Deployed ${new:0:7}"
    else
        echo "$new" >>"$FAILED"
        echo "${new:0:7} did not start; putting ${old:0:7} back" >&2
        put_back "$old"
        exit 1
    fi
}

install_timer() {
    sudo tee /etc/systemd/system/seimoteka-deploy.service >/dev/null <<UNIT
[Unit]
Description=Deploy Seimoteka from GitHub when main has passed its checks
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$USER
ExecStart=/usr/bin/bash $PWD/deploy/auto.sh
TimeoutStartSec=30min
UNIT
    sudo tee /etc/systemd/system/seimoteka-deploy.timer >/dev/null <<UNIT
[Unit]
Description=Look for a new version of Seimoteka every two minutes

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
UNIT
    sudo systemctl daemon-reload
    sudo systemctl enable --now seimoteka-deploy.timer
    systemctl list-timers seimoteka-deploy.timer --no-pager
}

# In a function, so that bash has read the whole file before a merge replaces it.
main() {
    case "${1:-}" in
    install) install_timer ;;
    "") deploy ;;
    *) echo "usage: deploy/auto.sh [install]" >&2 && exit 2 ;;
    esac
}
main "$@"
exit
