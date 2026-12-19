#!/bin/sh
# Checks daily, on a Mac, that new stenograms can still be found, and gives the
# result to GitHub, which emails the owner when something is wrong
# (.github/workflows/stenograms.yml). It runs here because e-seimas refuses
# GitHub's servers. A check missed while the Mac sleeps runs when it wakes.
#
#   deploy/stenograms_check.sh             # check now and tell GitHub
#   deploy/stenograms_check.sh install     # every day at 10:00
#   deploy/stenograms_check.sh uninstall
set -eu
PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
root=$(cd "$(dirname "$0")/.." && pwd)
name=lt.seimoteka.stenograms
plist="$HOME/Library/LaunchAgents/$name.plist"
log="$root/data/seimas_stenograms_check.log"

case "${1:-run}" in
install)
  mkdir -p "$(dirname "$plist")"
  cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$name</string>
  <key>ProgramArguments</key><array>
    <string>/bin/sh</string><string>$root/deploy/stenograms_check.sh</string>
  </array>
  <key>StartCalendarInterval</key><dict>
    <key>Hour</key><integer>10</integer><key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key><string>$log</string>
  <key>StandardErrorPath</key><string>$log</string>
</dict></plist>
PLIST
  plutil -lint "$plist"
  launchctl bootout "gui/$(id -u)/$name" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
  ;;
uninstall)
  launchctl bootout "gui/$(id -u)/$name" 2>/dev/null || true
  rm -f "$plist"
  ;;
run)
  cd "$root"
  report=$(mktemp)
  trap 'rm -f "$report"' EXIT
  date
  check() { uv run --no-sync python -m ingest.eseimas check --report "$report"; }
  ok=true
  # Once more after 10 minutes: one failed answer is not yet a problem.
  check || { : > "$report"; sleep "${RETRY_AFTER:-600}"; check; } || ok=false
  [ -s "$report" ] || echo "- The check itself stopped with an error. See $(basename "$log")." > "$report"
  gh workflow run stenograms.yml -f ok="$ok" -f report="$(cat "$report")"
  ;;
*) echo "usage: $0 [run|install|uninstall]" >&2; exit 2 ;;
esac
