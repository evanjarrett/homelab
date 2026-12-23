#!/usr/bin/env bash
# `backlog` for people and agents outside the pod: runs the Backlog.md CLI in the
# cluster (../80-backlog.yaml), on the one copy of the tickets.
#   backlog task list --status "To Do" --plain
#   BACKLOG_PROJECT=homelab backlog board       (default project: seamark)
# Install: copy to a directory on PATH as `backlog` (see README.md here).
set -euo pipefail
project=${BACKLOG_PROJECT:-seamark}
[[ $project =~ ^[A-Za-z0-9._-]+$ ]] || { echo "bad BACKLOG_PROJECT: $project" >&2; exit 2; }
if [ "${1:-}" = browser ] && [ "${2:-}" != export ]; then echo "The board is at https://backlog.j5t.io"; exit 0; fi
k=(kubectl)
# On the workstation use the home cluster, whatever the current context is.
kubectl config get-contexts -o name 2>/dev/null | grep -qx 'admin@talos' && k+=(--context admin@talos)
tty=(); [ -t 0 ] && [ -t 1 ] && tty=(-it)
exec "${k[@]}" exec "${tty[@]}" -n agent deploy/backlog -c backlog -- \
  bash -c 'cd "/data/tickets/$1" && shift && exec backlog "$@"' backlog "$project" "$@"
